"""Browser Runtime control endpoints for the frontend shell."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from core.auth import User, get_current_user
from core.config import settings

router = APIRouter(prefix="/api/browser-runtime")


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
