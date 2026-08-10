"""Usage metering + limits for the gateway.

Authoritative token counts come from the provider `usage` block (never guessed
here). Counters live in Redis (atomic, cross-process, auto-expiring) so the whole
fleet shares one view; if Redis is unavailable the gateway degrades to an
in-memory backend so it still serves.

Keys (Redis DB from config):
  vonish:meter:{user}:{YYYY-MM}      hash {tokens, cost_cents, requests}  TTL 45d
  vonish:rate:{user}:{YYYY-MM-DDTHH:MM}  int request counter              TTL 120s
  vonish:concurrent:{user}           int in-flight requests               TTL 10m
"""

from __future__ import annotations

import time

from config import CONFIG, compute_cost_cents

try:  # optional dependency — degrade gracefully if missing
    import redis.asyncio as aioredis
except Exception:  # pragma: no cover
    aioredis = None


def _month() -> str:
    return time.strftime("%Y-%m", time.gmtime())


def _minute() -> str:
    return time.strftime("%Y-%m-%dT%H:%M", time.gmtime())


def _zero() -> dict:
    return {"tokens": 0, "cost_cents": 0.0, "requests": 0}


# ---------------------------------------------------------------------------
# backends
# ---------------------------------------------------------------------------
class _MemoryBackend:
    def __init__(self) -> None:
        self._d: dict[str, dict] = {}

    async def incr_monthly(self, user: str, tokens: int, cost_cents: float) -> None:
        b = self._d.setdefault(f"month:{user}:{_month()}", _zero())
        b["tokens"] += int(tokens)
        b["cost_cents"] += float(cost_cents)
        b["requests"] += 1

    async def incr_rate(self, user: str) -> int:
        k = f"rate:{user}:{_minute()}"
        self._d[k] = int(self._d.get(k, 0)) + 1
        return self._d[k]

    async def snapshot(self, user: str) -> dict:
        return dict(self._d.get(f"month:{user}:{_month()}", _zero()))

    async def acquire_concurrency(self, user: str, limit: int) -> bool:
        key = f"concurrent:{user}"
        current = int(self._d.get(key, 0))
        if current >= limit:
            return False
        self._d[key] = current + 1
        return True

    async def release_concurrency(self, user: str) -> None:
        key = f"concurrent:{user}"
        current = max(0, int(self._d.get(key, 0)) - 1)
        if current:
            self._d[key] = current
        else:
            self._d.pop(key, None)


class _RedisBackend:
    def __init__(self, url: str) -> None:
        self._r = aioredis.from_url(url, decode_responses=True)

    async def ping(self) -> None:
        await self._r.ping()

    async def incr_monthly(self, user: str, tokens: int, cost_cents: float) -> None:
        key = f"vonish:meter:{user}:{_month()}"
        pipe = self._r.pipeline(transaction=False)
        pipe.hincrby(key, "tokens", int(tokens))
        pipe.hincrbyfloat(key, "cost_cents", float(cost_cents))
        pipe.hincrby(key, "requests", 1)
        pipe.expire(key, CONFIG.meter_ttl_seconds)
        await pipe.execute()

    async def incr_rate(self, user: str) -> int:
        key = f"vonish:rate:{user}:{_minute()}"
        pipe = self._r.pipeline(transaction=False)
        pipe.incr(key)
        pipe.expire(key, 120)
        res = await pipe.execute()
        return int(res[0])

    async def snapshot(self, user: str) -> dict:
        h = await self._r.hgetall(f"vonish:meter:{user}:{_month()}")
        return {
            "tokens": int(h.get("tokens", 0) or 0),
            "cost_cents": float(h.get("cost_cents", 0) or 0),
            "requests": int(h.get("requests", 0) or 0),
        }

    async def acquire_concurrency(self, user: str, limit: int) -> bool:
        key = f"vonish:concurrent:{user}"
        current = int(await self._r.incr(key))
        await self._r.expire(key, CONFIG.concurrency_ttl_seconds)
        if current <= limit:
            return True
        await self._r.decr(key)
        return False

    async def release_concurrency(self, user: str) -> None:
        key = f"vonish:concurrent:{user}"
        current = int(await self._r.decr(key))
        if current <= 0:
            await self._r.delete(key)


# ---------------------------------------------------------------------------
# meter
# ---------------------------------------------------------------------------
class Meter:
    def __init__(self) -> None:
        self._backend = _MemoryBackend()
        self._mode = "memory"

    @property
    def mode(self) -> str:
        return self._mode

    async def init(self) -> str:
        if aioredis is not None and CONFIG.redis_url:
            try:
                backend = _RedisBackend(CONFIG.redis_url)
                await backend.ping()
                self._backend = backend
                self._mode = "redis"
            except Exception:
                self._mode = "memory (redis unavailable)"
        else:
            self._mode = "memory (redis client not installed)" if aioredis is None else "memory"
        return self._mode

    async def check_limits(
        self, user: str, *, rate_limit_per_minute: int, monthly_limit_tokens: int
    ) -> tuple[bool, str | None]:
        """Pre-flight gate using limits from the verified service token."""
        rate = await self._backend.incr_rate(user)
        if rate > rate_limit_per_minute:
            return False, f"rate limit exceeded ({rate_limit_per_minute}/min)"
        snap = await self._backend.snapshot(user)
        if snap["tokens"] >= monthly_limit_tokens:
            return False, "monthly token limit reached"
        return True, None

    async def acquire_concurrency(self, user: str, limit: int) -> bool:
        return await self._backend.acquire_concurrency(user, limit)

    async def release_concurrency(self, user: str) -> None:
        await self._backend.release_concurrency(user)

    async def record(self, user: str, usage: dict | None, model: str) -> None:
        """Post-hoc billing from the provider's authoritative `usage` block."""
        if not usage:
            await self._backend.incr_monthly(user, 0, 0.0)
            return
        prompt = int(usage.get("prompt_tokens", 0) or 0)
        # Cached-input tokens: providers report this in different places.
        #   1. prompt_cache_hit_tokens  (DeepSeek)
        #   2. prompt_tokens_details.cached_tokens  (GLM / Kimi nest it here)
        #   3. top-level cached_tokens
        #   else 0
        details = usage.get("prompt_tokens_details")
        nested_cached = details.get("cached_tokens") if isinstance(details, dict) else None
        cached = int(
            usage.get(
                "prompt_cache_hit_tokens",
                nested_cached if nested_cached is not None else usage.get("cached_tokens", 0),
            )
            or 0
        )
        out = int(usage.get("completion_tokens", 0) or 0)
        total = int(usage.get("total_tokens", prompt + out) or (prompt + out))
        uncached = max(prompt - cached, 0)
        cost = compute_cost_cents(model, uncached, cached, out)
        await self._backend.incr_monthly(user, total, cost)

    async def snapshot(self, user: str) -> dict:
        return await self._backend.snapshot(user)


METER = Meter()
