"""High-performance workspace glob + optional content search."""

from __future__ import annotations

import asyncio
import fnmatch
import os
import re
import time
from pathlib import Path
from typing import Any


DEFAULT_MAX_RESULTS = 80
DEFAULT_MAX_FILES_SCANNED = 20_000
DEFAULT_MAX_FILE_BYTES = 1_000_000
DEFAULT_MAX_TEXT_CHARS = 250_000
DEFAULT_MAX_MATCHES_PER_FILE = 5
DEFAULT_TIMEOUT_MS = 10_000

DEFAULT_EXCLUDE_GLOBS = [
    ".git/**",
    "**/.git/**",
    ".workspace/**",
    "**/.workspace/**",
    ".agent/**",
    "**/.agent/**",
    "node_modules/**",
    "**/node_modules/**",
    ".venv/**",
    "**/.venv/**",
    "venv/**",
    "**/venv/**",
    "__pycache__/**",
    "**/__pycache__/**",
    "dist/**",
    "**/dist/**",
    "build/**",
    "**/build/**",
    ".next/**",
    "**/.next/**",
    ".cache/**",
    "**/.cache/**",
    "coverage/**",
    "**/coverage/**",
    "target/**",
    "**/target/**",
    "*.pyc",
]

SKIP_DIR_NAMES = {
    ".git",
    ".workspace",
    ".agent",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    "dist",
    "build",
    ".next",
    ".cache",
    "coverage",
    "target",
}

BINARY_EXTENSIONS = {
    ".7z",
    ".bin",
    ".bmp",
    ".class",
    ".dll",
    ".doc",
    ".docx",
    ".eot",
    ".exe",
    ".gif",
    ".gz",
    ".ico",
    ".jar",
    ".jpeg",
    ".jpg",
    ".lockb",
    ".mov",
    ".mp3",
    ".mp4",
    ".o",
    ".obj",
    ".pdf",
    ".png",
    ".ppt",
    ".pptx",
    ".pyc",
    ".rar",
    ".so",
    ".tar",
    ".ttf",
    ".wasm",
    ".woff",
    ".woff2",
    ".xls",
    ".xlsx",
    ".zip",
}


def _clamp_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(parsed, maximum))


def _rel(path: Path, root: Path) -> str:
    return str(path.relative_to(root)).replace("\\", "/")


def _matches(path: str, globs: list[str]) -> bool:
    name = Path(path).name
    return any(fnmatch.fnmatch(path, glob) or fnmatch.fnmatch(name, glob) for glob in globs)


def _is_probably_binary(path: Path, max_bytes: int = 2048) -> bool:
    if path.suffix.lower() in BINARY_EXTENSIONS:
        return True
    try:
        with path.open("rb") as handle:
            sample = handle.read(max_bytes)
    except OSError:
        return True
    return b"\x00" in sample


def _compile_matcher(query: str, regex: bool, case_sensitive: bool):
    if not query:
        return None
    flags = 0 if case_sensitive else re.IGNORECASE
    if regex:
        compiled = re.compile(query, flags)

        def _regex_match(text: str) -> re.Match[str] | None:
            return compiled.search(text)

        return _regex_match
    needle = query if case_sensitive else query.lower()

    def _literal_match(text: str) -> tuple[int, int] | None:
        haystack = text if case_sensitive else text.lower()
        index = haystack.find(needle)
        if index == -1:
            return None
        return (index, index + len(needle))

    return _literal_match


def _line_preview(lines: list[str], line_index: int, context_lines: int) -> list[dict[str, Any]]:
    start = max(0, line_index - context_lines)
    end = min(len(lines), line_index + context_lines + 1)
    return [{"line": idx + 1, "text": lines[idx][:500]} for idx in range(start, end)]


def _scan_content(
    path: Path,
    query: str,
    regex: bool,
    case_sensitive: bool,
    context_lines: int,
    max_matches: int,
    max_text_chars: int,
) -> tuple[list[dict[str, Any]], int, bool]:
    matcher = _compile_matcher(query, regex, case_sensitive)
    if matcher is None:
        return [], 0, False

    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        raise

    too_large_text = len(text) > max_text_chars
    if too_large_text:
        text = text[:max_text_chars]

    lines = text.splitlines()
    matches: list[dict[str, Any]] = []
    total = 0
    for index, line in enumerate(lines):
        found = matcher(line)
        if not found:
            continue
        total += 1
        if len(matches) >= max_matches:
            continue
        if hasattr(found, "start"):
            start = found.start() + 1
            end = found.end() + 1
        else:
            start = found[0] + 1
            end = found[1] + 1
        matches.append(
            {
                "line": index + 1,
                "column": start,
                "end_column": end,
                "match": line.strip()[:300],
                "preview": _line_preview(lines, index, context_lines),
            }
        )
    return matches, total, too_large_text


def _run_glob_search(
    *,
    workspace_root: str,
    query: str = "",
    path: str = ".",
    include_globs: list[str] | None = None,
    exclude_globs: list[str] | None = None,
    search_filenames: bool = True,
    search_content: bool = False,
    regex: bool = False,
    case_sensitive: bool = False,
    max_results: int = DEFAULT_MAX_RESULTS,
    max_files_scanned: int = DEFAULT_MAX_FILES_SCANNED,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    max_text_chars: int = DEFAULT_MAX_TEXT_CHARS,
    max_matches_per_file: int = DEFAULT_MAX_MATCHES_PER_FILE,
    context_lines: int = 1,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
) -> dict[str, Any]:
    started = time.monotonic()
    timeout_ms = _clamp_int(timeout_ms, DEFAULT_TIMEOUT_MS, 500, 120_000)
    deadline = started + timeout_ms / 1000
    root = Path(workspace_root).resolve()
    target = (root / path).resolve()

    try:
        target.relative_to(root)
    except ValueError:
        return {"success": False, "error": f"Path escape blocked: {path}"}
    if not target.exists() or not target.is_dir():
        return {"success": False, "error": f"Directory not found: {path}"}
    if regex and query:
        try:
            re.compile(query, 0 if case_sensitive else re.IGNORECASE)
        except re.error as exc:
            return {"success": False, "error": f"Invalid regex: {exc}"}

    includes = include_globs or ["**/*"]
    excludes = exclude_globs or DEFAULT_EXCLUDE_GLOBS
    max_results = _clamp_int(max_results, DEFAULT_MAX_RESULTS, 1, 500)
    max_files_scanned = _clamp_int(max_files_scanned, DEFAULT_MAX_FILES_SCANNED, 100, 100_000)
    max_file_bytes = _clamp_int(max_file_bytes, DEFAULT_MAX_FILE_BYTES, 1024, 25_000_000)
    max_text_chars = _clamp_int(max_text_chars, DEFAULT_MAX_TEXT_CHARS, 1000, 2_000_000)
    max_matches_per_file = _clamp_int(max_matches_per_file, DEFAULT_MAX_MATCHES_PER_FILE, 1, 50)
    context_lines = _clamp_int(context_lines, 1, 0, 5)

    filename_matcher = _compile_matcher(query, regex, case_sensitive)
    results: list[dict[str, Any]] = []
    skipped = {
        "excluded": 0,
        "binary": 0,
        "too_large": 0,
        "too_large_text": 0,
        "decode_error": 0,
        "scan_limit": 0,
    }
    files_scanned = 0
    files_seen = 0
    total_content_matches = 0
    timed_out = False
    truncated = False

    stack = [target]
    while stack:
        if time.monotonic() >= deadline:
            timed_out = True
            truncated = True
            break
        current = stack.pop()
        try:
            entries = list(os.scandir(current))
        except OSError:
            continue

        for entry in entries:
            if time.monotonic() >= deadline:
                timed_out = True
                truncated = True
                break
            entry_path = Path(entry.path)
            try:
                if entry.is_dir(follow_symlinks=False):
                    if entry.name in SKIP_DIR_NAMES:
                        skipped["excluded"] += 1
                        continue
                    rel_dir = _rel(entry_path, root)
                    if _matches(f"{rel_dir}/", excludes) or _matches(f"{rel_dir}/**", excludes):
                        skipped["excluded"] += 1
                        continue
                    stack.append(entry_path)
                    continue
                if not entry.is_file(follow_symlinks=False):
                    continue
            except OSError:
                continue

            rel_path = _rel(entry_path, root)
            if not _matches(rel_path, includes) or _matches(rel_path, excludes):
                skipped["excluded"] += 1
                continue

            files_seen += 1
            if files_scanned >= max_files_scanned:
                skipped["scan_limit"] += 1
                truncated = True
                continue

            try:
                stat = entry_path.stat()
            except OSError:
                continue

            filename_hit = False
            if search_filenames and query:
                name_target = rel_path
                found = filename_matcher(name_target) if filename_matcher else None
                filename_hit = bool(found)
            elif search_filenames and not query:
                filename_hit = True

            content_matches: list[dict[str, Any]] = []
            content_match_count = 0
            too_large_text = False
            should_scan_content = search_content and query
            if should_scan_content:
                if stat.st_size > max_file_bytes:
                    skipped["too_large"] += 1
                elif _is_probably_binary(entry_path):
                    skipped["binary"] += 1
                else:
                    files_scanned += 1
                    try:
                        content_matches, content_match_count, too_large_text = _scan_content(
                            entry_path,
                            query,
                            regex,
                            case_sensitive,
                            context_lines,
                            max_matches_per_file,
                            max_text_chars,
                        )
                    except OSError:
                        skipped["decode_error"] += 1
                    if too_large_text:
                        skipped["too_large_text"] += 1
            else:
                files_scanned += 1

            total_content_matches += content_match_count
            if not filename_hit and not content_matches:
                continue

            score = (60 if filename_hit else 0) + min(content_match_count, 10) * 10
            if Path(rel_path).name.lower() == (query or "").lower():
                score += 20
            results.append(
                {
                    "path": rel_path,
                    "name": entry.name,
                    "size": stat.st_size,
                    "modified_at": int(stat.st_mtime),
                    "score": score,
                    "filename_match": filename_hit,
                    "content_match_count": content_match_count,
                    "content_matches": content_matches,
                }
            )
            if len(results) >= max_results:
                truncated = True
                break
        if timed_out or len(results) >= max_results:
            break

    results.sort(key=lambda item: (-int(item["score"]), item["path"]))
    elapsed_ms = int((time.monotonic() - started) * 1000)
    return {
        "success": True,
        "tool_name": "glob_search",
        "query": query,
        "root": str(root),
        "path": path,
        "search_filenames": search_filenames,
        "search_content": search_content,
        "regex": regex,
        "case_sensitive": case_sensitive,
        "timed_out": timed_out,
        "truncated": truncated,
        "elapsed_ms": elapsed_ms,
        "files_seen": files_seen,
        "files_scanned": files_scanned,
        "files_matched": len(results),
        "content_matches": total_content_matches,
        "skipped": skipped,
        "limits": {
            "max_results": max_results,
            "max_files_scanned": max_files_scanned,
            "max_file_bytes": max_file_bytes,
            "max_text_chars": max_text_chars,
            "max_matches_per_file": max_matches_per_file,
            "timeout_ms": timeout_ms,
        },
        "results": results[:max_results],
    }


async def handle_glob_search(**kwargs: Any) -> dict[str, Any]:
    """Run the filesystem search in a worker thread so the agent loop stays responsive."""
    return await asyncio.to_thread(_run_glob_search, **kwargs)
