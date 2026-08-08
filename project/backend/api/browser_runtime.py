"""Browser Runtime control endpoints for the frontend shell."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel

from core.auth import User, get_current_user
from core.config import settings

router = APIRouter(prefix="/api/browser-runtime")


class BrowserOpenRequest(BaseModel):
    url: str


@router.post("/open")
async def browser_runtime_open(req: BrowserOpenRequest, _: User = Depends(get_current_user)) -> dict[str, Any]:
    """Open a URL in the local browser runtime and return session + snapshot so the
    frontend can mount it as a Workbench Browser tab (used by the reader 'load into Browser' button)."""
    if not settings.browser_runtime_enabled:
        return {"success": False, "error": "browser_runtime is disabled"}

    url = (req.url or "").strip()
    if not url:
        return {"success": False, "error": "A non-empty 'url' is required."}
    if not (url.startswith("http://") or url.startswith("https://")):
        url = "https://" + url

    from core.url_safety import UnsafeUrlError, assert_safe_public_http_url

    try:
        url = assert_safe_public_http_url(url)
    except UnsafeUrlError as exc:
        return {"success": False, "error": str(exc)}

    from tools.browser_runtime_client import BrowserRuntimeClient, BrowserRuntimeError

    client = BrowserRuntimeClient()
    try:
        opened = await client.open(url=url)
        sid = opened.get("session_id") if isinstance(opened, dict) else None
        snapshot: dict[str, Any] = {}
        if sid:
            try:
                snapshot = await client.snapshot(sid)
            except BrowserRuntimeError:
                snapshot = {}
        return {
            "success": True,
            "session_id": sid,
            "page_id": opened.get("page_id") if isinstance(opened, dict) else None,
            "url": (opened.get("url") if isinstance(opened, dict) else None) or url,
            "title": opened.get("title") if isinstance(opened, dict) else None,
            "snapshot": snapshot,
        }
    except BrowserRuntimeError as error:
        return {"success": False, "error": error.to_dict()}


@router.get("/status")
async def browser_runtime_status(_: User = Depends(get_current_user)) -> dict[str, Any]:
    """Return Browser Runtime state without auto-starting it."""
    if not settings.browser_runtime_enabled:
        return {"enabled": False, "running": False, "sessions": [], "total": 0}

    from tools.browser_runtime_client import BrowserRuntimeClient, BrowserRuntimeError

    try:
        status = await BrowserRuntimeClient().status()
        total = int(status.get("total") or 0)
        return {
            "enabled": True,
            "running": total > 0,
            "service_alive": bool(status.get("ok")),
            "sessions": status.get("sessions", []),
            "total": total,
            "health": status.get("health", {}),
            "error": status.get("error"),
        }
    except BrowserRuntimeError as error:
        return {
            "enabled": True,
            "running": False,
            "service_alive": False,
            "sessions": [],
            "total": 0,
            "error": error.to_dict(),
        }


@router.post("/stop")
async def stop_browser_runtime(_: User = Depends(get_current_user)) -> dict[str, Any]:
    """Stop visible browser control: close sessions and stop the local child process."""
    if not settings.browser_runtime_enabled:
        return {"success": True, "enabled": False, "closed": [], "failed": []}

    from tools.browser_runtime_client import (
        BrowserRuntimeClient,
        BrowserRuntimeError,
        shutdown_browser_runtime,
    )

    close_result: dict[str, Any] = {"success": True, "closed": [], "failed": []}
    client = BrowserRuntimeClient()
    try:
        status = await client.status()
        if status.get("ok"):
            close_result = await client.close_all_sessions()
    except BrowserRuntimeError as error:
        close_result = {"success": False, "closed": [], "failed": [{"error": error.to_dict()}]}

    await shutdown_browser_runtime()
    return {
        "success": bool(close_result.get("success", True)),
        "enabled": True,
        "closed": close_result.get("closed", []),
        "failed": close_result.get("failed", []),
    }


@router.get("/screenshot/{ref}", response_model=None)
async def browser_runtime_screenshot(ref: str, _: User = Depends(get_current_user)) -> Any:
    """Proxy Browser Runtime screenshots through the main backend origin."""
    if not settings.browser_runtime_enabled:
        return {"success": False, "error": "browser_runtime is disabled"}

    import httpx

    url = f"{settings.browser_runtime_url.rstrip('/')}/api/screenshot/{ref}"
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=20) as client:
            response = await client.get(url)
    except httpx.HTTPError as exc:
        return {"success": False, "error": str(exc)}

    if response.status_code >= 400:
        return {"success": False, "error": response.text[:1000], "status": response.status_code}
    return Response(
        content=response.content,
        media_type=response.headers.get("content-type", "image/jpeg"),
        headers={"Cache-Control": "public, max-age=120"},
    )
