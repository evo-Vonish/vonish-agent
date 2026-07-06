"""CSRF defense-in-depth for the cookie-authenticated website routes.

The primary CSRF defense is already the session/claim cookies' SameSite attribute
(lax for the user session, strict for admin + claim). This adds an Origin/Referer
allowlist check as a second layer on state-changing web routes.

Policy (intentionally lenient on ABSENT headers so non-browser clients and the test
suite are not broken — the SameSite cookie still covers those):
  - If an Origin header is present, it MUST equal CONFIG.public_origin, else reject.
  - Else if a Referer header is present, its scheme+host MUST equal public_origin.
  - If NEITHER is present, allow (fall back to the SameSite cookie).

The Bearer JSON API (api.py) is unaffected: it authenticates via Authorization
headers, which browsers never attach cross-site, so it has no CSRF surface.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from fastapi import HTTPException, Request

from config import CONFIG


def _origin(url: str) -> str:
    parts = urlsplit(url)
    if not parts.scheme or not parts.netloc:
        return ""
    return f"{parts.scheme}://{parts.netloc}"


async def enforce_origin(request: Request) -> None:
    """FastAPI dependency: reject a cross-origin state-changing request. See module doc."""
    allowed = _origin(CONFIG.public_origin)
    if not allowed:
        return  # misconfigured/empty public_origin -> do not block (SameSite still applies)

    origin = request.headers.get("origin")
    if origin:
        if _origin(origin) != allowed:
            raise HTTPException(status_code=403, detail={"code": "csrf", "message": "bad origin"})
        return

    referer = request.headers.get("referer")
    if referer:
        if _origin(referer) != allowed:
            raise HTTPException(status_code=403, detail={"code": "csrf", "message": "bad referer"})
        return

    # neither header present -> rely on the SameSite cookie
    return
