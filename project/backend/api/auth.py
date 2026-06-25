"""Authentication API for small private deployments."""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from core.auth import (
    User,
    create_access_token,
    find_configured_user,
    get_current_user,
    verify_configured_password,
)
from core.config import settings
from db.models import User as UserModel
from db.session import get_db

router = APIRouter(prefix="/api/auth")


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=100)
    password: str = Field(..., min_length=1, max_length=500)


class AuthUserResponse(BaseModel):
    id: str
    username: str
    email: str = ""
    auth_required: bool


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in_minutes: int
    user: AuthUserResponse


async def _ensure_db_user(db: AsyncSession, user_id: str, username: str, email: str) -> None:
    try:
        uid = UUID(user_id)
    except ValueError:
        return
    existing = await db.get(UserModel, uid)
    if existing:
        changed = False
        if existing.username != username:
            existing.username = username
            changed = True
        if email and existing.email != email:
            existing.email = email
            changed = True
        if changed:
            await db.commit()
        return
    db.add(UserModel(id=uid, username=username, email=email or None))
    await db.commit()


@router.post("/login", response_model=LoginResponse)
async def login(request: LoginRequest, db: AsyncSession = Depends(get_db)):
    if not settings.auth_required:
        raise HTTPException(status_code=400, detail="Authentication is disabled in local dev mode")

    configured = find_configured_user(request.username)
    if configured is None or not verify_configured_password(configured, request.password):
        raise HTTPException(status_code=401, detail="Invalid username or password")

    await _ensure_db_user(db, configured.id, configured.username, configured.email)
    token = create_access_token(
        configured.id,
        expires_delta=timedelta(minutes=settings.access_token_expire_minutes),
        extra={"username": configured.username, "email": configured.email},
    )
    user = AuthUserResponse(
        id=configured.id,
        username=configured.username,
        email=configured.email,
        auth_required=True,
    )
    return LoginResponse(
        access_token=token,
        expires_in_minutes=settings.access_token_expire_minutes,
        user=user,
    )


@router.get("/me", response_model=AuthUserResponse)
async def me(user: User = Depends(get_current_user)):
    return AuthUserResponse(
        id=user.id,
        username=user.username,
        email=user.email,
        auth_required=settings.auth_required,
    )
