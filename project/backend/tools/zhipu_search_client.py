"""Zhipu (BigModel) Web Search — a temporary fallback backend for the search tools.

Until the self-built search engine ships, the agent's search tools (web_search /
research_search, and the search leg of deep_research) fall back to Zhipu's Web Search
API when hollow-search-core is unavailable — notably on the cloud server, where the
Node runtime is disabled. This keeps search working everywhere with zero extra infra
(reuses the GLM API key).

API (docs.bigmodel.cn):
    POST {GLM_API_BASE}/web_search
      search_query    <= 70 chars (required)
      search_engine   search_std | search_pro | search_pro_sogou | search_pro_quark
      search_intent   bool
      count           1..50 (default 10)
      search_recency_filter  oneDay|oneWeek|oneMonth|oneYear|noLimit
      content_size    medium | high
    -> { search_result: [ {title, content, link, media, icon, refer, publish_date} ], ... }

Results are mapped to the SAME shape hollow-search-core's .search() returns, so callers
(agent/tool_executor) need no branching beyond "on hollow failure, try this".
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

from core.config import settings
from core.logging import get_logger

logger = get_logger(__name__)

_ALLOWED_ENGINES = ("search_std", "search_pro", "search_pro_sogou", "search_pro_quark")
_ALLOWED_RECENCY = ("oneDay", "oneWeek", "oneMonth", "oneYear", "noLimit")
# Zhipu caps the query at 70 chars.
_MAX_QUERY_CHARS = 70
_SEARCH_PATH = "/web_search"


def is_configured() -> bool:
    return bool((settings.glm_api_key or "").strip()) and bool(getattr(settings, "zhipu_search_enabled", True))


def _domain(url: str) -> str:
    try:
        return urlparse(url).netloc
    except Exception:
        return ""


async def search(
    query: str,
    *,
    max_results: int = 10,
    engine: str | None = None,
    recency: str = "noLimit",
    content_size: str | None = None,
    mode: str = "overview",
    timeout_ms: int | None = None,
) -> dict[str, Any]:
    """Run a Zhipu web search and return a hollow-search-core-compatible result dict.

    Raises ZhipuSearchError on a hard failure (no key / HTTP / bad body) so the caller can
    decide whether to surface the original hollow error instead.
    """
    import httpx

    q = (query or "").strip()
    if not q:
        raise ZhipuSearchError("query is required")
    if len(q) > _MAX_QUERY_CHARS:
        q = q[:_MAX_QUERY_CHARS]  # Zhipu hard-caps at 70; truncate rather than 400

    api_key = (settings.glm_api_key or "").strip()
    if not api_key:
        raise ZhipuSearchError("GLM_API_KEY is not configured")
    base = (settings.glm_api_base or "https://open.bigmodel.cn/api/paas/v4").rstrip("/")

    engine = (engine or getattr(settings, "zhipu_search_engine", "search_pro") or "search_pro").strip()
    if engine not in _ALLOWED_ENGINES:
        engine = "search_pro"
    recency = recency if recency in _ALLOWED_RECENCY else "noLimit"
    content_size = (content_size or getattr(settings, "zhipu_search_content_size", "medium") or "medium")

    payload: dict[str, Any] = {
        "search_query": q,
        "search_engine": engine,
        "search_intent": False,
        "count": max(1, min(int(max_results or 10), 50)),
        "search_recency_filter": recency,
        "content_size": content_size,
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "User-Agent": "VonishAgent/1.0 (+search fallback)",
    }

    try:
        request_timeout = max(3.0, min(float(timeout_ms or 30_000) / 1000.0, 120.0))
        async with httpx.AsyncClient(timeout=httpx.Timeout(request_timeout, connect=min(8.0, request_timeout)), trust_env=False) as client:
            resp = await client.post(f"{base}{_SEARCH_PATH}", json=payload, headers=headers)
            try:
                body = resp.json()
            except Exception:
                body = {}
            if resp.status_code != 200:
                detail = _error_detail(body) or f"HTTP {resp.status_code}"
                raise ZhipuSearchError(f"zhipu web_search failed: {detail}")
    except httpx.HTTPError as exc:
        raise ZhipuSearchError(f"zhipu web_search request failed: {exc}") from exc

    rows = body.get("search_result") if isinstance(body, dict) else None
    if not isinstance(rows, list):
        rows = []

    results: list[dict[str, Any]] = []
    for i, row in enumerate(rows[: payload["count"]]):
        if not isinstance(row, dict):
            continue
        link = str(row.get("link") or "").strip()
        snippet = str(row.get("content") or "").strip()
        publish_date = str(row.get("publish_date") or "").strip()
        if publish_date:
            snippet = f"[{publish_date}] {snippet}" if snippet else f"[{publish_date}]"
        results.append({
            "title": str(row.get("title") or "").strip(),
            "url": link,
            "snippet": snippet[:600],
            "engine": f"zhipu:{engine}",
            # Zhipu doesn't score; preserve rank as a descending pseudo-score for callers
            # that sort by it, so earlier (more relevant) results stay first.
            "score": max(0, len(rows) - i),
            "domain": _domain(link),
            "media": str(row.get("media") or "").strip(),
            "publish_date": publish_date,
        })

    return {
        "success": True,
        "query": q,
        "mode": mode,
        "results": results,
        "dedupe_dropped": 0,
        "engines": [f"zhipu:{engine}"],
        "timing_ms": 0,
        "stats": {"provider": "zhipu", "engine": engine, "returned": len(results)},
        "provider": "zhipu_web_search",
    }


class ZhipuSearchError(RuntimeError):
    """A Zhipu web-search call failed (no key / HTTP error / bad response)."""


def _error_detail(payload: Any) -> str:
    if isinstance(payload, dict):
        err = payload.get("error")
        if isinstance(err, dict):
            code = str(err.get("code") or "").strip()
            msg = str(err.get("message") or "").strip()
            return f"[{code}] {msg}" if code else msg
        if payload.get("message"):
            return str(payload["message"])
    return ""


async def search_fallback(
    query: str, mode: str = "overview", max_results: int = 10, language: str | None = None,
    engine: str | None = None, timeout_ms: int | None = None,
) -> dict[str, Any] | None:
    """Best-effort fallback used by the tool handlers when hollow-search-core is down.

    Returns a hollow-compatible search dict, or None when Zhipu is not configured /
    fails — in which case the caller should surface the original hollow error.
    (language is accepted for signature parity with the hollow client; Zhipu picks the
    language from the query itself.)

    `engine` selects the tier: pass settings.zhipu_search_engine_std ('search_std', cheap)
    for light lookups or ...engine_pro ('search_pro', multi-engine) for deep research;
    None falls back to the default zhipu_search_engine.
    """
    if not is_configured():
        return None
    try:
        result = await search(query, max_results=max_results, mode=mode, engine=engine, timeout_ms=timeout_ms)
        result["fallback"] = True
        result["fallback_reason"] = "hollow-search-core unavailable; used Zhipu web search"
        return result
    except ZhipuSearchError as exc:
        logger.warning(f"zhipu search fallback failed: {exc}")
        return None
