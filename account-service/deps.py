"""Shared dependencies: current-user resolution + the rate limiter."""

from __future__ import annotations

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import CONFIG
from db import get_db
from models import User
from tokens import TokenError, decode_access_token


def client_ip(request: Request) -> str:
    """The REAL client IP, correct behind the Caddy reverse proxy.

    The backend listens on 127.0.0.1 only, so the ONLY thing that reaches it is our own
    Caddy — which means X-Forwarded-For / X-Real-IP are trustworthy here (an outside
    client can't reach the socket to spoof them). Without this, get_remote_address returns
    the proxy's IP, so EVERY user shares ONE rate-limit bucket (global limiting) and a few
    requests 429 everyone. Falls back to the socket peer when no proxy header is present
    (e.g. the test client / direct local calls)."""
    xff = request.headers.get("x-forwarded-for")
    if xff:
        first = xff.split(",")[0].strip()
        if first:
            return first
    xri = request.headers.get("x-real-ip")
    if xri and xri.strip():
        return xri.strip()
    return get_remote_address(request)


# Rate limiter: keyed by the REAL client IP (see client_ip). Shared Redis on the server
# (ACCOUNT_REDIS_URL), in-memory locally; in_memory_fallback keeps the API up if Redis blips.
limiter = Limiter(
    key_func=client_ip,
    storage_uri=CONFIG.redis_url or "memory://",
    in_memory_fallback_enabled=True,
)

_bearer = HTTPBearer(auto_error=True)


async def get_current_user(
    request: Request,
    cred: HTTPAuthorizationCredentials = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    try:
        claims = decode_access_token(cred.credentials)
    except TokenError:
        raise HTTPException(status_code=401, detail="invalid or expired token")
    uid = claims.get("sub")
    user = (
        (await db.execute(select(User).where(User.id == uid))).scalar_one_or_none() if uid else None
    )
    if user is None:
        raise HTTPException(status_code=401, detail="invalid or expired token")
    # allowlist: active + pending_review (usable-but-bounded) may call the API; disabled
    # (banned) and claiming (pre-activation shell) may not. A disabled user carries a
    # still-valid token until it expires; return a distinct 403 so downstream clients can
    # show a proper "banned"/"pending" reaction instead of a generic auth failure.
    if user.status not in ("active", "pending_review"):
        raise HTTPException(
            status_code=403,
            detail={"code": "account_disabled", "message": "this account has been disabled"},
        )
    return user


async def require_admin(user: User = Depends(get_current_user)) -> User:
    # An admin must be fully 'active' — a pending_review account can never act as admin.
    if user.role != "admin" or user.status != "active":
        raise HTTPException(status_code=403, detail="admin only")
    return user
