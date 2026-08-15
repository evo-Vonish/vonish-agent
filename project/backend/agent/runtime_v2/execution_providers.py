"""Replaceable local/remote execution boundaries for Runtime V2."""

from __future__ import annotations

import asyncio
import os
import signal
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from core.win_job import WindowsProcessJob


@dataclass(frozen=True, slots=True)
class FileIdentity:
    path: str
    size: int
    modified_ns: int
    sha256: str


class FileSystemProvider(Protocol):
    async def identity(self, path: Path) -> FileIdentity: ...
    async def read_bytes(self, path: Path) -> bytes: ...
    async def write_bytes(self, path: Path, content: bytes) -> None: ...


@dataclass(frozen=True, slots=True)
class CommandRequest:
    argv: Sequence[str]
    cwd: Path
    env: Mapping[str, str] = field(default_factory=dict)
    timeout_seconds: float = 30.0


@dataclass(frozen=True, slots=True)
class CommandResult:
    returncode: int | None
    stdout: bytes
    stderr: bytes
    timed_out: bool = False
    cancelled: bool = False
    duration_ms: float = 0.0


class SubprocessProvider(Protocol):
    async def run(self, request: CommandRequest) -> CommandResult: ...


class ShellProvider(Protocol):
    def argv(self, command: str) -> Sequence[str]: ...


class LocalFileSystemProvider:
    async def identity(self, path: Path) -> FileIdentity:
        import hashlib

        resolved = path.resolve()
        data = await asyncio.to_thread(resolved.read_bytes)
        stat = await asyncio.to_thread(resolved.stat)
        return FileIdentity(
            path=str(resolved),
            size=int(stat.st_size),
            modified_ns=int(stat.st_mtime_ns),
            sha256=hashlib.sha256(data).hexdigest(),
        )

    async def read_bytes(self, path: Path) -> bytes:
        return await asyncio.to_thread(path.read_bytes)

    async def write_bytes(self, path: Path, content: bytes) -> None:
        await asyncio.to_thread(path.write_bytes, content)


class LocalSubprocessProvider:
    """Run one local process with deterministic tree cancellation."""

    @staticmethod
    async def _terminate_tree(process: asyncio.subprocess.Process, job: WindowsProcessJob) -> None:
        if process.returncode is not None:
            return
        if os.name == "nt":
            if not job.terminate():
                process.kill()
        else:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                process.kill()
        try:
            await asyncio.wait_for(process.wait(), timeout=5)
        except (asyncio.TimeoutError, ProcessLookupError):
            pass

    async def run(self, request: CommandRequest) -> CommandResult:
        started = time.monotonic()
        kwargs: dict[str, object] = {}
        if os.name != "nt":
            kwargs["start_new_session"] = True
        process = await asyncio.create_subprocess_exec(
            *[str(item) for item in request.argv],
            cwd=str(request.cwd),
            env=dict(request.env),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            **kwargs,
        )
        job = WindowsProcessJob()
        job.attach(process.pid)
        try:
            try:
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(),
                    timeout=max(1.0, min(float(request.timeout_seconds), 600.0)),
                )
            except asyncio.TimeoutError:
                await self._terminate_tree(process, job)
                return CommandResult(
                    returncode=process.returncode,
                    stdout=b"",
                    stderr=b"",
                    timed_out=True,
                    duration_ms=(time.monotonic() - started) * 1000,
                )
            except asyncio.CancelledError:
                await self._terminate_tree(process, job)
                raise
            return CommandResult(
                returncode=process.returncode,
                stdout=stdout,
                stderr=stderr,
                duration_ms=(time.monotonic() - started) * 1000,
            )
        finally:
            job.close()
