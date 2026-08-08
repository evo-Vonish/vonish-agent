"""Interactive terminal WebSocket route.

Exposes a single WebSocket endpoint that spawns a PowerShell shell rooted at a
conversation's workspace directory and streams its output back to the browser,
so the Workbench can host a real interactive terminal.

Protocol (JSON text frames, both directions)
--------------------------------------------
Endpoint: ``/api/terminal/ws/{conversation_id}?workspace_id=...&token=...``

Client -> server:
  {"type": "stdin",  "data": "<raw keystrokes>"}
  {"type": "resize", "cols": N, "rows": N}

Server -> client:
  {"type": "stdout", "data": "<raw shell bytes decoded utf-8/replace>"}
  {"type": "exit",   "code": N}

Two transport modes
--------------------
* ``pty``  — a real Windows ConPTY via ``pywinpty``. Interactive programs
  (REPLs, pagers, progress bars) work and ``resize`` is honoured.
* ``pipe`` — an ``asyncio`` subprocess with merged stdout/stderr, used when
  ``pywinpty`` is unavailable or the platform is not Windows. ``resize`` is a
  no-op in this mode.

The active mode is announced to the client in the first ``stdout`` frame and is
also logged, so the shipped mode is observable at runtime.

Security posture
----------------
This is a local desktop app whose agent already exposes full-access file and
shell tools; a workspace-rooted interactive shell is consistent with that trust
model. The shell is spawned with its working directory pinned to the resolved
workspace directory (``WORKSPACE_ROOT/<conversation_id>``) via the same
``workspace_root`` resolver every other workspace route uses, which rejects
path traversal / absolute-id escapes. Authentication mirrors the rest of the
app: when ``AUTH_REQUIRED`` is set, a valid bearer token must be supplied (via
the ``Authorization`` header or a ``token`` query param, since browsers cannot
set headers on a WebSocket handshake); when it is unset (the default local
posture) the shared dev user is used, exactly like the HTTP routes.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from core.auth import User, authenticate_connection
from services.account_session_service import SESSION_COOKIE
from core.authz import enforce_owner_scope, get_owned_conversation, require_workspace_access
from core.logging import get_logger
from db.session import get_session_maker
from services.git_service import WorkspaceGitError, workspace_root

logger = get_logger(__name__)

router = APIRouter(prefix="/api/terminal")


# ---------------------------------------------------------------------------
# PTY availability probe
# ---------------------------------------------------------------------------

_IS_WIN = sys.platform == "win32"
_PTY_AVAILABLE = False
PtyProcess = None  # type: ignore
if _IS_WIN:
    try:  # pragma: no cover - import guard
        from winpty import PtyProcess  # type: ignore

        _PTY_AVAILABLE = True
    except Exception as exc:  # pragma: no cover - optional dependency
        logger.warning(f"pywinpty unavailable, terminal will use pipe mode: {exc}")
else:
    # POSIX (the Linux cloud): a real PTY via ptyprocess running bash. The terminal
    # was PowerShell/pywinpty-only and died on Linux ("process exited code -1") because
    # it tried to spawn pwsh, which isn't installed — same bug class as shell_command.
    try:  # pragma: no cover - import guard
        from ptyprocess import PtyProcess  # type: ignore

        _PTY_AVAILABLE = True
    except Exception as exc:  # pragma: no cover - optional dependency
        logger.warning(f"ptyprocess unavailable, terminal will use pipe mode: {exc}")


def terminal_mode() -> str:
    """Return the transport mode this process will ship ('pty' or 'pipe')."""
    return "pty" if _PTY_AVAILABLE else "pipe"


def _shell_argv() -> list[str]:
    """The interactive shell to spawn: PowerShell on Windows, bash (then sh) on POSIX."""
    if _IS_WIN:
        return ["powershell.exe", "-NoLogo", "-NoProfile"]
    import shutil

    bash = shutil.which("bash") or ("/bin/bash" if os.path.exists("/bin/bash") else "")
    shell = bash or shutil.which("sh") or "/bin/sh"
    return [shell, "-i"]


# ---------------------------------------------------------------------------
# Auth (WebSocket-friendly)
# ---------------------------------------------------------------------------


async def _authenticate_ws(websocket: WebSocket, token: Optional[str]) -> Optional[User]:
    """Resolve the current user for a WebSocket handshake.

    Same-origin browser sessions arrive as HttpOnly cookies. A bearer query
    parameter remains accepted for non-browser OIDC clients.
    """
    header = websocket.headers.get("authorization", "")
    raw = ""
    if header.lower().startswith("bearer "):
        raw = header.split(" ", 1)[1].strip()
    elif token:
        raw = token.strip()

    try:
        return await authenticate_connection(
            access_token=raw,
            session_secret=websocket.cookies.get(SESSION_COOKIE, ""),
        )
    except Exception:
        return None


# ---------------------------------------------------------------------------
# PTY session (Windows ConPTY via pywinpty)
# ---------------------------------------------------------------------------


class _PtySession:
    """Bridges a ConPTY shell to a WebSocket via a background reader thread."""

    def __init__(self, cwd: Path, cols: int, rows: int) -> None:
        env = os.environ.copy()
        # A stable, non-paging environment keeps the stream sane for a browser.
        env.setdefault("TERM", "xterm-256color")
        self._proc = PtyProcess.spawn(
            _shell_argv(),
            cwd=str(cwd),
            env=env,
            dimensions=(rows, cols),
        )
        self._closed = False

    def write(self, data: str) -> None:
        if not self._closed:
            try:
                # winpty takes str; ptyprocess (POSIX) takes bytes.
                self._proc.write(data if _IS_WIN else data.encode("utf-8", "replace"))
            except Exception:
                pass

    def resize(self, cols: int, rows: int) -> None:
        try:
            self._proc.setwinsize(rows, cols)
        except Exception:
            pass

    def read(self, size: int = 4096) -> Optional[str]:
        """Block for the next chunk. Returns None at EOF."""
        try:
            chunk = self._proc.read(size)
        except EOFError:
            return None
        except Exception:
            return None
        if chunk is None:
            return None
        # winpty returns str; ptyprocess (POSIX) returns bytes.
        return chunk if isinstance(chunk, str) else chunk.decode("utf-8", "replace")

    def is_alive(self) -> bool:
        try:
            return bool(self._proc.isalive())
        except Exception:
            return False

    def exit_code(self) -> int:
        code = None
        try:
            code = self._proc.exitstatus
        except Exception:
            code = None
        return int(code) if code is not None else 0

    def close(self) -> None:
        self._closed = True
        try:
            if self._proc.isalive():
                self._proc.terminate(force=True)
        except Exception:
            pass
        try:
            self._proc.close(force=True)
        except Exception:
            pass


async def _run_pty(websocket: WebSocket, cwd: Path, cols: int, rows: int) -> None:
    loop = asyncio.get_running_loop()
    session = _PtySession(cwd, cols, rows)
    exited = asyncio.Event()
    exit_code_holder: dict[str, int] = {}

    def _reader() -> None:
        # Blocking reads happen on a worker thread; each chunk is scheduled back
        # onto the event loop as a stdout frame.
        try:
            while True:
                chunk = session.read(4096)
                if chunk is None or chunk == "":
                    if not session.is_alive():
                        break
                    if chunk is None:
                        break
                    continue
                asyncio.run_coroutine_threadsafe(
                    _safe_send(websocket, {"type": "stdout", "data": chunk}), loop
                )
        finally:
            exit_code_holder["code"] = session.exit_code()
            loop.call_soon_threadsafe(exited.set)

    reader = threading.Thread(target=_reader, name="terminal-pty-reader", daemon=True)
    reader.start()

    try:
        while not exited.is_set():
            recv_task = asyncio.ensure_future(websocket.receive_text())
            exit_task = asyncio.ensure_future(exited.wait())
            done, pending = await asyncio.wait(
                {recv_task, exit_task}, return_when=asyncio.FIRST_COMPLETED
            )
            for task in pending:
                task.cancel()
            if recv_task in done:
                try:
                    raw = recv_task.result()
                except WebSocketDisconnect:
                    break
                _apply_client_message(raw, session)
            else:
                break
    finally:
        session.close()
        code = exit_code_holder.get("code", session.exit_code())
        await _safe_send(websocket, {"type": "exit", "code": code})
        await asyncio.to_thread(reader.join, 2.0)


# ---------------------------------------------------------------------------
# Pipe session (asyncio subprocess fallback)
# ---------------------------------------------------------------------------


async def _run_pipe(websocket: WebSocket, cwd: Path) -> None:
    if _IS_WIN:
        argv = ["powershell.exe", "-NoLogo", "-NoProfile", "-NoExit", "-Command", "-"]
    else:
        argv = _shell_argv()  # bash -i reads commands from stdin
    proc = await asyncio.create_subprocess_exec(
        *argv,
        cwd=str(cwd),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )

    async def _pump_output() -> None:
        assert proc.stdout is not None
        while True:
            chunk = await proc.stdout.read(4096)
            if not chunk:
                break
            await _safe_send(
                websocket,
                {"type": "stdout", "data": chunk.decode("utf-8", errors="replace")},
            )

    output_task = asyncio.ensure_future(_pump_output())

    try:
        while True:
            recv_task = asyncio.ensure_future(websocket.receive_text())
            wait_task = asyncio.ensure_future(proc.wait())
            done, pending = await asyncio.wait(
                {recv_task, wait_task}, return_when=asyncio.FIRST_COMPLETED
            )
            for task in pending:
                task.cancel()
            if wait_task in done:
                break
            try:
                raw = recv_task.result()
            except WebSocketDisconnect:
                break
            msg = _parse_message(raw)
            if msg is None:
                continue
            if msg.get("type") == "stdin" and proc.stdin is not None:
                # No PTY: keystrokes are fed straight to the shell's stdin.
                try:
                    proc.stdin.write(str(msg.get("data", "")).encode("utf-8"))
                    await proc.stdin.drain()
                except Exception:
                    break
            # 'resize' is a no-op without a PTY.
    finally:
        output_task.cancel()
        code = proc.returncode
        if code is None:
            try:
                proc.terminate()
            except ProcessLookupError:
                pass
            try:
                code = await asyncio.wait_for(proc.wait(), timeout=2.0)
            except Exception:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                code = proc.returncode
        await _safe_send(websocket, {"type": "exit", "code": int(code or 0)})


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def _parse_message(raw: str) -> Optional[dict[str, Any]]:
    try:
        msg = json.loads(raw)
    except (ValueError, TypeError):
        return None
    return msg if isinstance(msg, dict) else None


def _apply_client_message(raw: str, session: "_PtySession") -> None:
    msg = _parse_message(raw)
    if msg is None:
        return
    kind = msg.get("type")
    if kind == "stdin":
        session.write(str(msg.get("data", "")))
    elif kind == "resize":
        try:
            cols = int(msg.get("cols", 80))
            rows = int(msg.get("rows", 24))
        except (TypeError, ValueError):
            return
        session.resize(max(cols, 1), max(rows, 1))


async def _safe_send(websocket: WebSocket, payload: dict[str, Any]) -> None:
    try:
        await websocket.send_text(json.dumps(payload))
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Route
# ---------------------------------------------------------------------------


@router.websocket("/ws/{conversation_id}")
async def terminal_ws(
    websocket: WebSocket,
    conversation_id: str,
    workspace_id: Optional[str] = Query(default=None),
    token: Optional[str] = Query(default=None),
    cols: int = Query(default=80),
    rows: int = Query(default=24),
) -> None:
    """Interactive terminal WebSocket rooted at the conversation workspace."""
    await websocket.accept()

    user = await _authenticate_ws(websocket, token)
    if user is None:
        await _safe_send(websocket, {"type": "exit", "code": -1})
        await websocket.close(code=1008)
        return

    # The workspace id defaults to the conversation id, matching how every other
    # workspace route treats WORKSPACE_ROOT/<conversation_id> as the root.
    ws_id = (workspace_id or conversation_id or "").strip()
    if not ws_id:
        await _safe_send(websocket, {"type": "exit", "code": -1})
        await websocket.close(code=1008)
        return

    if enforce_owner_scope():
        from fastapi import HTTPException
        from uuid import UUID as _UUID

        try:
            async with get_session_maker()() as session:
                await require_workspace_access(session, user, ws_id)
                try:
                    _UUID(conversation_id)
                except ValueError:
                    pass
                else:
                    await get_owned_conversation(session, user, conversation_id)
        except HTTPException:
            await _safe_send(
                websocket,
                {"type": "stdout", "data": "[terminal] workspace access denied\r\n"},
            )
            await _safe_send(websocket, {"type": "exit", "code": -1})
            await websocket.close(code=1008)
            return

    try:
        cwd = workspace_root(ws_id)
    except WorkspaceGitError as exc:
        await _safe_send(
            websocket, {"type": "stdout", "data": f"[terminal] {exc}\r\n"}
        )
        await _safe_send(websocket, {"type": "exit", "code": -1})
        await websocket.close(code=1011)
        return

    mode = terminal_mode()
    logger.info(
        f"terminal session start mode={mode} cwd={cwd}",
        extra={"conversation_id": conversation_id, "user_id": user.id},
    )
    await _safe_send(
        websocket,
        {"type": "stdout", "data": f"[terminal] mode={mode} cwd={cwd}\r\n"},
    )

    try:
        if _PTY_AVAILABLE:
            await _run_pty(websocket, cwd, max(int(cols), 1), max(int(rows), 1))
        else:
            await _run_pipe(websocket, cwd)
    except WebSocketDisconnect:
        pass
    except Exception as exc:  # pragma: no cover - defensive
        logger.error(f"terminal session error: {exc}")
    finally:
        try:
            await websocket.close()
        except Exception:
            pass
        logger.info(
            "terminal session end",
            extra={"conversation_id": conversation_id, "user_id": user.id},
        )
