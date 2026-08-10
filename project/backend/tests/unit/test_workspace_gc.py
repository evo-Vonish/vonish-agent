from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from services.workspace_gc import quarantine_orphan_workspaces


def test_orphan_workspace_is_quarantined_not_deleted(tmp_path: Path) -> None:
    orphan_id = uuid4()
    orphan = tmp_path / str(orphan_id)
    orphan.mkdir()
    (orphan / "artifact.txt").write_text("recover me", encoding="utf-8")

    moved = quarantine_orphan_workspaces(
        tmp_path,
        set(),
        now=datetime(2026, 8, 10, 12, 0, tzinfo=timezone.utc),
    )

    destination = tmp_path / ".orphaned" / "20260810T120000Z" / str(orphan_id)
    assert moved == [(orphan, destination)]
    assert not orphan.exists()
    assert (destination / "artifact.txt").read_text(encoding="utf-8") == "recover me"


def test_valid_and_named_workspaces_are_never_moved(tmp_path: Path) -> None:
    valid_id = uuid4()
    valid = tmp_path / str(valid_id)
    valid.mkdir()
    named = tmp_path / "VonishAgent"
    named.mkdir()

    moved = quarantine_orphan_workspaces(tmp_path, {str(valid_id)})

    assert moved == []
    assert valid.is_dir()
    assert named.is_dir()
    assert not (tmp_path / ".orphaned").exists()
