"""Conservative, recoverable workspace garbage collection."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID


def quarantine_orphan_workspaces(
    workspace_root: Path,
    valid_ids: set[str],
    *,
    now: datetime | None = None,
) -> list[tuple[Path, Path]]:
    """Move UUID-like orphan workspaces into a dated quarantine directory.

    Nothing is permanently deleted. Named project directories are never moved,
    and a conflicting destination fails closed by leaving the source untouched.
    """

    root = workspace_root.resolve()
    if not root.is_dir():
        return []

    stamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    quarantine_root = root / ".orphaned" / stamp
    moved: list[tuple[Path, Path]] = []

    for candidate in root.iterdir():
        if not candidate.is_dir() or candidate.name == ".orphaned":
            continue
        if candidate.name in valid_ids:
            continue
        try:
            parsed = UUID(candidate.name)
        except ValueError:
            # Human/project names are user data, never garbage by inference.
            continue
        if str(parsed) in valid_ids or parsed.hex in valid_ids:
            continue

        destination = quarantine_root / candidate.name
        if destination.exists():
            continue
        quarantine_root.mkdir(parents=True, exist_ok=True)
        try:
            candidate.rename(destination)
        except OSError:
            # Recovery safety wins over cleanup completeness.
            continue
        moved.append((candidate, destination))

    return moved
