"""Authentication boundary for local development and external OIDC.

There is intentionally no local account registry. With ``AUTH_REQUIRED=false``
the app uses a fixed development principal. With authentication enabled, all
credentials and account lifecycle are delegated to the configured provider.
"""

from __future__ import annotations

import hmac
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from core.config import settings
from db.models import AccountSession, User as UserModel
from db.session import get_session_maker
from services.account_session_service import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    decrypt_tokens,
    encrypt_tokens,
    secret_hash,
)
from services.identity_provider import (
    ExternalIdentity,
    IdentityRejected,
    IdentityUnavailable,
    get_identity_provider,
)

DEV_USER_ID = "mock-user-001"
DEV_USER_UUID = uuid.UUID("00000000-0000-0000-0000-000000000001")


class User(BaseModel):
    """Authenticated principal exposed to API handlers."""

    id: str = DEV_USER_ID
    username: str = "developer"
    email: str = "dev@example.com"
    avatar_url: str = ""
    preferences: dict[str, Any] = Field(default_factory=dict)
    is_authenticated: bool = True


security = HTTPBearer(auto_error=False)


def _dev_user() -> User:
    return User(id=DEV_USER_ID, username="developer", email="dev@example.com")


def _account_user_uuid(subject: str) -> str:
    """Preserve the UUID mapping already used by the live ZITADEL deployment."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"vonish-account-subject:{subject}"))


def account_admin_subjects() -> frozenset[str]:
    """Return the server-controlled allowlist of immutable OIDC subjects."""
    normalized = settings.account_admin_subjects.replace(",", " ")
    return frozenset(value for value in normalized.split() if value)


def is_account_admin_subject(subject: str) -> bool:
    return bool(subject) and subject in account_admin_subjects()


def is_account_admin_user(user: User) -> bool:
    return any(user.id == _account_user_uuid(subject) for subject in account_admin_subjects())


def _user_from_identity(identity: ExternalIdentity) -> User:
    return User(
        id=_account_user_uuid(identity.subject),
        username=identity.username or identity.subject,
        email=identity.email,
        is_authenticated=True,
    )


async def _provision_user(user: User) -> None:
    """JIT-provision the app profile; the provider remains account authority."""
    try:
        uid = uuid.UUID(user.id)
    except (ValueError, AttributeError):
        return
    maker = get_session_maker()
    async with maker() as db:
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
            # A profile refresh (for example an email uniqueness collision) must
            # never turn a valid provider session into an authentication outage.
            await db.rollback()


def _identity_error(exc: Exception) -> HTTPException:
    if isinstance(exc, IdentityUnavailable):
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "account_unreachable", "message": "account authority is unavailable"},
        )
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"code": "invalid_token", "message": "Invalid authentication token"},
    )


async def authenticate_access_token(token: str) -> User:
    provider = get_identity_provider()
    if not provider.configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "account_mode_off", "message": "external identity is not configured"},
        )
    try:
        identity = await provider.authenticate_access_token(token)
    except (IdentityRejected, IdentityUnavailable) as exc:
        raise _identity_error(exc) from exc
    user = _user_from_identity(identity)
    await _provision_user(user)
    return user


async def _authenticate_session(
    session_secret: str,
    *,
    require_csrf: bool = False,
    csrf_cookie: str = "",
    csrf_header: str = "",
) -> tuple[User, str, str, str]:
    key = secret_hash(session_secret)
    maker = get_session_maker()
    provider = get_identity_provider()
    async with maker() as db:
        row = await db.get(AccountSession, key)
        now = datetime.now(timezone.utc)
        if row is None or row.expires_at <= now:
            if row is not None:
                await db.delete(row)
                await db.commit()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"code": "session_expired", "message": "Account session has expired"},
            )
        if row.issuer.rstrip("/") != provider.issuer:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"code": "session_invalid", "message": "Account session issuer changed"},
            )
        if require_csrf and (
            not csrf_cookie
            or not csrf_header
            or not hmac.compare_digest(csrf_cookie, csrf_header)
            or not hmac.compare_digest(secret_hash(csrf_cookie), row.csrf_hash)
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "csrf_failed", "message": "CSRF validation failed"},
            )
        try:
            tokens = decrypt_tokens(row.encrypted_tokens)
        except ValueError as exc:
            await db.delete(row)
            await db.commit()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"code": "session_invalid", "message": "Account session is invalid"},
            ) from exc

        access_token = str(tokens.get("access_token") or "")
        try:
            identity = await provider.authenticate_access_token(access_token)
        except IdentityRejected:
            refresh_token = str(tokens.get("refresh_token") or "")
            if not refresh_token:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail={"code": "session_expired", "message": "Account session has expired"},
                )
            try:
                refreshed = await provider.refresh(refresh_token)
                refreshed.setdefault("refresh_token", refresh_token)
                if tokens.get("id_token"):
                    refreshed.setdefault("id_token", tokens["id_token"])
                tokens = refreshed
                access_token = str(tokens["access_token"])
                identity = await provider.authenticate_access_token(access_token)
            except (IdentityRejected, IdentityUnavailable) as exc:
                raise _identity_error(exc) from exc
            row.encrypted_tokens = encrypt_tokens(tokens)
        except IdentityUnavailable as exc:
            raise _identity_error(exc) from exc

        if identity.subject != row.subject:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"code": "identity_mismatch", "message": "Account session identity changed"},
            )
        user = _user_from_identity(identity)
        row.username = user.username
        row.email = user.email
        row.last_seen_at = now
        await db.commit()

    await _provision_user(user)
    return user, access_token, str(tokens.get("id_token") or ""), key


async def authenticate_connection(
    *, access_token: str = "", session_secret: str = ""
) -> User:
    """Authenticate a bearer token or same-origin cookie connection (e.g. WS)."""
    if not settings.auth_required:
        return _dev_user()
    if access_token:
        return await authenticate_access_token(access_token)
    if session_secret:
        user, _, _, _ = await _authenticate_session(session_secret)
        return user
    raise HTTPException(status_code=401, detail={"code": "missing_session"})


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
) -> User:
    """Resolve either an OIDC bearer or an opaque HttpOnly browser session."""
    if not settings.auth_required:
        return _dev_user()
    provider = get_identity_provider()
    if not provider.configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "account_mode_off", "message": "external identity is not configured"},
        )
    if credentials:
        user = await authenticate_access_token(credentials.credentials)
        request.state.access_token = credentials.credentials
        return user

    session_secret = request.cookies.get(SESSION_COOKIE, "")
    if not session_secret:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "missing_session", "message": "Missing account session"},
        )
    unsafe = request.method.upper() not in {"GET", "HEAD", "OPTIONS"}
    user, access_token, id_token, session_hash = await _authenticate_session(
        session_secret,
        require_csrf=unsafe,
        csrf_cookie=request.cookies.get(CSRF_COOKIE, ""),
        csrf_header=request.headers.get("x-csrf-token", ""),
    )
    request.state.access_token = access_token
    request.state.id_token = id_token
    request.state.account_session_hash = session_hash
    return user


async def require_account_admin(user: User = Depends(get_current_user)) -> User:
    """Fail closed unless the authenticated principal is an allowlisted admin."""
    if not is_account_admin_user(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "admin_required", "message": "Administrator access required"},
        )
    return user


async def optional_user(request: Request) -> User | None:
    header = request.headers.get("authorization", "")
    try:
        if header.lower().startswith("bearer "):
            return await authenticate_access_token(header.split(" ", 1)[1].strip())
        if request.cookies.get(SESSION_COOKIE):
            return await get_current_user(request, None)
    except HTTPException:
        return None
    return None if settings.auth_required else _dev_user()
