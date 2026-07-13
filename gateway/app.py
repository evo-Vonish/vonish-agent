"""Vonish AI Gateway — OpenAI-compatible key-broker proxy.

Clients (the local desktop app and the cloud app) authenticate with a short-lived
Vonish *gateway token* (JWT, aud=vonish-gateway) and never hold provider keys. The
gateway validates the token, routes the request to the right upstream provider with
the REAL key (held only here), streams the OpenAI-compatible SSE straight back, and
meters usage (Redis-backed) against per-user rate / daily-token / daily-cost limits.

It runs NO user code, so even if the agent backend is compromised via IPython/shell,
the paid provider keys are not in that process — they live only in this service.

Endpoints:
  GET  /health                 - liveness + configured providers + meter backend
  GET  /v1/models              - models this gateway serves (auth required)
  GET  /v1/status              - real per-user usage vs limits (auth required)
  GET  /v1/balance             - per-provider account balance (auth required)
  POST /v1/chat/completions    - OpenAI-compatible chat, streaming passthrough + metering
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from jose import JWTError, jwt

from config import BALANCE_PATHS, CONFIG, provider_for_model
from meter import METER

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("vonish-gateway")


@asynccontextmanager
async def lifespan(app: FastAPI):
    mode = await METER.init()
    logger.info("vonish-gateway metering backend: %s", mode)
    yield


app = FastAPI(title="Vonish AI Gateway", version="0.2.0", lifespan=lifespan)


# ---------------------------------------------------------------------------
# auth
# ---------------------------------------------------------------------------
def verify_token(request: Request) -> dict:
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="missing bearer token")
    token = auth.split(" ", 1)[1].strip()
    try:
        claims = jwt.decode(
            token,
            CONFIG.jwt_secret,
            algorithms=[CONFIG.jwt_alg],
            options={"verify_aud": False},
        )
    except JWTError:
        raise HTTPException(status_code=401, detail="invalid or expired token")
    if CONFIG.require_aud and claims.get("aud") != CONFIG.expected_aud:
        raise HTTPException(status_code=403, detail="token not scoped for the gateway")
    return claims


# ---------------------------------------------------------------------------
# account-service kill switch (admin console): poll /service-status, cache the
# answer briefly, FAIL OPEN on any error so an account-service outage never
# takes LLM traffic down with it.
# ---------------------------------------------------------------------------
_svc_cache = {"checked_at": 0.0, "enabled": True}


async def _api_service_enabled() -> bool:
    if not CONFIG.account_status_check:
        return True
    now = time.monotonic()
    if now - _svc_cache["checked_at"] < CONFIG.account_status_cache_seconds:
        return _svc_cache["enabled"]
    enabled = True  # fail-open default
    try:
        async with httpx.AsyncClient(timeout=3.0, trust_env=False) as client:
            resp = await client.get(f"{CONFIG.account_base}/service-status")
            data = resp.json()
            if isinstance(data, dict):
                enabled = bool(data.get("api_service_enabled", True))
    except Exception:
        enabled = True
    _svc_cache["checked_at"] = now
    _svc_cache["enabled"] = enabled
    return enabled


def _extract_usage(buf: bytes) -> dict | None:
    """Pull the last `usage` block out of a tail of the SSE stream."""
    usage = None
    for line in buf.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if not data or data == "[DONE]":
            continue
        try:
            obj = json.loads(data)
        except Exception:
            continue
        if isinstance(obj, dict) and obj.get("usage"):
            usage = obj["usage"]
    return usage


# ---------------------------------------------------------------------------
# routes
# ---------------------------------------------------------------------------
@app.get("/health")
async def health():
    return {
        "status": "ok",
        "service": "vonish-gateway",
        "providers": {name: bool(p["key"]) for name, p in CONFIG.providers.items()},
        "models": CONFIG.models,
        "meter_backend": METER.mode,
    }


@app.get("/v1/models")
async def list_models(request: Request):
    verify_token(request)
    return {
        "object": "list",
        "data": [{"id": m, "object": "model", "owned_by": "vonish"} for m in CONFIG.models],
    }


@app.get("/v1/status")
async def status(request: Request):
    claims = verify_token(request)
    snap = await METER.snapshot(str(claims.get("sub", "anon")))
    return {
        "service": "vonish-official-gateway",
        "status": "online",
        "daily_limit_tokens": CONFIG.daily_limit_tokens,
        "daily_used_tokens": snap["tokens"],
        "rate_limit_per_minute": CONFIG.rate_limit_per_minute,
        "daily_cost_limit_cents": CONFIG.daily_cost_limit_cents,
        "daily_cost_used_cents": round(snap["cost_cents"], 4),
        "limits_mocked": False,
        "meter_backend": METER.mode,
    }


@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    claims = verify_token(request)
    user = str(claims.get("sub", "anon"))

    if not await _api_service_enabled():
        raise HTTPException(status_code=503, detail="the API service is temporarily disabled by the administrator")

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="invalid JSON body")

    model = str(body.get("model", ""))
    # Allowlist gate: only models this gateway is configured to serve are accepted.
    if model not in CONFIG.models:
        raise HTTPException(status_code=400, detail=f"model not allowed: {model!r}")
    provider = provider_for_model(model)
    if provider is None:
        raise HTTPException(status_code=400, detail=f"unknown model: {model!r}")
    upstream = CONFIG.providers[provider]
    if not upstream["key"]:
        raise HTTPException(status_code=503, detail=f"provider '{provider}' is not configured on the gateway")

    # Pre-flight limit gate (rate / daily tokens / daily cost).
    allowed, reason = await METER.check_limits(user)
    if not allowed:
        raise HTTPException(status_code=429, detail=reason)

    streaming = bool(body.get("stream"))
    # Ask the provider to emit a usage block in streaming mode so we can meter it.
    if streaming and CONFIG.inject_stream_usage:
        so = body.get("stream_options")
        body["stream_options"] = {**(so if isinstance(so, dict) else {}), "include_usage": True}

    url = f"{upstream['base']}/chat/completions"
    headers = {
        "Authorization": f"Bearer {upstream['key']}",  # real key swapped in HERE only
        "Content-Type": "application/json",
    }
    logger.info("proxy chat: user=%s provider=%s model=%s stream=%s", user, provider, model, streaming)

    # Non-streaming: forward, meter from the usage block. Since no bytes have been
    # sent to the client yet, a pre-response retry on transient upstream trouble is safe.
    if not streaming:
        async with httpx.AsyncClient(timeout=CONFIG.request_timeout, trust_env=False) as client:
            resp = None
            last_exc: Exception | None = None
            for attempt in range(CONFIG.stream_max_retries + 1):
                try:
                    resp = await client.post(url, headers=headers, json=body)
                except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout) as exc:
                    last_exc = exc
                    resp = None
                else:
                    # Retry only transient upstream statuses (429 / 5xx).
                    if resp.status_code != 429 and resp.status_code < 500:
                        break
                    last_exc = None
                if attempt < CONFIG.stream_max_retries:
                    await asyncio.sleep(CONFIG.stream_retry_backoff * (attempt + 1))
            if resp is None:
                await METER.record(user, None, model)
                raise HTTPException(status_code=502, detail=f"upstream unreachable: {last_exc!s}")
            try:
                data = resp.json()
            except Exception:
                data = {"error": {"message": f"upstream {resp.status_code}"}}
            try:
                await METER.record(user, data.get("usage") if isinstance(data, dict) else None, model)
            except Exception:
                logger.warning("meter record failed", exc_info=False)
            return JSONResponse(status_code=resp.status_code, content=data)

    # Streaming: transparent SSE passthrough + sniff the trailing usage block.
    #
    # Bounded auto-reconnect: we may re-request ONLY while no bytes have reached the
    # client (forwarded_any is False). Once a single byte is forwarded, re-requesting
    # would duplicate the response (no resume token exists), so we never retry then.
    async def event_stream():
        client = httpx.AsyncClient(timeout=httpx.Timeout(CONFIG.request_timeout, connect=10.0), trust_env=False)
        recent = bytearray()
        usage: dict | None = None
        forwarded_any = False
        try:
            for attempt in range(CONFIG.stream_max_retries + 1):
                retryable = False
                try:
                    async with client.stream("POST", url, headers=headers, json=body) as resp:
                        if resp.status_code >= 400:
                            # 429 / 5xx are transient — retry if we haven't forwarded anything yet.
                            if (resp.status_code == 429 or resp.status_code >= 500) and not forwarded_any and attempt < CONFIG.stream_max_retries:
                                retryable = True
                            else:
                                detail = (await resp.aread()).decode("utf-8", "replace")
                                payload = {"error": {"message": f"upstream {resp.status_code}", "detail": detail[:1000]}}
                                yield f"data: {json.dumps(payload)}\n\n".encode("utf-8")
                                yield b"data: [DONE]\n\n"
                                return
                        else:
                            async for chunk in resp.aiter_bytes():
                                forwarded_any = True
                                yield chunk
                                recent += chunk  # keep a bounded tail for usage detection
                                if len(recent) > 16384:
                                    del recent[:-16384]
                            usage = _extract_usage(bytes(recent))
                            return
                except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout) as exc:
                    # Connect/timeout error: retry only if nothing has been forwarded yet.
                    if not forwarded_any and attempt < CONFIG.stream_max_retries:
                        retryable = True
                    else:
                        raise
                if retryable:
                    await asyncio.sleep(CONFIG.stream_retry_backoff * (attempt + 1))
                    continue
        except Exception as exc:  # never leak the key in errors
            yield f"data: {json.dumps({'error': {'message': str(exc)}})}\n\n".encode("utf-8")
        finally:
            await client.aclose()
            try:
                await METER.record(user, usage, model)
            except Exception:
                logger.warning("meter record failed", exc_info=False)

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@app.get("/v1/balance")
async def balance(request: Request):
    verify_token(request)
    balances: dict[str, dict] = {}
    async with httpx.AsyncClient(timeout=10.0, trust_env=False) as client:
        for provider, path in BALANCE_PATHS.items():
            upstream = CONFIG.providers.get(provider)
            key = upstream["key"] if upstream else ""
            if not key:
                balances[provider] = {"error": "provider not configured"}
                continue
            try:
                resp = await client.get(path, headers={"Authorization": f"Bearer {key}"})
                try:
                    balances[provider] = resp.json()
                except Exception:
                    balances[provider] = {"error": f"upstream {resp.status_code}: non-JSON body"}
            except Exception as exc:  # per-provider isolation; never leak the key
                balances[provider] = {"error": str(exc)}
    return {"balances": balances}


def main() -> None:
    import uvicorn

    uvicorn.run(app, host=CONFIG.host, port=CONFIG.port)


if __name__ == "__main__":
    main()
