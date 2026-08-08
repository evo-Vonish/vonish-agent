"""In-app reader endpoint — scrape a URL and return a clean reader view.

Powers the "click a link, read it in-app instead of navigating away" feature:
the frontend intercepts a link click and POSTs the URL here; we fetch + purify
via Scrapling (HTTP -> render -> stealth) and return structured reading content
(title, text, images, external links) plus ready-to-render markdown. This is a
DIRECT user action — it does NOT go through the agent / LLM loop, so it stays fast.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from core.auth import User, get_current_user
from core.config import settings

router = APIRouter(prefix="/api/reader")


class ReaderRequest(BaseModel):
    """Reader-view request body."""

    url: str
    render: bool = False          # render JS (SPA / dynamic pages)
    stealth: bool = False         # anti-bot / Cloudflare escalation
    max_chars: int = 20000


async def _reused_browser_fetcher(target_url: str) -> str:
    """Fetch fully-rendered HTML by reusing VonishAgent's own browser runtime.

    Avoids launching a second Chromium just for the reader. Opens a throwaway
    session, reads page.content(), and always closes it. Returns "" on any issue
    so the caller can fall back to Scrapling's DynamicFetcher.
    """
    from tools.browser_runtime_client import BrowserRuntimeClient

    client = BrowserRuntimeClient()
    opened = await client.open(url=target_url)
    sid = opened.get("session_id") if isinstance(opened, dict) else None
    if not sid:
        return ""
    try:
        res = await client.content(sid)
        return res.get("html", "") if isinstance(res, dict) and res.get("success") else ""
    finally:
        try:
            await client.close(sid)
        except Exception:
            pass


@router.post("")
async def read_url(req: ReaderRequest, _: User = Depends(get_current_user)) -> dict[str, Any]:
    """Fetch a URL and return a clean, ad-stripped reader view for in-app reading."""
    if not getattr(settings, "scrapling_enabled", True):
        return {"success": False, "url": req.url, "error": "Reader is disabled (SCRAPLING_ENABLED=false)."}

    url = (req.url or "").strip()
    if not url:
        return {"success": False, "error": "A non-empty 'url' is required."}
    if not (url.startswith("http://") or url.startswith("https://")):
        url = "https://" + url

    from core.url_safety import UnsafeUrlError, assert_safe_public_http_url

    try:
        url = assert_safe_public_http_url(url)
    except UnsafeUrlError as exc:
        return {"success": False, "url": url, "error": str(exc)}

    from tools import scrapling_client, web_reader

    if not scrapling_client.is_available():
        return {"success": False, "url": url, "error": "scrapling is not installed on the server."}

    solve_cf = bool(getattr(settings, "scrapling_solve_cloudflare", False))
    timeout = int(getattr(settings, "scrapling_timeout", 45))
    render_backend = getattr(settings, "scrapling_render_backend", "browser_runtime")

    # Reuse VonishAgent's browser runtime for JS rendering when configured + available.
    browser_content_fetcher = None
    if req.render and not req.stealth and render_backend == "browser_runtime" and settings.browser_runtime_enabled:
        browser_content_fetcher = _reused_browser_fetcher

    fetched = await scrapling_client.fetch_html(
        url,
        render=req.render,
        stealth=req.stealth,
        solve_cloudflare=solve_cf,
        timeout=timeout,
        browser_content_fetcher=browser_content_fetcher,
    )
    if not fetched.get("success"):
        return {
            "success": False,
            "url": url,
            "status": fetched.get("status"),
            "tier_used": fetched.get("tier_used"),
            "error": fetched.get("error") or "Failed to fetch page.",
        }

    final_url = fetched.get("final_url") or url
    view = web_reader.build_reader_view(fetched["html"], final_url, max_chars=req.max_chars)
    markdown = web_reader.reader_to_markdown(view)

    return {
        "success": True,
        "url": url,
        "final_url": final_url,
        "status": fetched.get("status"),
        "tier_used": fetched.get("tier_used"),
        "title": view.get("title"),
        "byline": view.get("byline"),
        "site_name": view.get("site_name"),
        "lang": view.get("lang"),
        "excerpt": view.get("excerpt"),
        "word_count": view.get("word_count"),
        "removed_ads": view.get("removed_ads"),
        "images": view.get("images"),
        "links": view.get("links"),
        "blocks": view.get("blocks"),
        "markdown": markdown,
    }
