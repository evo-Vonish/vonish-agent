"""Browser-facing bridge to the configured external identity provider.

The browser receives only opaque cookies. Passwords and OIDC tokens never pass
through browser-readable storage, and this application contains no registration
or local credential database.
"""

from __future__ import annotations

import hmac
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from core.auth import (
    User,
    _account_user_uuid,
    get_current_user,
    is_account_admin_subject,
    is_account_admin_user,
)
from core.config import settings
from db.models import AccountSession, OidcTransaction, User as UserModel
from db.session import get_db
from services.account_session_service import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    TRANSACTION_COOKIE,
    decrypt_tokens,
    encrypt_tokens,
    opaque_secret,
    pkce_challenge,
    secret_hash,
)
from services.identity_provider import (
    IdentityRejected,
    IdentityUnavailable,
    get_identity_provider,
)

router = APIRouter(prefix="/api/account")

# The Tokyo OIDC application predates the BFF route and is registered with
# /auth/callback. Caddy rewrites that public callback to /api/account/callback;
# a root-scoped, short-lived HttpOnly cookie works for both URLs and contains no
# provider token or user data.
TRANSACTION_COOKIE_PATH = "/"


def _callback_uri(request: Request) -> str:
    configured = settings.account_oidc_redirect_uri.strip()
    return configured or f"{str(request.base_url).rstrip('/')}/api/account/callback"


def _auth_failure(code: str) -> RedirectResponse:
    safe = code if code.replace("_", "").isalnum() else "login_failed"
    return RedirectResponse(url=f"/?auth_error={safe}", status_code=303)


async def _provision_user(db: AsyncSession, user: User) -> None:
    uid = UUID(user.id)
    existing = await db.get(UserModel, uid)
    if existing is None:
        db.add(
            UserModel(
                id=uid,
                username=(user.username or user.id)[:100],
                email=(user.email or "").strip() or None,
            )
        )
    else:
        existing.username = (user.username or user.id)[:100]
        if user.email:
            existing.email = user.email
    try:
        await db.commit()
    except Exception:
        await db.rollback()


@router.get("/config")
async def account_config():
    provider = get_identity_provider()
    issuer = provider.issuer
    return {
        "account_required": settings.auth_required,
        "login_enabled": provider.configured,
        "website_url": settings.account_website_url or issuer,
        "registration_url": settings.account_registration_url,
        "login_url": "/api/account/login" if provider.configured else "",
        "logout_url": "/api/account/logout" if provider.configured else "",
    }


@router.get("/login")
async def login(request: Request, db: AsyncSession = Depends(get_db)):
    provider = get_identity_provider()
    if not provider.configured:
        raise HTTPException(status_code=503, detail={"code": "account_mode_off"})
    transaction_secret = opaque_secret()
    state_value = opaque_secret()
    verifier = opaque_secret(64)
    nonce = opaque_secret()
    now = datetime.now(timezone.utc)
    db.add(
        OidcTransaction(
            id_hash=secret_hash(transaction_secret),
            state_hash=secret_hash(state_value),
            verifier=verifier,
            nonce=nonce,
            expires_at=now + timedelta(minutes=10),
        )
    )
    await db.commit()
    scopes = settings.account_oidc_scopes.split()
    if settings.account_oidc_audience_scope:
        scopes.append(settings.account_oidc_audience_scope)
    try:
        url = await provider.authorization_url(
            {
                "client_id": settings.account_oidc_client_id,
                "redirect_uri": _callback_uri(request),
                "response_type": "code",
                "scope": " ".join(dict.fromkeys(scopes)),
                "state": state_value,
                "nonce": nonce,
                "code_challenge": pkce_challenge(verifier),
                "code_challenge_method": "S256",
            }
        )
    except (IdentityRejected, IdentityUnavailable) as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "account_unreachable", "message": "account authority is unavailable"},
        ) from exc
    response = RedirectResponse(url, status_code=302)
    response.set_cookie(
        TRANSACTION_COOKIE,
        transaction_secret,
        max_age=600,
        secure=settings.is_cloud,
        httponly=True,
        samesite="lax",
        path=TRANSACTION_COOKIE_PATH,
    )
    return response


@router.get("/callback")
async def callback(
    request: Request,
    code: str | None = Query(default=None),
    state_value: str | None = Query(default=None, alias="state"),
    error: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
):
    secret = request.cookies.get(TRANSACTION_COOKIE, "")
    transaction = await db.get(OidcTransaction, secret_hash(secret)) if secret else None
    now = datetime.now(timezone.utc)
    if error or not transaction or transaction.expires_at <= now or not code or not state_value:
        return _auth_failure(error or "invalid_authorization_response")
    if not hmac.compare_digest(transaction.state_hash, secret_hash(state_value)):
        return _auth_failure("invalid_authorization_state")
    verifier, nonce = transaction.verifier, transaction.nonce
    await db.delete(transaction)
    await db.commit()

    provider = get_identity_provider()
    try:
        tokens = await provider.exchange_code(code, _callback_uri(request), verifier)
        id_claims = await provider.validate_id_token(str(tokens["id_token"]), nonce)
        identity = await provider.authenticate_access_token(str(tokens["access_token"]))
        if str(id_claims.get("sub") or "") != identity.subject:
            return _auth_failure("identity_mismatch")
    except (IdentityRejected, IdentityUnavailable, KeyError, TypeError, ValueError):
        return _auth_failure("login_failed")

    user = User(
        id=_account_user_uuid(identity.subject),
        username=identity.username,
        email=identity.email,
    )
    session_secret = opaque_secret()
    csrf_secret = opaque_secret()
    db.add(
        AccountSession(
            id_hash=secret_hash(session_secret),
            issuer=identity.issuer,
            subject=identity.subject,
            username=user.username,
            email=user.email,
            encrypted_tokens=encrypt_tokens(tokens),
            csrf_hash=secret_hash(csrf_secret),
            expires_at=now + timedelta(days=30),
        )
    )
    await db.commit()
    await _provision_user(db, user)
    home_path = "/admin" if is_account_admin_subject(identity.subject) else "/"
    response = RedirectResponse(url=home_path, status_code=303)
    response.delete_cookie(TRANSACTION_COOKIE, path=TRANSACTION_COOKIE_PATH)
    response.set_cookie(
        SESSION_COOKIE,
        session_secret,
        max_age=30 * 86400,
        secure=settings.is_cloud,
        httponly=True,
        samesite="strict",
        path="/",
    )
    response.set_cookie(
        CSRF_COOKIE,
        csrf_secret,
        max_age=30 * 86400,
        secure=settings.is_cloud,
        httponly=False,
        samesite="strict",
        path="/",
    )
    return response


@router.get("/me")
async def me(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    provider = get_identity_provider()
    profile = await provider.userinfo(str(getattr(request.state, "access_token", "")))
    resolved = user.model_copy(
        update={
            "username": str(profile.get("name") or profile.get("preferred_username") or user.username),
            "email": str(profile.get("email") or user.email or ""),
        }
    )
    await _provision_user(db, resolved)
    is_admin = is_account_admin_user(resolved)
    return {
        "id": resolved.id,
        "username": resolved.username,
        "email": resolved.email,
        "is_admin": is_admin,
        "home_path": "/admin" if is_admin else "/",
    }


@router.post("/logout")
async def logout(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    del user
    provider = get_identity_provider()
    session_hash = str(getattr(request.state, "account_session_hash", ""))
    row = await db.get(AccountSession, session_hash) if session_hash else None
    id_token = ""
    refresh_token = ""
    if row is not None:
        try:
            tokens = decrypt_tokens(row.encrypted_tokens)
            id_token = str(tokens.get("id_token") or "")
            refresh_token = str(tokens.get("refresh_token") or "")
        except ValueError:
            pass
        await db.delete(row)
        await db.commit()
    if refresh_token:
        await provider.revoke(refresh_token)
    params = {
        "client_id": settings.account_oidc_client_id,
        "post_logout_redirect_uri": f"{str(request.base_url).rstrip('/')}/",
    }
    if id_token:
        params["id_token_hint"] = id_token
    try:
        logout_url = await provider.end_session_url(params)
    except (IdentityRejected, IdentityUnavailable):
        logout_url = ""
    response = JSONResponse({"logout_url": logout_url})
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")
    return response
