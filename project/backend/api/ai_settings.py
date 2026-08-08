"""AI service mode + Official gateway routes.

- GET  /api/ai-settings          -> current mode + whether the user has custom keys
- POST /api/ai-settings/mode     -> persist official | custom
- GET  /api/ai-official/status   -> MOCK gateway limits/status (limits_mocked=true)
- POST /api/ai-official/token    -> mint a short-lived placeholder gateway token
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from core.auth import User, get_current_user
from core.config import settings
from db.session import get_db
from services.ai_settings_service import (
    fetch_official_status,
    get_effective_mode,
    has_custom_config,
    issue_gateway_token,
    set_mode,
)

router = APIRouter(prefix="/api")


class AiSettingsResponse(BaseModel):
    mode: Literal["official", "custom"]
    has_custom_config: bool
    official_available: bool
    official_gateway_base: str


class SetModeRequest(BaseModel):
    mode: Literal["official", "custom"]


class SetModeResponse(BaseModel):
    mode: Literal["official", "custom"]


class OfficialStatusResponse(BaseModel):
    service: str
    status: str
    daily_limit_tokens: int
    daily_used_tokens: int
    rate_limit_per_minute: int
    daily_cost_limit_cents: float
    daily_cost_used_cents: float
    limits_mocked: bool
    source: str = "mock"  # 'gateway' (real) | 'mock' (gateway unreachable)
    meter_backend: str | None = None


class OfficialTokenResponse(BaseModel):
    gateway_token: str
    token_type: str
    expires_in: int
    gateway_base: str


@router.get("/ai-settings", response_model=AiSettingsResponse)
async def get_ai_settings(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    mode = await get_effective_mode(db, user.id)
    return AiSettingsResponse(
        mode=mode,  # type: ignore[arg-type]
        has_custom_config=await has_custom_config(db, user.id),
        official_available=settings.official_gateway_enabled,
        official_gateway_base=settings.official_gateway_base,
    )


@router.post("/ai-settings/mode", response_model=SetModeResponse)
async def set_ai_mode(
    request: SetModeRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    mode = await set_mode(db, user.id, request.mode)
    return SetModeResponse(mode=mode)  # type: ignore[arg-type]


@router.get("/ai-official/status", response_model=OfficialStatusResponse)
async def get_official_status(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    # Real usage from the gateway when reachable; otherwise the mock (limits_mocked=true).
    data = await fetch_official_status(user.id)
    fields = OfficialStatusResponse.model_fields
    return OfficialStatusResponse(**{k: v for k, v in data.items() if k in fields})


@router.post("/ai-official/token", response_model=OfficialTokenResponse)
async def create_official_token(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    token, expires_in = await issue_gateway_token(user.id)
    return OfficialTokenResponse(
        gateway_token=token,
        token_type="bearer",
        expires_in=expires_in,
        gateway_base=settings.official_gateway_base,
    )
