"""Authentication helpers.

Local development keeps the historical mock user unless AUTH_REQUIRED=true.
Cloud mode can use a small environment-backed account registry and JWT bearer
tokens without forcing a database migration on existing local installs.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from pydantic import BaseModel, Field

from core.config import settings
from core.security import hash_password, verify_password

DEV_USER_ID = "mock-user-001"
DEV_USER_UUID = uuid.UUID("00000000-0000-0000-0000-000000000001")


class User(BaseModel):
    """Authenticated user visible to API handlers."""

    id: str = DEV_USER_ID
    username: str = "developer"
    email: str = "dev@example.com"
    avatar_url: str = ""
    preferences: dict[str, Any] = Field(default_factory=dict)
    is_authenticated: bool = True


@dataclass(frozen=True)
class ConfiguredUser:
    id: str
    username: str
    email: str = ""
    password: str = ""
    password_hash: str = ""
    salt: str = ""


security = HTTPBearer(auto_error=False)


def _stable_user_uuid(username: str, explicit_id: str | None = None) -> str:
    """Return a stable UUID string for a configured user."""
    if explicit_id:
        try:
            return str(uuid.UUID(str(explicit_id)))
        except ValueError:
            pass
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"vonish-agent-user:{username}"))


def _configured_users() -> dict[str, ConfiguredUser]:
    """Load small-cloud users from env.

    AUTH_USERS_JSON accepts:
      [{"username":"alice","password":"...","email":"a@example.com"}]

    For production, prefer password_hash + salt. Plain password support is only
    for small private deployments where the env file itself is protected.
    """
    users: dict[str, ConfiguredUser] = {}
    raw = (settings.auth_users_json or "").strip()
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                for item in parsed:
                    if not isinstance(item, dict):
                        continue
                    username = str(item.get("username") or "").strip()
                    if not username:
                        continue
                    user = ConfiguredUser(
                        id=_stable_user_uuid(username, item.get("id")),
                        username=username,
                        email=str(item.get("email") or ""),
                        password=str(item.get("password") or ""),
                        password_hash=str(item.get("password_hash") or ""),
                        salt=str(item.get("salt") or ""),
                    )
                    users[user.username.lower()] = user
        except Exception:
            # Do not fail local startup due to malformed optional auth config.
            pass

    admin_name = (settings.auth_admin_username or "").strip()
    if admin_name and settings.auth_admin_password:
        admin = ConfiguredUser(
            id=_stable_user_uuid(admin_name),
            username=admin_name,
            email=settings.auth_admin_email or "",
            password=settings.auth_admin_password,
        )
        users[admin.username.lower()] = admin
    return users


def find_configured_user(username: str) -> ConfiguredUser | None:
    return _configured_users().get(username.strip().lower())


def verify_configured_password(user: ConfiguredUser, password: str) -> bool:
    if user.password_hash and user.salt:
        return verify_password(password, user.password_hash, user.salt)
    if user.password:
        return password == user.password
    return False


def create_access_token(
    user_id: str,
    expires_delta: timedelta | None = None,
    secret_key: str | None = None,
    extra: dict[str, Any] | None = None,
) -> str:
    expires = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=settings.access_token_expire_minutes)
    )
    payload: dict[str, Any] = {
        "sub": user_id,
        "iat": datetime.now(timezone.utc),
        "exp": expires,
    }
    if extra:
        payload.update(extra)
    return jwt.encode(
        payload,
        secret_key or settings.secret_key,
        algorithm=settings.auth_token_algorithm,
    )


def _dev_user() -> User:
    return User(id=DEV_USER_ID, username="developer", email="dev@example.com")


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
) -> User:
    """Return the current user.

    AUTH_REQUIRED=false preserves local development behavior.
    AUTH_REQUIRED=true requires a valid Bearer token issued by /api/auth/login.
    """
    if not settings.auth_required:
        return _dev_user()

    if not credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authentication token",
        )

    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.secret_key,
            algorithms=[settings.auth_token_algorithm],
        )
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token",
        )

    user_id = str(payload.get("sub") or "").strip()
    username = str(payload.get("username") or "").strip()
    email = str(payload.get("email") or "").strip()
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token",
        )

    return User(
        id=user_id,
        username=username or user_id,
        email=email,
        is_authenticated=True,
    )


async def optional_user(request: Request) -> User | None:
    auth_header = request.headers.get("authorization", "")
    if auth_header.startswith("Bearer "):
        credentials = HTTPAuthorizationCredentials(
            scheme="Bearer",
            credentials=auth_header.removeprefix("Bearer ").strip(),
        )
        return await get_current_user(credentials)
    return None if settings.auth_required else _dev_user()


def hash_config_password(password: str) -> dict[str, str]:
    """Utility for admins creating AUTH_USERS_JSON entries."""
    hashed, salt = hash_password(password)
    return {"password_hash": hashed, "salt": salt}
