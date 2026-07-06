"""HTTP API: register / login / refresh / logout + OAuth2 PKCE (browser->client)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

import billing
import flags
import service
import tokens
from config import CONFIG
from db import get_db
from deps import get_current_user, limiter, require_admin
from models import User

router = APIRouter(prefix="/api")


def _bearer_bundle(access: str, refresh: str | None = None) -> dict:
    body = {"access_token": access, "token_type": "bearer", "expires_in": CONFIG.access_ttl_minutes * 60}
    if refresh is not None:
        body["refresh_token"] = refresh
    return body


async def _issue_session(db, user: User, *, device_label: str | None = None) -> dict:
    refresh = await tokens.issue_refresh_token(db, user.id, device_label=device_label)
    access = tokens.sign_access_token(user.id, scope=["account"])
    body = _bearer_bundle(access, refresh)
    body["user"] = {"id": user.id, "username": user.username, "email": user.email}
    return body


# ── auth ────────────────────────────────────────────────────────────────────
class RegisterReq(BaseModel):
    invite_code: str
    username: str | None = Field(default=None, min_length=3, max_length=64)
    email: str | None = None
    password: str | None = Field(default=None, min_length=8, max_length=128)


@router.post("/auth/register")
@limiter.limit("5/hour")
async def register(request: Request, body: RegisterReq, db: AsyncSession = Depends(get_db)):
    if await flags.get_flag(db, "maintenance_mode"):
        raise HTTPException(status_code=503, detail={"code": "maintenance", "message": "service under maintenance"})
    if not await flags.get_flag(db, "registration_enabled"):
        raise HTTPException(status_code=403, detail={"code": "registration_disabled", "message": "registration is currently disabled"})
    try:
        user = await service.register_user(
            db, invite_code=body.invite_code, username=body.username,
            email=body.email, password=body.password,
        )
    except service.AuthError as exc:
        await db.rollback()
        raise HTTPException(status_code=400, detail={"code": exc.code, "message": str(exc)})
    resp = await _issue_session(db, user, device_label="registration")
    await db.commit()
    return resp


class LoginReq(BaseModel):
    identifier: str  # username or email
    password: str


@router.post("/auth/login")
@limiter.limit("10/minute")
async def login(request: Request, body: LoginReq, db: AsyncSession = Depends(get_db)):
    if await flags.get_flag(db, "maintenance_mode"):
        raise HTTPException(status_code=503, detail={"code": "maintenance", "message": "service under maintenance"})
    if not await flags.get_flag(db, "login_enabled"):
        raise HTTPException(status_code=403, detail={"code": "login_disabled", "message": "login is currently disabled"})
    try:
        user = await service.authenticate(db, body.identifier, body.password)
    except service.AuthError as exc:
        await db.commit()  # persist failed-attempt count / lock
        raise HTTPException(status_code=401, detail={"code": exc.code, "message": str(exc)})
    resp = await _issue_session(db, user, device_label="password login")
    await db.commit()
    return resp


class RefreshReq(BaseModel):
    refresh_token: str


@router.post("/auth/refresh")
@limiter.limit("30/minute")
async def refresh(request: Request, body: RefreshReq, db: AsyncSession = Depends(get_db)):
    try:
        new_refresh, uid = await tokens.rotate_refresh_token(db, body.refresh_token)
    except tokens.TokenReuse:
        await db.commit()  # family already revoked inside rotate
        raise HTTPException(status_code=401, detail={"code": "token_reuse", "message": "session revoked; log in again"})
    except tokens.TokenError as exc:
        await db.rollback()
        raise HTTPException(status_code=401, detail={"code": "invalid_refresh", "message": str(exc)})
    access = tokens.sign_access_token(uid, scope=["account"])
    await db.commit()
    return _bearer_bundle(access, new_refresh)


@router.post("/auth/logout")
async def logout(body: RefreshReq, db: AsyncSession = Depends(get_db)):
    await tokens.revoke_one(db, body.refresh_token)
    await db.commit()
    return {"status": "logged_out"}


@router.post("/auth/logout-all")
async def logout_all(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    n = await tokens.revoke_all_for_user(db, user.id)
    await db.commit()
    return {"status": "logged_out_all", "revoked": n}


@router.get("/auth/me")
async def me(user: User = Depends(get_current_user)):
    return {
        "id": user.id, "username": user.username, "email": user.email,
        "role": user.role, "email_verified": user.email_verified_at is not None,
    }


# ── OAuth2 + PKCE (browser login -> desktop client) ──────────────────────────
class AuthorizeReq(BaseModel):
    code_challenge: str
    code_challenge_method: str = "S256"
    redirect_uri: str | None = None
    scope: str | None = None
    state: str | None = None


@router.post("/oauth/authorize")
async def oauth_authorize(
    body: AuthorizeReq,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),  # the user is already logged in in the browser
):
    """The 'consent' action: an authenticated browser session mints a one-time code
    bound to the client's PKCE challenge. The client later exchanges it + verifier."""
    code = await tokens.issue_auth_code(
        db, user.id, body.code_challenge, method=body.code_challenge_method,
        redirect_uri=body.redirect_uri, scope=body.scope,
    )
    await db.commit()
    return {"code": code, "redirect_uri": body.redirect_uri, "state": body.state}


class TokenReq(BaseModel):
    grant_type: str = "authorization_code"
    code: str
    code_verifier: str
    redirect_uri: str | None = None


@router.post("/oauth/token")
@limiter.limit("30/minute")
async def oauth_token(request: Request, body: TokenReq, db: AsyncSession = Depends(get_db)):
    if body.grant_type != "authorization_code":
        raise HTTPException(status_code=400, detail={"code": "unsupported_grant_type"})
    try:
        uid = await tokens.exchange_auth_code(
            db, body.code, body.code_verifier, redirect_uri=body.redirect_uri
        )
    except tokens.TokenError as exc:
        await db.rollback()
        raise HTTPException(status_code=400, detail={"code": "invalid_grant", "message": str(exc)})
    refresh = await tokens.issue_refresh_token(db, uid, device_label="oauth pkce")
    access = tokens.sign_access_token(uid, scope=["account"])
    await db.commit()
    return _bearer_bundle(access, refresh)


# ── billing ──────────────────────────────────────────────────────────────────
class CreditReq(BaseModel):
    user_id: str
    amount: int = Field(gt=0)
    idempotency_key: str
    reason: str = "topup"


class DebitReq(BaseModel):
    user_id: str
    amount: int = Field(gt=0)
    idempotency_key: str
    reason: str = "usage"


@router.get("/billing/quota")
async def billing_quota(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    return await billing.quota_status(db, user.id)


@router.post("/billing/credit")
async def billing_credit(body: CreditReq, db: AsyncSession = Depends(get_db),
                         _admin: User = Depends(require_admin)):
    try:
        r = await billing.credit(db, body.user_id, body.amount, idem_key=body.idempotency_key, reason=body.reason)
    except billing.BillingError as exc:
        await db.rollback()
        raise HTTPException(status_code=400, detail={"code": exc.code, "message": str(exc)})
    await db.commit()
    return r


@router.post("/billing/debit")
async def billing_debit(body: DebitReq, db: AsyncSession = Depends(get_db),
                        _admin: User = Depends(require_admin)):
    try:
        r = await billing.debit(db, body.user_id, body.amount, idem_key=body.idempotency_key, reason=body.reason)
    except billing.BillingError as exc:
        await db.rollback()
        raise HTTPException(status_code=400, detail={"code": exc.code, "message": str(exc)})
    await db.commit()
    return r
