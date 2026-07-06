"""Account proxy — bridges the desktop client to the standalone account-service.

The account-service (see ../../account-service) is the single identity authority.
This router proxies login / refresh / logout / me to it over HTTP and provisions a
local app ``User`` row keyed by the account-service user id (a UUID) so per-user
data scoping works. The account-service signs access tokens with the SHARED
``SECRET_KEY``, so this app's ``core.auth.get_current_user`` validates those tokens
directly on every other endpoint — no second verification needed here.

The desktop client is LOGIN-ONLY; registration happens on the account website
(``ACCOUNT_WEBSITE_URL``). A disabled (banned) account surfaces as HTTP 403 with
``{"code": "account_disabled"}`` from the account-service, which the client turns
into a "banned" screen.
"""

from __future__ import annotations

from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import settings
from core.logging import get_logger
from db.models import User as UserModel
from db.session import get_db

logger = get_logger(__name__)

router = APIRouter(prefix="/api/account")

_TIMEOUT = httpx.Timeout(15.0, connect=5.0)
_UNREACHABLE = {"code": "account_unreachable", "message": "account service is unreachable"}


def _client() -> httpx.AsyncClient:
    """An httpx client for talking to the account service.

    trust_env=False keeps proxy/env settings out of the loop; verify follows
    ACCOUNT_TLS_VERIFY so the self-signed 小窝 deployment (34443) works when set
    false, while a real cert keeps verification on by default.
    """
    return httpx.AsyncClient(timeout=_TIMEOUT, trust_env=False,
                             verify=settings.account_tls_verify)


def _base() -> str:
    base = (settings.account_service_base or "").rstrip("/")
    if not base:
        raise HTTPException(
            status_code=503,
            detail={"code": "account_mode_off", "message": "account service is not configured"},
        )
    return base


def _err(resp: httpx.Response) -> dict:
    """Normalize an account-service error body to {code, message}."""
    try:
        body = resp.json()
    except Exception:
        return {"code": "account_error", "message": (resp.text or "")[:300]}
    detail = body.get("detail", body) if isinstance(body, dict) else body
    if isinstance(detail, dict):
        return {"code": str(detail.get("code") or "account_error"), "message": str(detail.get("message") or "")}
    return {"code": "account_error", "message": str(detail)[:300]}


async def _provision_user(db: AsyncSession, user_obj: dict) -> None:
    """Get-or-create the local app user keyed by the account-service user id.

    account-service ids are uuid4 hex strings, which are valid UUIDs, so they map
    straight onto the app's UUID-keyed User table. Best-effort: a provisioning
    hiccup must not block a successful login.
    """
    uid_raw = str(user_obj.get("id") or "").strip()
    try:
        uid = UUID(uid_raw)
    except (ValueError, AttributeError):
        return
    username = str(user_obj.get("username") or uid_raw)
    email = user_obj.get("email") or None
    try:
        existing = await db.get(UserModel, uid)
        if existing is None:
            db.add(UserModel(id=uid, username=username, email=email))
            await db.commit()
            return
        changed = False
        if username and existing.username != username:
            existing.username = username
            changed = True
        if email and existing.email != email:
            existing.email = email
            changed = True
        if changed:
            await db.commit()
    except Exception as exc:  # never fail the login on a provisioning glitch
        logger.warning(f"account user provisioning skipped: {exc}")
        await db.rollback()


class LoginReq(BaseModel):
    identifier: str = Field(..., min_length=1, max_length=255)
    password: str = Field(..., min_length=1, max_length=500)


class RefreshReq(BaseModel):
    refresh_token: str = Field(..., min_length=1)


class LogoutReq(BaseModel):
    refresh_token: str | None = None


@router.get("/config")
async def account_config():
    """Public: tells the client whether login is required and where to register."""
    return {
        "account_required": bool(settings.account_service_base) and settings.auth_required,
        "login_enabled": bool(settings.account_service_base),
        "website_url": settings.account_website_url or (settings.account_service_base or ""),
    }


@router.post("/login")
async def login(body: LoginReq, db: AsyncSession = Depends(get_db)):
    try:
        async with _client() as client:
            resp = await client.post(
                f"{_base()}/api/auth/login",
                json={"identifier": body.identifier, "password": body.password},
            )
    except httpx.HTTPError as exc:
        logger.warning(f"account login proxy failed: {exc}")
        raise HTTPException(status_code=502, detail=_UNREACHABLE)
    if resp.status_code >= 400:
        raise HTTPException(status_code=resp.status_code, detail=_err(resp))
    data = resp.json()
    user_obj = data.get("user") or {}
    await _provision_user(db, user_obj)
    return {
        "access_token": data.get("access_token"),
        "refresh_token": data.get("refresh_token"),
        "expires_in": data.get("expires_in"),
        "user": {
            "id": user_obj.get("id"),
            "username": user_obj.get("username"),
            "email": user_obj.get("email"),
        },
    }


@router.post("/refresh")
async def refresh(body: RefreshReq):
    try:
        async with _client() as client:
            resp = await client.post(
                f"{_base()}/api/auth/refresh",
                json={"refresh_token": body.refresh_token},
            )
    except httpx.HTTPError as exc:
        logger.warning(f"account refresh proxy failed: {exc}")
        raise HTTPException(status_code=502, detail=_UNREACHABLE)
    if resp.status_code >= 400:
        raise HTTPException(status_code=resp.status_code, detail=_err(resp))
    data = resp.json()
    return {
        "access_token": data.get("access_token"),
        "refresh_token": data.get("refresh_token"),
        "expires_in": data.get("expires_in"),
    }


@router.post("/logout")
async def logout(body: LogoutReq):
    """Best-effort: revoke the refresh token upstream, always succeed locally."""
    if body.refresh_token and settings.account_service_base:
        try:
            async with _client() as client:
                await client.post(
                    f"{_base()}/api/auth/logout",
                    json={"refresh_token": body.refresh_token},
                )
        except httpx.HTTPError:
            pass
    return {"status": "logged_out"}


@router.get("/me")
async def me(authorization: str | None = Header(default=None)):
    """Ban detector: forwards the client's access token to the account-service.

    Returns the account profile, 401 if the token is expired/invalid (client should
    refresh), or 403 {"code": "account_disabled"} if the account has been banned.
    """
    if not authorization:
        raise HTTPException(status_code=401, detail={"code": "missing_token", "message": "no token"})
    try:
        async with _client() as client:
            resp = await client.get(f"{_base()}/api/auth/me", headers={"Authorization": authorization})
    except httpx.HTTPError as exc:
        logger.warning(f"account me proxy failed: {exc}")
        raise HTTPException(status_code=502, detail=_UNREACHABLE)
    if resp.status_code >= 400:
        raise HTTPException(status_code=resp.status_code, detail=_err(resp))
    return resp.json()
