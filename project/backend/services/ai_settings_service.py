"""AI service mode: Official (Vonish gateway) vs Custom (user's own provider key).

This is the ONE place the call layer resolves *where the model config comes from*:
- official -> Vonish gateway base + a short-lived per-user gateway token
              (the real DeepSeek/Kimi key never leaves the server).
- custom   -> the user's own provider config (unchanged legacy behavior).

`resolve_model_config(db, user_id, provider)` is a drop-in replacement for
`get_default_api_config(db, user_id, provider)` at every model call site.
"""

from __future__ import annotations

import uuid
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import settings
from db.models import ApiProviderConfig, User
from services.api_config_service import ResolvedApiConfig, get_default_api_config

VALID_MODES = ("official", "custom")


# ---------------------------------------------------------------------------
# internal helpers
# ---------------------------------------------------------------------------
async def _load_user(db: AsyncSession, user_id: Any) -> User | None:
    """Load the User row, tolerating non-UUID ids (e.g. the dev mock user)."""
    try:
        uid = user_id if isinstance(user_id, uuid.UUID) else uuid.UUID(str(user_id))
    except (ValueError, TypeError, AttributeError):
        return None
    try:
        return await db.get(User, uid)
    except Exception:
        return None


async def has_custom_config(db: AsyncSession, user_id: Any) -> bool:
    """Whether the user has any saved custom provider config (legacy detection)."""
    stmt = (
        select(func.count())
        .select_from(ApiProviderConfig)
        .where(ApiProviderConfig.user_id == user_id)
    )
    return bool((await db.execute(stmt)).scalar() or 0)


def _issue_gateway_token(user_id: str) -> str:
    """Mint a short-lived internal app -> gateway service token."""
    from services.gateway_token_service import issue_gateway_token

    return issue_gateway_token(str(user_id))


async def _issue_gateway_token_checked(user_id: str) -> str:
    """Mint after the request has already passed external authentication."""
    return _issue_gateway_token(str(user_id))


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------
async def get_effective_mode(db: AsyncSession, user_id: Any) -> str:
    """Resolve the user's effective AI service mode.

    Explicit choice wins. If never chosen (NULL), a user who already has custom
    provider keys defaults to 'custom' (老用户保持不变); everyone else -> 'official'.
    """
    user = await _load_user(db, user_id)
    raw = getattr(user, "ai_service_mode", None) if user is not None else None
    if raw in VALID_MODES:
        return raw
    if await has_custom_config(db, user_id):
        return "custom"
    return "official"


async def set_mode(db: AsyncSession, user_id: Any, mode: str) -> str:
    """Persist the user's explicit AI service mode."""
    if mode not in VALID_MODES:
        raise ValueError(f"Invalid ai_service_mode: {mode!r}")
    user = await _load_user(db, user_id)
    if user is not None:
        user.ai_service_mode = mode
        await db.commit()
    return mode


async def issue_gateway_token(user_id: Any) -> tuple[str, int]:
    """Return (gateway_token, expires_in_seconds)."""
    ttl = settings.official_gateway_token_ttl_minutes
    token = await _issue_gateway_token_checked(str(user_id))
    return token, ttl * 60


def official_status_mock(user_id: Any) -> dict:
    """MOCK gateway status/limits — placeholders for the internal-test phase."""
    return {
        "service": "vonish-official-gateway",
        "status": "online",
        "daily_limit_tokens": 2_000_000,
        "daily_used_tokens": 0,
        "rate_limit_per_minute": 60,
        "daily_cost_limit_cents": 500,
        "daily_cost_used_cents": 0,
        "limits_mocked": True,
    }


async def fetch_official_status(user_id: Any) -> dict:
    """Real usage/limits from the gateway if reachable, else the mock.

    Proxies GET {official_gateway_base}/status with a freshly-minted per-user
    gateway token, so the settings page shows real numbers once the gateway is up.
    On any failure (gateway down/misconfigured) it degrades to official_status_mock.
    """
    base = settings.official_gateway_base.rstrip("/")
    token = await _issue_gateway_token_checked(str(user_id))
    try:
        async with httpx.AsyncClient(timeout=5.0, trust_env=False) as client:
            resp = await client.get(
                f"{base}/status", headers={"Authorization": f"Bearer {token}"}
            )
            if resp.status_code == 200:
                data = resp.json()
                data.setdefault("source", "gateway")
                return data
    except Exception:
        pass
    data = official_status_mock(user_id)
    data["source"] = "mock"
    return data


async def resolve_model_config(
    db: AsyncSession, user_id: Any, provider: str
) -> ResolvedApiConfig | None:
    """Mode-aware model-config resolver (drop-in for get_default_api_config).

    official -> gateway base + short-lived gateway token (never reads custom key).
    custom   -> the user's own provider config (unchanged).
    """
    mode = await get_effective_mode(db, user_id)
    if mode == "official":
        if not settings.official_gateway_enabled:
            return None
        return ResolvedApiConfig(
            provider=provider,
            name="official",
            api_base=settings.official_gateway_base,
            api_key=await _issue_gateway_token_checked(str(user_id)),
        )
    # custom: preserve legacy behavior exactly
    return await get_default_api_config(db, user_id, provider)
