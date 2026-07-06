"""Admin console API — user / invite / flag management + gateway balance peek.

The admin console lives behind a separate cookie session (CONFIG.admin_cookie_name)
minted by the secret command box on the register page. Every request here is gated
by get_admin, which decodes that cookie via tokens.decode_admin_session. Each
mutating action writes one AuditLog row (event=admin.*) so the console is fully
auditable. Timestamps stay naive-UTC via tokens._now_naive(), matching the rest of
the service.
"""

from __future__ import annotations

import json
import secrets
import uuid
from datetime import timedelta

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

import billing
import flags
import tokens
from config import CONFIG
from db import get_db
from models import Application, AuditLog, InviteCode, User, UserQuota
from security import hash_password
from tokens import TokenError, decode_admin_session


# ── admin session gate ────────────────────────────────────────────────────────
async def get_admin(request: Request) -> dict:
    """Decode the admin cookie into its claims dict, or 401.

    The returned dict carries the session claims plus the request client IP (under
    the "ip" key) so mutating handlers can stamp AuditLog rows without re-reading
    the request.
    """
    token = request.cookies.get(CONFIG.admin_cookie_name)
    if not token:
        raise HTTPException(status_code=401, detail="admin session required")
    try:
        claims = decode_admin_session(token)
    except TokenError:
        raise HTTPException(status_code=401, detail="admin session expired")
    claims = dict(claims)
    claims["ip"] = request.client.host if request.client else None
    return claims


router = APIRouter(prefix=CONFIG.admin_path, dependencies=[Depends(get_admin)])


# ── helpers ───────────────────────────────────────────────────────────────────
def _iso(dt) -> str | None:
    return dt.isoformat() if dt is not None else None


def _audit(db, admin: dict, event: str, *, user_id: str | None = None,
           detail: dict | None = None) -> None:
    """Append one admin AuditLog row (detail serialized to a compact JSON string)."""
    db.add(AuditLog(
        user_id=user_id,
        event=event,
        ip=admin.get("ip"),
        detail=json.dumps(detail, separators=(",", ":")) if detail is not None else None,
    ))


def _user_summary(user: User, quota: UserQuota | None) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "status": user.status,
        "role": user.role,
        "created_at": _iso(user.created_at),
        "balance": quota.balance if quota is not None else 0,
        "daily_limit": quota.daily_limit if quota is not None else None,
        "daily_used": quota.daily_used if quota is not None else 0,
    }


# ── overview ──────────────────────────────────────────────────────────────────
@router.get("/overview")
async def overview(db: AsyncSession = Depends(get_db)):
    now = tokens._now_naive()
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    total_users = (await db.execute(select(func.count()).select_from(User))).scalar() or 0
    active_users = (
        await db.execute(select(func.count()).select_from(User).where(User.status == "active"))
    ).scalar() or 0
    disabled_users = (
        await db.execute(select(func.count()).select_from(User).where(User.status == "disabled"))
    ).scalar() or 0
    pending_users = (
        await db.execute(select(func.count()).select_from(User).where(User.status == "pending_review"))
    ).scalar() or 0
    claiming_users = (
        await db.execute(select(func.count()).select_from(User).where(User.status == "claiming"))
    ).scalar() or 0
    admin_users = (
        await db.execute(select(func.count()).select_from(User).where(User.role == "admin"))
    ).scalar() or 0

    pending_apps = (
        await db.execute(select(func.count()).select_from(Application).where(Application.status == "pending"))
    ).scalar() or 0
    oldest_pending = (
        await db.execute(
            select(func.min(Application.created_at)).where(Application.status == "pending")
        )
    ).scalar()
    oldest_pending_age = int((now - oldest_pending).total_seconds()) if oldest_pending is not None else 0

    total_invites = (await db.execute(select(func.count()).select_from(InviteCode))).scalar() or 0
    active_invites = (
        await db.execute(
            select(func.count()).select_from(InviteCode).where(
                InviteCode.uses < InviteCode.max_uses,
                (InviteCode.expires_at.is_(None)) | (InviteCode.expires_at > now),
            )
        )
    ).scalar() or 0

    audit_today = (
        await db.execute(
            select(func.count()).select_from(AuditLog).where(AuditLog.created_at >= day_start)
        )
    ).scalar() or 0

    return {
        "users": {
            "total": int(total_users),
            "active": int(active_users),
            "disabled": int(disabled_users),
            "pending_review": int(pending_users),
            "claiming": int(claiming_users),
            "admins": int(admin_users),
        },
        "invites": {"total": int(total_invites), "active": int(active_invites)},
        "applications": {
            "pending": int(pending_apps),
            "oldest_pending_age_seconds": oldest_pending_age,
        },
        "flags": await flags.get_flags(db),
        "audit_today": int(audit_today),
    }


# ── users ─────────────────────────────────────────────────────────────────────
@router.get("/users")
async def list_users(q: str = "", limit: int = 200, db: AsyncSession = Depends(get_db)):
    limit = max(1, min(limit, 500))
    stmt = select(User)
    if q:
        stmt = stmt.where((User.username.contains(q)) | (User.email.contains(q)))
    stmt = stmt.order_by(User.created_at.desc()).limit(limit)
    users = (await db.execute(stmt)).scalars().all()

    out: list[dict] = []
    for user in users:
        quota = await db.get(UserQuota, user.id)  # read-only: never create a row here
        out.append(_user_summary(user, quota))
    return out


class StatusReq(BaseModel):
    status: str


@router.post("/users/{user_id}/status")
async def set_user_status(user_id: str, body: StatusReq, admin: dict = Depends(get_admin),
                          db: AsyncSession = Depends(get_db)):
    if body.status not in ("active", "disabled"):
        raise HTTPException(status_code=400, detail="status must be active|disabled")
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="user not found")
    try:
        user.status = body.status
        if body.status == "disabled":
            await tokens.revoke_all_for_user(db, user_id)
        _audit(db, admin, "admin.user.status", user_id=user_id, detail={"status": body.status})
        quota = await db.get(UserQuota, user_id)
        summary = _user_summary(user, quota)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return summary


class CreditReq(BaseModel):
    amount: int = Field(gt=0)
    reason: str = "topup"


@router.post("/users/{user_id}/credit")
async def credit_user(user_id: str, body: CreditReq, admin: dict = Depends(get_admin),
                      db: AsyncSession = Depends(get_db)):
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="user not found")
    try:
        result = await billing.credit(
            db, user_id, body.amount, idem_key=uuid.uuid4().hex, reason=body.reason
        )
    except billing.BillingError as exc:
        await db.rollback()
        raise HTTPException(status_code=400, detail={"code": exc.code, "message": str(exc)})
    _audit(db, admin, "admin.user.credit", user_id=user_id,
           detail={"amount": body.amount, "reason": body.reason})
    await db.commit()
    return result


class LimitReq(BaseModel):
    daily_limit: int | None = None


@router.post("/users/{user_id}/limit")
async def set_user_limit(user_id: str, body: LimitReq, admin: dict = Depends(get_admin),
                         db: AsyncSession = Depends(get_db)):
    if body.daily_limit is not None and body.daily_limit < 0:
        raise HTTPException(status_code=400, detail="daily_limit must be >= 0 or null")
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="user not found")
    try:
        quota = await billing.get_or_create_quota(db, user_id)
        quota.daily_limit = body.daily_limit
        _audit(db, admin, "admin.user.limit", user_id=user_id,
               detail={"daily_limit": body.daily_limit})
        summary = _user_summary(user, quota)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return summary


@router.post("/users/{user_id}/logout")
async def logout_user(user_id: str, admin: dict = Depends(get_admin),
                      db: AsyncSession = Depends(get_db)):
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="user not found")
    try:
        revoked = await tokens.revoke_all_for_user(db, user_id)
        _audit(db, admin, "admin.user.logout", user_id=user_id, detail={"revoked": revoked})
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return {"revoked": revoked}


class RoleReq(BaseModel):
    role: str


@router.post("/users/{user_id}/role")
async def set_user_role(user_id: str, body: RoleReq, admin: dict = Depends(get_admin),
                        db: AsyncSession = Depends(get_db)):
    if body.role not in ("user", "admin"):
        raise HTTPException(status_code=400, detail="role must be user|admin")
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="user not found")
    try:
        user.role = body.role
        _audit(db, admin, "admin.user.role", user_id=user_id, detail={"role": body.role})
        quota = await db.get(UserQuota, user_id)
        summary = _user_summary(user, quota)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return summary


# ── application review queue (manual approve=permanent / reject=delete) ────────
def _application_row(app: Application, user: User | None, quota: UserQuota | None) -> dict:
    now = tokens._now_naive()
    return {
        "id": app.id,
        "status": app.status,
        # applicant-authored free text — the admin UI MUST render these via textContent only.
        "who_are_you": app.who_are_you,
        "relationship_to_developer": app.relationship_to_developer,
        "how_did_you_hear": app.how_did_you_hear,
        "other": app.other,
        "created_at": _iso(app.created_at),
        "age_seconds": int((now - app.created_at).total_seconds()) if app.created_at else 0,
        "reviewed_at": _iso(app.reviewed_at),
        "reviewer": app.reviewer,
        "decision_note": app.decision_note,
        "user": None if user is None else {
            "id": user.id,
            "username": user.username,  # None until the applicant finishes Stage 2
            "status": user.status,      # claiming | pending_review | active | disabled
            "balance": quota.balance if quota is not None else 0,
            "daily_used": quota.daily_used if quota is not None else 0,
            "daily_limit": quota.daily_limit if quota is not None else None,
        },
    }


@router.get("/applications")
async def list_applications(status: str = "pending", limit: int = 200,
                            db: AsyncSession = Depends(get_db)):
    limit = max(1, min(limit, 500))
    stmt = select(Application)
    if status:
        stmt = stmt.where(Application.status == status)
    stmt = stmt.order_by(Application.created_at.asc()).limit(limit)  # oldest first
    apps = (await db.execute(stmt)).scalars().all()
    out: list[dict] = []
    for app in apps:
        user = await db.get(User, app.user_id) if app.user_id else None
        quota = await db.get(UserQuota, user.id) if user is not None else None
        out.append(_application_row(app, user, quota))
    return out


@router.post("/applications/{app_id}/approve")
async def approve_application(app_id: str, admin: dict = Depends(get_admin),
                              db: AsyncSession = Depends(get_db)):
    app = await db.get(Application, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="application not found")
    if app.status == "approved":  # idempotent: already approved -> return current snapshot
        user = await db.get(User, app.user_id) if app.user_id else None
        quota = await db.get(UserQuota, user.id) if user is not None else None
        return _application_row(app, user, quota)
    if app.status != "pending":
        raise HTTPException(status_code=409, detail=f"application is {app.status}")
    try:
        user = await db.get(User, app.user_id) if app.user_id else None
        app.status = "approved"
        app.reviewed_at = tokens._now_naive()
        app.reviewer = admin.get("sub")
        if user is not None:
            user.status = "active"  # permanent
            quota = await billing.get_or_create_quota(db, user.id)
            quota.daily_limit = None  # lift the pending-tier starter cap
        else:
            quota = None
        _audit(db, admin, "admin.application.approve", user_id=app.user_id, detail={"app_id": app_id})
        result = _application_row(app, user, quota)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return result


class RejectReq(BaseModel):
    note: str | None = None


@router.post("/applications/{app_id}/reject")
async def reject_application(app_id: str, body: RejectReq | None = None,
                            admin: dict = Depends(get_admin),
                            db: AsyncSession = Depends(get_db)):
    app = await db.get(Application, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="application not found")
    if app.status != "pending":
        raise HTTPException(status_code=409, detail=f"application is {app.status}")
    try:
        app.status = "rejected"
        app.reviewed_at = tokens._now_naive()
        app.reviewer = admin.get("sub")
        app.decision_note = body.note if body is not None else None
        # HARD-DELETE the user (D2 'account deleted'). foreign_keys=ON makes CASCADE fire:
        # refresh_tokens / verification_tokens (incl. any live claim) / authorization_codes /
        # user_quota are deleted; applications.user_id is ondelete=SET NULL so THIS row
        # survives as the permanent audit trail.
        user = await db.get(User, app.user_id) if app.user_id else None
        _audit(db, admin, "admin.application.reject", user_id=app.user_id, detail={"app_id": app_id})
        if user is not None:
            await db.delete(user)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return {"ok": True}


# ── account management (detail / rename / reset-password / batch create+delete) ──
@router.get("/users/{user_id}")
async def get_user_detail(user_id: str, db: AsyncSession = Depends(get_db)):
    """Full detail for one account: profile + quota + lifetime usage + recent audit."""
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="user not found")
    quota = await db.get(UserQuota, user_id)
    usage = await billing.usage_stats(db, user_id)
    audits = (
        await db.execute(
            select(AuditLog).where(AuditLog.user_id == user_id)
            .order_by(AuditLog.created_at.desc()).limit(12)
        )
    ).scalars().all()
    return {
        **_user_summary(user, quota),
        "usage": usage,
        "recent_audit": [{"event": a.event, "ip": a.ip, "created_at": _iso(a.created_at)} for a in audits],
    }


class UsernameReq(BaseModel):
    username: str = Field(min_length=3, max_length=64)


@router.post("/users/{user_id}/username")
async def admin_set_username(user_id: str, body: UsernameReq, admin: dict = Depends(get_admin),
                             db: AsyncSession = Depends(get_db)):
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="user not found")
    try:
        user.username = body.username
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail={"code": "username_taken", "message": "username already taken"})
    _audit(db, admin, "admin.user.username", user_id=user_id, detail={"username": body.username})
    quota = await db.get(UserQuota, user_id)
    summary = _user_summary(user, quota)
    await db.commit()
    return summary


class PasswordReq(BaseModel):
    password: str = Field(min_length=8, max_length=128)


@router.post("/users/{user_id}/reset-password")
async def admin_reset_password(user_id: str, body: PasswordReq, admin: dict = Depends(get_admin),
                               db: AsyncSession = Depends(get_db)):
    """Set a new password for ANY account (covers 'reset my own login-account password').
    Revokes that user's refresh tokens so every device must re-auth."""
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="user not found")
    try:
        user.password_hash = hash_password(body.password)
        await tokens.revoke_all_for_user(db, user_id)
        _audit(db, admin, "admin.user.reset_password", user_id=user_id)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return {"ok": True}


class BatchCreateReq(BaseModel):
    count: int = Field(default=1, ge=1, le=50)


@router.post("/users/batch-create")
async def admin_batch_create(body: BatchCreateReq, admin: dict = Depends(get_admin),
                             db: AsyncSession = Depends(get_db)):
    """Provision N ready-to-use accounts (auto username + one-time temp password returned
    ONCE for the admin to hand out). Created 'active' so recipients can log in immediately
    and change their username/password. The temp passwords are shown here and nowhere else."""
    created: list[dict] = []
    try:
        for _ in range(body.count):
            uname = "guest_" + secrets.token_hex(3)
            temp_pw = secrets.token_urlsafe(9)
            user = User(username=uname, password_hash=hash_password(temp_pw), status="active")
            db.add(user)
            await db.flush()
            created.append({"id": user.id, "username": uname, "temp_password": temp_pw})
        _audit(db, admin, "admin.user.batch_create", detail={"count": len(created)})
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail={"code": "collision", "message": "username collision, retry"})
    except Exception:
        await db.rollback()
        raise
    return {"ok": True, "created": created}


class BatchDeleteReq(BaseModel):
    user_ids: list[str] = Field(min_length=1, max_length=200)


@router.post("/users/batch-delete")
async def admin_batch_delete(body: BatchDeleteReq, admin: dict = Depends(get_admin),
                             db: AsyncSession = Depends(get_db)):
    """Hard-delete selected accounts (CASCADE clears their tokens/quota; SET NULL keeps
    audit + application rows). Irreversible."""
    deleted = 0
    try:
        for uid in body.user_ids:
            user = await db.get(User, uid)
            if user is not None:
                await db.delete(user)
                deleted += 1
        _audit(db, admin, "admin.user.batch_delete",
               detail={"requested": len(body.user_ids), "deleted": deleted})
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return {"ok": True, "deleted": deleted}


# ── invites ───────────────────────────────────────────────────────────────────
def _invite_row(row: InviteCode) -> dict:
    now = tokens._now_naive()
    active = row.uses < row.max_uses and (row.expires_at is None or row.expires_at > now)
    return {
        "code": row.code,
        "max_uses": row.max_uses,
        "uses": row.uses,
        "expires_at": _iso(row.expires_at),
        "created_at": _iso(row.created_at),
        "active": active,
    }


@router.get("/invites")
async def list_invites(db: AsyncSession = Depends(get_db)):
    rows = (
        await db.execute(select(InviteCode).order_by(InviteCode.created_at.desc()))
    ).scalars().all()
    return [_invite_row(r) for r in rows]


class InviteReq(BaseModel):
    max_uses: int = Field(default=1, ge=1)
    expires_days: int | None = None


@router.post("/invites")
async def create_invite(body: InviteReq, admin: dict = Depends(get_admin),
                        db: AsyncSession = Depends(get_db)):
    try:
        code = secrets.token_urlsafe(12)
        expires_at = None
        if body.expires_days is not None:
            expires_at = tokens._now_naive() + timedelta(days=body.expires_days)
        row = InviteCode(code=code, max_uses=body.max_uses, uses=0, expires_at=expires_at)
        db.add(row)
        await db.flush()
        _audit(db, admin, "admin.invite.create", user_id=None,
               detail={"code": code, "max_uses": body.max_uses, "expires_days": body.expires_days})
        result = _invite_row(row)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return result


@router.post("/invites/{code}/revoke")
async def revoke_invite(code: str, admin: dict = Depends(get_admin),
                        db: AsyncSession = Depends(get_db)):
    row = await db.get(InviteCode, code)
    if row is None:
        raise HTTPException(status_code=404, detail="invite not found")
    try:
        row.expires_at = tokens._now_naive()
        _audit(db, admin, "admin.invite.revoke", user_id=None, detail={"code": code})
        result = _invite_row(row)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return result


# ── flags ─────────────────────────────────────────────────────────────────────
@router.get("/flags")
async def list_flags(db: AsyncSession = Depends(get_db)):
    return await flags.get_flags(db)


class FlagReq(BaseModel):
    key: str
    value: bool


@router.post("/flags")
async def set_flag(body: FlagReq, admin: dict = Depends(get_admin),
                   db: AsyncSession = Depends(get_db)):
    try:
        result = await flags.set_flag(db, body.key, body.value)
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))
    _audit(db, admin, "admin.flag.set", user_id=None,
           detail={"key": body.key, "value": body.value})
    await db.commit()
    return result


# ── gateway balance / health (never let a down gateway 500 the console) ────────
@router.get("/balances")
async def gateway_balances():
    headers = {"Authorization": f"Bearer {tokens.sign_gateway_token('admin')}"}
    async with httpx.AsyncClient(timeout=10.0, trust_env=False) as client:
        try:
            resp = await client.get(f"{CONFIG.gateway_base}/v1/balance", headers=headers)
            resp.raise_for_status()
            balance = resp.json()
        except Exception as exc:
            balance = {"error": str(exc)}
        try:
            resp = await client.get(f"{CONFIG.gateway_base}/health", headers=headers)
            resp.raise_for_status()
            health = resp.json()
        except Exception as exc:
            health = {"error": str(exc)}
    return {"balance": balance, "health": health}


# ── audit log ─────────────────────────────────────────────────────────────────
@router.get("/audit")
async def list_audit(limit: int = 100, db: AsyncSession = Depends(get_db)):
    limit = max(1, min(limit, 500))
    rows = (
        await db.execute(
            select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit)
        )
    ).scalars().all()
    return [
        {
            "id": r.id,
            "user_id": r.user_id,
            "event": r.event,
            "ip": r.ip,
            "detail": r.detail,
            "created_at": _iso(r.created_at),
        }
        for r in rows
    ]


# ── logout ────────────────────────────────────────────────────────────────────
@router.post("/logout")
async def admin_logout(response: Response):
    response.delete_cookie(CONFIG.admin_cookie_name, path="/")
    return {"ok": True}
