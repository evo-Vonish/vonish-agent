"""Vonish AI Gateway configuration.

Reads everything from the environment so the real provider keys live ONLY here,
never in the client or in the agent process that runs user code.
"""

from __future__ import annotations

import os


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


class Config:
    # --- auth (shared HS256 secret with the VonishAgent app: app SECRET_KEY) ---
    jwt_secret: str = _env("VONISH_GATEWAY_JWT_SECRET", "dev-secret-key-change-in-production")
    jwt_alg: str = _env("VONISH_GATEWAY_JWT_ALG", "HS256")
    expected_aud: str = _env("VONISH_GATEWAY_AUD", "vonish-gateway")
    require_aud: bool = _env("VONISH_GATEWAY_REQUIRE_AUD", "true").lower() == "true"

    # --- serving ---
    host: str = _env("VONISH_GATEWAY_HOST", "127.0.0.1")
    port: int = int(_env("VONISH_GATEWAY_PORT", "8080"))
    request_timeout: float = float(_env("VONISH_GATEWAY_TIMEOUT", "300"))

    # --- upstream providers (the ONLY place real keys exist) ---
    providers: dict[str, dict[str, str]] = {
        "deepseek": {
            "base": _env("DEEPSEEK_API_BASE", "https://api.deepseek.com").rstrip("/"),
            "key": _env("DEEPSEEK_API_KEY", ""),
        },
        "kimi": {
            "base": _env("KIMI_API_BASE", "https://api.moonshot.cn/v1").rstrip("/"),
            "key": _env("KIMI_API_KEY", ""),
        },
        "glm": {
            "base": _env("GLM_API_BASE", "https://open.bigmodel.cn/api/paas/v4").rstrip("/"),
            "key": _env("GLM_API_KEY", ""),
        },
    }

    # Logical models the gateway serves. The client sends provider-mapped names
    # (e.g. deepseek-v4-pro, kimi-k2.7-code, glm-5.2); routing is by name prefix below.
    models: list[str] = [
        m.strip()
        for m in _env(
            "VONISH_GATEWAY_MODELS",
            "deepseek-v4-pro,kimi-k2.7-code,glm-5.2",
        ).split(",")
        if m.strip()
    ]

    # --- metering / limits (real, Redis-backed; falls back to in-memory) ---
    redis_url: str = _env("VONISH_GATEWAY_REDIS_URL", "redis://127.0.0.1:6379/1")
    daily_limit_tokens: int = int(_env("VONISH_GATEWAY_DAILY_LIMIT_TOKENS", "2000000"))
    rate_limit_per_minute: int = int(_env("VONISH_GATEWAY_RATE_PER_MIN", "60"))
    daily_cost_limit_cents: float = float(_env("VONISH_GATEWAY_DAILY_COST_CENTS", "500"))
    inject_stream_usage: bool = _env("VONISH_GATEWAY_INJECT_STREAM_USAGE", "true").lower() == "true"

    # --- streaming auto-reconnect knobs (bounded; only before first byte forwarded) ---
    stream_max_retries: int = int(_env("VONISH_GATEWAY_STREAM_MAX_RETRIES", "2"))
    stream_retry_backoff: float = float(_env("VONISH_GATEWAY_STREAM_RETRY_BACKOFF", "1.0"))

    # --- account-service kill switch (admin console toggles api_service_enabled;
    #     the gateway polls /service-status, caches briefly, and FAILS OPEN so an
    #     account-service outage never takes LLM traffic down with it) ---
    account_base: str = _env("VONISH_GATEWAY_ACCOUNT_BASE", "http://127.0.0.1:8070").rstrip("/")
    account_status_check: bool = _env("VONISH_GATEWAY_ACCOUNT_STATUS_CHECK", "true").lower() == "true"
    account_status_cache_seconds: float = float(_env("VONISH_GATEWAY_ACCOUNT_STATUS_CACHE", "15"))


CONFIG = Config()


# Per-provider balance endpoints. GLM has no documented simple balance API, so it is
# intentionally omitted. Kimi's URL is derived from its configured provider base.
BALANCE_PATHS: dict[str, str] = {
    "deepseek": "https://api.deepseek.com/user/balance",
    "kimi": f"{CONFIG.providers['kimi']['base']}/users/me/balance",
}


# Price table — cents per 1,000,000 tokens: (uncached_input, cached_input, output).
#   ⚠️  PLACEHOLDER RATES — replace with your real contracted provider pricing.
#   Output is usually the most expensive; cached input is cheapest.
PRICES: dict[str, tuple[float, float, float]] = {
    "deepseek": (28.0, 3.0, 42.0),
    "kimi": (120.0, 15.0, 120.0),
    "glm": (50.0, 10.0, 50.0),
}
DEFAULT_PRICE: tuple[float, float, float] = (50.0, 5.0, 150.0)


def price_for(model: str) -> tuple[float, float, float]:
    return PRICES.get(provider_for_model(model) or "", DEFAULT_PRICE)


def compute_cost_cents(model: str, uncached_in: int, cached_in: int, out: int) -> float:
    """Cost in cents from token counts (provider `usage` is the authoritative source)."""
    pin, pcached, pout = price_for(model)
    return (uncached_in * pin + cached_in * pcached + out * pout) / 1_000_000.0


def provider_for_model(model: str) -> str | None:
    """Route a model name to a provider by prefix."""
    m = (model or "").lower()
    if m.startswith("deepseek"):
        return "deepseek"
    if m.startswith("kimi") or m.startswith("moonshot"):
        return "kimi"
    if m.startswith("glm") or m.startswith("zhipu") or m.startswith("chatglm"):
        return "glm"
    return None
