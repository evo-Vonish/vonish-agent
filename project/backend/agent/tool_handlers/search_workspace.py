"""search_workspace tool handler — compatibility wrapper over glob_search."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from agent.tool_handlers.glob_search import handle_glob_search


DEFAULT_MAX_RESULTS = 50
DEFAULT_CONTEXT_LINES = 2
DEFAULT_TIMEOUT_MS = 10_000


async def handle_search_workspace(
    conversation_id: str = "",
    pattern: str = "",
    path: str = ".",
    regex: bool = False,
    case_sensitive: bool = False,
    include_globs: list[str] | None = None,
    exclude_globs: list[str] | None = None,
    max_results: int = DEFAULT_MAX_RESULTS,
    context_lines: int = DEFAULT_CONTEXT_LINES,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
    workspace_root: str = "",
    workspace_path: str = "",
    **_: Any,
) -> dict[str, Any]:
    """Search text patterns across workspace files.

    This old tool intentionally maps to the newer glob_search engine so broad
    searches have internal timeout/scan limits and do not block the workflow.
    """

    if not pattern:
        return {"success": False, "error": "pattern is required"}

    if workspace_path:
        ws = Path(workspace_path)
    elif workspace_root:
        ws = Path(workspace_root) / conversation_id
    else:
        from core.config import settings

        ws = Path(settings.workspace_root) / conversation_id

    data = await handle_glob_search(
        workspace_root=str(ws),
        query=pattern,
        path=path,
        include_globs=include_globs,
        exclude_globs=exclude_globs,
        search_filenames=False,
        search_content=True,
        regex=regex,
        case_sensitive=case_sensitive,
        max_results=max_results,
        context_lines=context_lines,
        timeout_ms=timeout_ms,
    )
    if not data.get("success"):
        return data

    legacy_results: list[dict[str, Any]] = []
    for file_result in data.get("results", []):
        rel_path = str(file_result.get("path", ""))
        for match in file_result.get("content_matches", []):
            legacy_results.append(
                {
                    "path": rel_path,
                    "line": match.get("line"),
                    "column": match.get("column"),
                    "match": match.get("match", ""),
                    "preview": match.get("preview", []),
                }
            )
            if len(legacy_results) >= max_results:
                break
        if len(legacy_results) >= max_results:
            break

    return {
        "success": True,
        "query": {
            "pattern": pattern,
            "regex": regex,
            "path": path,
        },
        "total_matches": data.get("content_matches", len(legacy_results)),
        "truncated": data.get("truncated", False),
        "timed_out": data.get("timed_out", False),
        "elapsed_ms": data.get("elapsed_ms"),
        "results": legacy_results,
        "files_scanned": data.get("files_scanned", 0),
        "skipped": data.get("skipped", {}),
    }
