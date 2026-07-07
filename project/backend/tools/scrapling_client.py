"""Scrapling-backed web fetch / extract client.

Thin async wrapper over the (vendored, trimmed) Scrapling library. Exposes a
layered fetch — HTTP impersonation (curl_cffi) -> JS render -> stealth/Cloudflare —
plus CSS/XPath extraction via Scrapling's ``Selector``. Used by the ``web_scrape``
tool and the in-app reader view.

Scrapling is imported lazily inside each call so the backend still boots when the
optional dependency is absent; in that case calls return ``success=False`` instead
of raising. Scrapling's browser/HTTP fetchers are synchronous, so blocking calls
run in a worker thread; the HTTP tier uses the native ``AsyncFetcher`` coroutine.
"""
from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable

from core.logging import get_logger

logger = get_logger(__name__)

_MAX_ERR = 500

# Tier labels returned in ``tier_used``
TIER_HTTP = "http"
TIER_RENDER = "render"
TIER_RENDER_BROWSER_RUNTIME = "render_browser_runtime"
TIER_STEALTH = "stealth"


def is_available() -> bool:
    """Return True iff the ``scrapling`` package can be imported."""
    try:
        import scrapling  # noqa: F401

        return True
    except Exception:  # pragma: no cover - optional dependency missing
        return False


def _err(msg: Any) -> str:
    return str(msg)[:_MAX_ERR]


def _html_of(resp: Any) -> str:
    """Best-effort extraction of the full HTML string from a Scrapling Response."""
    html = getattr(resp, "html_content", None)
    if not html:
        body = getattr(resp, "body", None)
        if isinstance(body, bytes):
            html = body.decode("utf-8", errors="replace")
        elif isinstance(body, str):
            html = body
    if not html:
        try:
            html = str(resp)
        except Exception:
            html = ""
    return html or ""


async def fetch_html(
    url: str,
    *,
    render: bool = False,
    stealth: bool = False,
    solve_cloudflare: bool = False,
    timeout: int = 45,
    browser_content_fetcher: Callable[[str], Awaitable[str]] | None = None,
) -> dict[str, Any]:
    """Fetch a page and return its HTML using the cheapest sufficient tier.

    Tier selection (in order):
      * ``stealth=True``  -> ``StealthyFetcher`` (Patchright stealth + optional
        Cloudflare Turnstile solve). Needs browsers provisioned (``scrapling install``).
      * ``render=True`` + ``browser_content_fetcher`` -> reuse VonishAgent's own
        browser runtime (no second Chromium); falls back to ``DynamicFetcher`` on failure.
      * ``render=True``   -> Scrapling ``DynamicFetcher`` (Playwright Chromium).
      * otherwise         -> ``AsyncFetcher`` HTTP tier (curl_cffi, no browser).

    Never raises — failures come back as ``{"success": False, "error": ...}``.
    """
    if not url or not isinstance(url, str):
        return {"success": False, "url": url, "error": "A non-empty 'url' is required."}

    try:
        from scrapling.fetchers import AsyncFetcher, DynamicFetcher, StealthyFetcher
    except Exception as exc:
        return {"success": False, "url": url, "error": _err(f"scrapling not installed: {exc}")}

    tier = TIER_HTTP
    try:
        # Tier: render via the existing browser runtime (reuse, no extra Chromium).
        if render and not stealth and browser_content_fetcher is not None:
            tier = TIER_RENDER_BROWSER_RUNTIME
            html = ""
            try:
                html = await browser_content_fetcher(url)
            except Exception as exc:
                logger.warning("browser_content_fetcher failed (%s); falling back to DynamicFetcher", exc)
                html = ""
            if html:
                return {
                    "success": True, "url": url, "final_url": url, "status": 200,
                    "html": html, "tier_used": tier,
                }
            tier = TIER_RENDER  # fall through to Scrapling's own browser

        # Resolve the Scrapling Response object per tier.
        if stealth:
            tier = TIER_STEALTH
            resp = await asyncio.to_thread(
                StealthyFetcher.fetch, url,
                solve_cloudflare=solve_cloudflare,
                network_idle=True,
            )
        elif render or tier == TIER_RENDER:
            tier = TIER_RENDER
            resp = await asyncio.to_thread(DynamicFetcher.fetch, url, network_idle=True)
        else:
            tier = TIER_HTTP
            resp = await AsyncFetcher.get(url, timeout=timeout)

        return {
            "success": True,
            "url": url,
            "final_url": str(getattr(resp, "url", url) or url),
            "status": getattr(resp, "status", None),
            "html": _html_of(resp),
            "tier_used": tier,
        }
    except Exception as exc:
        logger.warning("fetch_html(%s) tier=%s failed: %s", url, tier, exc)
        return {"success": False, "url": url, "tier_used": tier, "error": _err(exc)}


async def extract(
    url: str,
    selectors: dict[str, str],
    *,
    render: bool = False,
    stealth: bool = False,
    solve_cloudflare: bool = False,
    timeout: int = 45,
    browser_content_fetcher: Callable[[str], Awaitable[str]] | None = None,
) -> dict[str, Any]:
    """Fetch ``url`` then run each named CSS selector, returning matched text lists.

    ``selectors`` maps a result key to a CSS selector, e.g.
    ``{"price": ".price::text", "title": "h1::text", "links": "a::attr(href)"}``.
    """
    fetched = await fetch_html(
        url, render=render, stealth=stealth, solve_cloudflare=solve_cloudflare,
        timeout=timeout, browser_content_fetcher=browser_content_fetcher,
    )
    if not fetched.get("success"):
        return {
            "success": False, "url": url, "status": fetched.get("status"),
            "tier_used": fetched.get("tier_used"), "error": fetched.get("error"),
        }

    if not isinstance(selectors, dict) or not selectors:
        return {"success": False, "url": url, "error": "'selectors' must be a non-empty {name: css} map."}

    try:
        from scrapling.parser import Selector

        page = Selector(content=fetched["html"], url=fetched.get("final_url") or url)
        data: dict[str, list[str]] = {}
        for name, css in selectors.items():
            try:
                matched = page.css(css)
                data[str(name)] = [str(node) for node in matched]
            except Exception as exc:
                data[str(name)] = []
                logger.debug("selector %r (%r) failed: %s", name, css, exc)
        return {
            "success": True, "url": url, "status": fetched.get("status"),
            "tier_used": fetched.get("tier_used"), "data": data,
        }
    except Exception as exc:
        return {"success": False, "url": url, "tier_used": fetched.get("tier_used"), "error": _err(exc)}


async def scrape(
    url: str,
    *,
    mode: str = "raw",
    selectors: dict[str, str] | None = None,
    max_chars: int = 20000,
    render: bool = False,
    stealth: bool = False,
    solve_cloudflare: bool = False,
    timeout: int = 45,
    browser_content_fetcher: Callable[[str], Awaitable[str]] | None = None,
) -> dict[str, Any]:
    """High-level entry: ``mode='raw'`` returns cleaned full text; ``mode='extract'``
    delegates to :func:`extract`. (Reader-view formatting lives in ``web_reader``.)
    """
    if mode == "extract":
        return await extract(
            url, selectors or {}, render=render, stealth=stealth,
            solve_cloudflare=solve_cloudflare, timeout=timeout,
            browser_content_fetcher=browser_content_fetcher,
        )

    fetched = await fetch_html(
        url, render=render, stealth=stealth, solve_cloudflare=solve_cloudflare,
        timeout=timeout, browser_content_fetcher=browser_content_fetcher,
    )
    if not fetched.get("success"):
        return {
            "success": False, "url": url, "mode": "raw", "status": fetched.get("status"),
            "tier_used": fetched.get("tier_used"), "error": fetched.get("error"),
        }
    try:
        from scrapling.parser import Selector

        page = Selector(content=fetched["html"], url=fetched.get("final_url") or url)
        text = page.get_all_text() or ""
    except Exception as exc:
        return {"success": False, "url": url, "mode": "raw", "tier_used": fetched.get("tier_used"), "error": _err(exc)}

    text = " ".join(str(text).split())
    truncated = len(text) > max_chars
    return {
        "success": True,
        "url": url,
        "mode": "raw",
        "status": fetched.get("status"),
        "tier_used": fetched.get("tier_used"),
        "content": text[:max_chars],
        "truncated": truncated,
    }


async def scrape_escalating(
    url: str,
    *,
    mode: str = "raw",
    selectors: dict[str, str] | None = None,
    max_chars: int = 20000,
    browser_content_fetcher: Callable[[str], Awaitable[str]] | None = None,
    timeout: int = 45,
    solve_cloudflare: bool = False,
    min_chars: int = 100,
    allow_stealth: bool = True,
) -> dict[str, Any]:
    """Fetch with a LAYERED fallback: HTTP -> render -> stealth.

    Escalate to the next tier when a tier hard-FAILS (HTTP 0 / weird transport error /
    exception) OR when it "succeeds" but returns suspiciously little content (爬空 —
    the empty-scrape case). Returns the first USABLE result, annotated with an
    ``escalation`` trace + ``escalated`` flag; if no tier is usable, returns the best
    attempt (a partial success over a hard-fail) so the caller still gets an error + trace.

    - The render tier reuses ``browser_content_fetcher`` (VonishAgent's own browser
      runtime — Beijing over WG on the cloud) when provided, so it needs no second
      local Chromium.
    - The stealth tier needs local Patchright browsers; where absent it simply fails
      and the loop moves on (so on a browser-less host only HTTP/render contribute).
    """
    tiers: list[tuple[str, dict[str, Any]]] = [
        ("http", {"render": False, "stealth": False}),
        ("render", {"render": True, "stealth": False}),
    ]
    if allow_stealth:
        tiers.append(("stealth", {"render": False, "stealth": True, "solve_cloudflare": solve_cloudflare}))

    attempts: list[dict[str, Any]] = []
    best: dict[str, Any] | None = None
    for name, opts in tiers:
        try:
            res = await scrape(
                url,
                mode=mode,
                selectors=selectors,
                max_chars=max_chars,
                timeout=timeout,
                browser_content_fetcher=browser_content_fetcher,
                **opts,
            )
        except Exception as exc:  # scrape is defensive, but never let escalation itself throw
            res = {"success": False, "url": url, "mode": mode, "tier_used": name, "error": _err(exc)}

        content = res.get("content") if mode == "raw" else ""
        clen = len((content or "").strip())
        # 'usable' = a real success; for raw, also require non-trivial content to catch 爬空.
        usable = bool(res.get("success")) and (mode != "raw" or clen >= min_chars)
        attempts.append({
            "tier": res.get("tier_used", name),
            "success": bool(res.get("success")),
            "chars": clen,
            "error": (res.get("error") or None) if not res.get("success") else None,
        })
        if usable:
            res["escalation"] = attempts
            res["escalated"] = len(attempts) > 1
            return res
        # remember the least-bad attempt: a short-but-successful beats a hard failure.
        if best is None or (res.get("success") and not best.get("success")):
            best = res

    best = best or {"success": False, "url": url, "mode": mode, "error": "all fetch tiers failed"}
    best["escalation"] = attempts
    best["escalated"] = True
    best.setdefault("success", False)
    best.setdefault(
        "guidance",
        "All fetch tiers (HTTP/render/stealth) failed or returned no usable content — "
        "switch source rather than retrying the same URL.",
    )
    return best
