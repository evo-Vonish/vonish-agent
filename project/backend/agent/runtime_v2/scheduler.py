"""Bounded, barrier-aware tool scheduling.

Read-only calls may share a bounded parallel lane. Mutations, commands, browser
actions, interactions, and unknown tools are serialization barriers. Input
ordering is preserved in the returned result list.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from typing import Any, TypeVar

TRequest = TypeVar("TRequest")
TResult = TypeVar("TResult")


READ_ONLY_TOOLS = frozenset(
    {
        "read_file",
        "file_read",
        "list_directory",
        "search_workspace",
        "glob_search",
        "git_status",
        "git_diff",
        "git_history",
        "web_search",
        "research_search",
        "research_status",
        "browser_status",
        "browser_snapshot",
        "list_artifact_skills",
        "list_document_options",
        "list_presentation_options",
        "load_mode",
    }
)


def is_parallel_safe(request: Any) -> bool:
    return str(getattr(request, "tool_name", "")) in READ_ONLY_TOOLS


def concurrency_key(request: Any) -> str | None:
    """Return an identity whose calls must not overlap inside a read lane."""

    tool_name = str(getattr(request, "tool_name", ""))
    arguments = getattr(request, "arguments", {}) or {}
    if not isinstance(arguments, dict):
        return None
    if tool_name.startswith("browser_"):
        session_id = (
            arguments.get("session_id")
            or arguments.get("browser_session_id")
            or arguments.get("tab_id")
            or "default"
        )
        return f"browser:{session_id}"
    # Repository readers are safe together across workspaces, but serializing
    # one repository avoids lock/index races with provider-specific Git setups.
    if tool_name.startswith("git_"):
        return f"git:{arguments.get('workspace_id') or arguments.get('path') or 'current'}"
    return None


class BoundedToolScheduler:
    def __init__(self, max_parallel: int = 4) -> None:
        self.max_parallel = max(1, min(int(max_parallel), 16))

    async def run(
        self,
        requests: Sequence[TRequest],
        execute: Callable[[TRequest], Awaitable[TResult]],
    ) -> list[TResult]:
        """Run requests with deterministic barriers and stable result order."""

        indexed = list(enumerate(requests))
        results: dict[int, TResult] = {}
        parallel_group: list[tuple[int, TRequest]] = []

        async def flush_parallel() -> None:
            nonlocal parallel_group
            if not parallel_group:
                return
            semaphore = asyncio.Semaphore(self.max_parallel)
            keyed_locks: dict[str, asyncio.Lock] = {}

            async def run_one(index: int, request: TRequest) -> tuple[int, TResult]:
                async with semaphore:
                    key = concurrency_key(request)
                    if key is None:
                        return index, await execute(request)
                    lock = keyed_locks.setdefault(key, asyncio.Lock())
                    async with lock:
                        return index, await execute(request)

            tasks = [
                asyncio.create_task(run_one(index, request))
                for index, request in parallel_group
            ]
            try:
                for index, result in await asyncio.gather(*tasks):
                    results[index] = result
            except asyncio.CancelledError:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                raise
            parallel_group = []

        for index, request in indexed:
            if is_parallel_safe(request):
                parallel_group.append((index, request))
                continue
            await flush_parallel()
            results[index] = await execute(request)
        await flush_parallel()
        return [results[index] for index in range(len(requests))]
