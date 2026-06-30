"""Client and lifecycle helpers for the local browser automation runtime."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from core.config import settings
from core.logging import get_logger

logger = get_logger(__name__)

_runtime_process: asyncio.subprocess.Process | None = None

# Shared HTTP client. Building an httpx client per request synchronously creates an SSL
# context (slow on Windows — it loads the system CA store), which runs ON the event loop
# and blocks it. The browser-status poll hits this every few seconds, wedging the entire
# backend (chat, /health, everything). Reuse one client so the context is built once.
_http_client: "httpx.AsyncClient | None" = None


def _get_http_client() -> "httpx.AsyncClient":
    global _http_client
    if _http_client is None or _http_client.is_closed:
        _http_client = httpx.AsyncClient(trust_env=False)
    return _http_client


async def _close_http_client() -> None:
    global _http_client
    client = _http_client
    _http_client = None
    if client and not client.is_closed:
        await client.aclose()


class BrowserRuntimeError(RuntimeError):
    """Structured Browser Runtime failure."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool = True,
        detail: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.detail = detail or {}

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": False,
            "code": self.code,
            "message": self.message,
            "source": "browser_runtime",
            "retryable": self.retryable,
            "detail": self.detail,
        }


def _runtime_path() -> Path:
    return Path(settings.browser_runtime_path).resolve()


def _runtime_env(runtime_dir: Path) -> dict[str, str]:
    parsed = urlparse(settings.browser_runtime_url)
    env = dict(os.environ)
    if parsed.hostname:
        env["BROWSER_RUNTIME_HOST"] = parsed.hostname
    if parsed.port:
        env["BROWSER_RUNTIME_PORT"] = str(parsed.port)
    # Browser Runtime is rendered through the Workbench, not as an OS window.
    # Keep the child runtime headless even if old env/config values ask otherwise.
    env["HEADLESS"] = "true"
    env.setdefault("SCREENSHOT_DIR", str(runtime_dir / "screenshots"))
    env.setdefault("TRACE_DIR", str(runtime_dir / "traces"))
    env.setdefault("DOWNLOADS_DIR", str(runtime_dir / "downloads"))
    if settings.browser_runtime_executable_path:
        env["BROWSER_EXECUTABLE_PATH"] = settings.browser_runtime_executable_path
    return env


async def _runtime_port_open(base_url: str, timeout: float = 0.25) -> bool:
    parsed = urlparse(base_url)
    if not parsed.hostname or not parsed.port:
        return True
    writer: asyncio.StreamWriter | None = None
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(parsed.hostname, parsed.port),
            timeout=timeout,
        )
        return True
    except (OSError, asyncio.TimeoutError):
        return False
    finally:
        if writer:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass


class BrowserRuntimeClient:
    """Async HTTP client for the local Playwright Browser Runtime."""

    def __init__(self, base_url: str | None = None, timeout: float | None = None) -> None:
        self.base_url = (base_url or settings.browser_runtime_url).rstrip("/")
        self.timeout = float(timeout or settings.browser_runtime_timeout)

    async def ensure_ready(self) -> dict[str, Any]:
        if not settings.browser_runtime_enabled:
            raise BrowserRuntimeError("BROWSER_RUNTIME_DISABLED", "browser_runtime is disabled.", retryable=False)

        try:
            health = await self.health()
            if health.get("ok") is not True or health.get("runtime") != "browser_runtime":
                raise BrowserRuntimeError(
                    "BROWSER_RUNTIME_PORT_CONFLICT",
                    f"{self.base_url} is responding, but it is not browser_runtime.",
                    retryable=False,
                    detail={"health": health},
                )
            return health
        except BrowserRuntimeError as first_error:
            if not settings.browser_runtime_auto_start:
                raise first_error
            await start_browser_runtime()
            deadline = asyncio.get_running_loop().time() + 20
            last_error = first_error
            while asyncio.get_running_loop().time() < deadline:
                await asyncio.sleep(0.5)
                try:
                    health = await self.health()
                    if health.get("ok") is True and health.get("runtime") == "browser_runtime":
                        return health
                except BrowserRuntimeError as error:
                    last_error = error
            raise BrowserRuntimeError(
                "BROWSER_RUNTIME_START_FAILED",
                f"browser_runtime did not become healthy: {last_error.message}",
                detail=last_error.detail,
            ) from last_error

    async def health(self) -> dict[str, Any]:
        return await self._request("GET", "/health", timeout=8)

    async def open(
        self,
        url: str,
        *,
        session_id: str | None = None,
        headless: bool | None = None,
        viewport_width: int = 1280,
        viewport_height: int = 720,
        locale: str | None = None,
        timezone: str | None = None,
    ) -> dict[str, Any]:
        await self.ensure_ready()
        payload: dict[str, Any] = {
            "url": url,
            # The public tool parameter is kept for compatibility, but the
            # product policy is fixed: never launch a visible Chrome window.
            "headless": True,
            "viewport_width": viewport_width,
            "viewport_height": viewport_height,
        }
        if session_id:
            payload["session_id"] = session_id
        if locale:
            payload["locale"] = locale
        if timezone:
            payload["timezone"] = timezone
        return await self._request("POST", "/api/browser/open", json_data=payload)

    async def snapshot(
        self,
        session_id: str,
        *,
        page_id: str | None = None,
        include_a11y: bool = True,
        include_screenshot: bool = True,
        include_som: bool = True,
        compression: str = "medium",
        force_rescreenshot: bool = False,
    ) -> dict[str, Any]:
        await self.ensure_ready()
        payload: dict[str, Any] = {
            "session_id": session_id,
            "include_a11y": include_a11y,
            "include_screenshot": include_screenshot,
            "include_som": include_som,
            "compression": compression,
            "force_rescreenshot": force_rescreenshot,
        }
        if page_id:
            payload["page_id"] = page_id
        return await self._request("POST", "/api/browser/snapshot", json_data=payload)

    async def action(
        self,
        session_id: str,
        action: dict[str, Any],
        *,
        page_id: str | None = None,
        observe_after: bool = True,
        approval_token: str | None = None,
    ) -> dict[str, Any]:
        await self.ensure_ready()
        payload: dict[str, Any] = {
            "session_id": session_id,
            "action": action,
            "observe_after": observe_after,
        }
        if page_id:
            payload["page_id"] = page_id
        if approval_token:
            payload["approval_token"] = approval_token
        return await self._request("POST", "/api/browser/action", json_data=payload)

    async def close(self, session_id: str) -> dict[str, Any]:
        await self.ensure_ready()
        return await self._request("POST", "/api/browser/close", json_data={"session_id": session_id})

    async def content(
        self,
        session_id: str,
        *,
        page_id: str | None = None,
    ) -> dict[str, Any]:
        """Return the active page's fully-rendered HTML via /api/browser/content.

        Lets Scrapling-backed scraping and the in-app reader view reuse this
        runtime's already-rendered browser instead of launching a second Chromium.
        Returns {"success", "session_id", "url", "html"}.
        """
        await self.ensure_ready()
        payload: dict[str, Any] = {"session_id": session_id}
        if page_id:
            payload["page_id"] = page_id
        return await self._request("POST", "/api/browser/content", json_data=payload)

    async def sessions(self) -> dict[str, Any]:
        await self.ensure_ready()
        return await self._request("GET", "/api/browser/sessions")

    async def status(self) -> dict[str, Any]:
        """Probe the runtime without auto-starting it."""
        if not await _runtime_port_open(self.base_url):
            return {
                "ok": False,
                "runtime": "browser_runtime",
                "health": {},
                "sessions": [],
                "total": 0,
            }
        try:
            sessions = await self._request("GET", "/api/browser/sessions", timeout=0.75)
        except BrowserRuntimeError as error:
            return {
                "ok": False,
                "runtime": "browser_runtime",
                "health": {},
                "sessions": [],
                "total": 0,
                "error": error.to_dict(),
            }
        return {
            "ok": True,
            "runtime": "browser_runtime",
            "health": {},
            "sessions": sessions.get("sessions", []),
            "total": int(sessions.get("total") or len(sessions.get("sessions", []))),
        }

    async def close_all_sessions(self) -> dict[str, Any]:
        """Close every active browser session known by the runtime."""
        await self.ensure_ready()
        listing = await self._request("GET", "/api/browser/sessions")
        sessions = listing.get("sessions", [])
        closed: list[str] = []
        failed: list[dict[str, Any]] = []
        for session in sessions:
            session_id = str(session.get("session_id") or session.get("sessionId") or "")
            if not session_id:
                continue
            try:
                await self.close(session_id)
                closed.append(session_id)
            except BrowserRuntimeError as error:
                failed.append({"session_id": session_id, "error": error.to_dict()})
        return {
            "success": not failed,
            "closed": closed,
            "failed": failed,
            "total": len(sessions),
        }

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_data: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        try:
            client = _get_http_client()
            response = await client.request(method, url, json=json_data, timeout=timeout or self.timeout)
        except httpx.TimeoutException as exc:
            raise BrowserRuntimeError("BROWSER_RUNTIME_TIMEOUT", f"{method} {url} timed out", detail={"url": url}) from exc
        except httpx.ConnectError as exc:
            raise BrowserRuntimeError(
                "BROWSER_RUNTIME_UNAVAILABLE",
                f"Cannot connect to browser_runtime at {self.base_url}",
                detail={"url": self.base_url},
            ) from exc
        except httpx.HTTPError as exc:
            raise BrowserRuntimeError("BROWSER_RUNTIME_HTTP_ERROR", str(exc), detail={"url": url}) from exc

        try:
            data = response.json()
        except ValueError as exc:
            raise BrowserRuntimeError(
                f"BROWSER_RUNTIME_HTTP_{response.status_code}",
                f"browser_runtime returned non-JSON HTTP {response.status_code}",
                detail={"body": response.text[:1000]},
            ) from exc

        if response.status_code >= 400 or data.get("success") is False or data.get("ok") is False:
            message = data.get("error_message") or data.get("message") or data.get("error") or response.reason_phrase
            code = data.get("error_code") or data.get("code") or f"BROWSER_RUNTIME_HTTP_{response.status_code}"
            raise BrowserRuntimeError(
                str(code),
                str(message),
                retryable=response.status_code >= 500,
                detail={"status": response.status_code, "response": data},
            )
        return data


async def start_browser_runtime() -> None:
    global _runtime_process
    if _runtime_process and _runtime_process.returncode is None:
        return

    runtime_dir = _runtime_path()
    entry = runtime_dir / "dist" / "index.js"
    if not entry.exists():
        raise BrowserRuntimeError(
            "BROWSER_RUNTIME_NOT_BUILT",
            f"browser_runtime build output not found: {entry}",
            retryable=False,
        )

    for folder in ("screenshots", "traces", "downloads"):
        (runtime_dir / folder).mkdir(parents=True, exist_ok=True)

    # 子进程输出落盘而非吞掉（原 DEVNULL → auto-start 模式无运行时日志可排障）。
    try:
        out_log = open(runtime_dir / "browser-runtime.out.log", "a", buffering=1)
        err_log = open(runtime_dir / "browser-runtime.err.log", "a", buffering=1)
    except Exception:
        out_log = err_log = asyncio.subprocess.DEVNULL

    logger.info(f"Starting browser_runtime from {entry}")
    _runtime_process = await asyncio.create_subprocess_exec(
        "node",
        str(entry),
        cwd=str(runtime_dir),
        env=_runtime_env(runtime_dir),
        stdout=out_log,
        stderr=err_log,
    )
    # Tie node (and any chromium it spawns) to this backend's lifetime so it can never
    # be orphaned if the backend dies abnormally — orphans pile up and exhaust resources.
    from core.win_job import tie_process_to_backend_lifetime

    tie_process_to_backend_lifetime(_runtime_process.pid)


async def shutdown_browser_runtime() -> None:
    global _runtime_process
    proc = _runtime_process
    if not proc or proc.returncode is not None:
        _runtime_process = None
        await _kill_runtime_port_processes()
        await _close_http_client()
        return
    # The process may already have exited between checks; ProcessLookupError on
    # terminate()/kill() must not bubble up as an uncaught exception on the stop path.
    try:
        proc.terminate()
    except ProcessLookupError:
        _runtime_process = None
        return
    try:
        await asyncio.wait_for(proc.wait(), timeout=5)
    except asyncio.TimeoutError:
        try:
            proc.kill()
            await proc.wait()
        except ProcessLookupError:
            pass
    finally:
        _runtime_process = None
        await _kill_runtime_port_processes()
        await _close_http_client()


async def _kill_runtime_port_processes() -> None:
    """Best-effort cleanup for orphaned runtime processes holding the runtime port."""
    if not sys.platform.startswith("win"):
        return

    parsed = urlparse(settings.browser_runtime_url)
    port = parsed.port
    if not port:
        return

    try:
        proc = await asyncio.create_subprocess_exec(
            "netstat",
            "-ano",
            "-p",
            "tcp",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=5)
    except Exception:
        return

    pids: set[str] = set()
    for raw_line in stdout.decode(errors="ignore").splitlines():
        parts = raw_line.split()
        if len(parts) < 5:
            continue
        local_address = parts[1]
        state = parts[3].upper()
        pid = parts[4]
        if state == "LISTENING" and local_address.rsplit(":", 1)[-1] == str(port) and pid.isdigit():
            pids.add(pid)

    current_pid = str(os.getpid())
    for pid in sorted(pids):
        if pid == current_pid:
            continue
        try:
            killer = await asyncio.create_subprocess_exec(
                "taskkill",
                "/PID",
                pid,
                "/T",
                "/F",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(killer.wait(), timeout=5)
        except Exception:
            logger.warning(f"Failed to kill orphaned browser_runtime process on port {port}: {pid}")
