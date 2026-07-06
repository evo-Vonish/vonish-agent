"""Workbook version store — binary .xlsx snapshots for history & rollback.

Every generate / patch / restore takes a *binary* snapshot of the whole .xlsx
file into ``<dir>/.<stem>.versions/versions/`` and appends an entry to
``versions/index.json``. A restore copies a chosen snapshot back over the live
file (and itself records a new ``restore`` version, so history stays linear and
auditable — the same philosophy ppt_engine's ``versions.py`` uses).

**Why a binary copy instead of an IR json snapshot** (unlike ppt/docx): the
design spec is explicit that xlsx's autorepair and patch layers edit the saved
.xlsx file *directly* on disk (see ``autorepair.py`` / ``patch.py``); the
in-memory ``WorkbookLayout`` is never re-synced from those mechanical edits, so
the file itself is the only complete source of truth. ``copy2``-ing the whole
workbook is therefore both simpler and strictly more faithful than
re-serialising a possibly-stale IR.

**Disk-format compatibility**: the ``index.json`` array and every
``ArtifactVersion`` field name/semantics are IDENTICAL to the shared/ppt store
(see ``artifact_engine_shared/versions.py``). The *only* difference is the
snapshot filename — ``v{index:03d}.xlsx`` rather than
``v{index:03d}.slideir.json`` — and the ``slideir_path`` field (kept under that
name for on-disk format parity) points at the .xlsx snapshot. Listing reuses
the shared reader unchanged; snapshot/restore reimplement the write side here
because the payload is a binary copy, not a json dump.
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from artifact_engine_shared.schema_base import ArtifactVersion
from artifact_engine_shared.versions import list_versions

_VALID_KINDS = ("generate", "patch", "restore")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def workbook_version_dir(xlsx_path: str | Path) -> Path:
    """Return the per-workbook version root ``<dir>/.<stem>.versions``.

    Hidden (dot-prefixed) and unique per workbook so two .xlsx files in the
    same directory keep independent histories. The directory is NOT created
    here — snapshotting creates it lazily.
    """
    p = Path(xlsx_path)
    return p.parent / f".{p.stem}.versions"


def _versions_subdir(xlsx_path: str | Path) -> Path:
    """The ``versions/`` sub-layer that shared's reader/writer expect inside
    the artifact dir (shared's ``list_versions`` reads
    ``<artifact_dir>/versions/index.json``)."""
    return workbook_version_dir(xlsx_path) / "versions"


def _index_path(xlsx_path: str | Path) -> Path:
    return _versions_subdir(xlsx_path) / "index.json"


def _count_sheets(xlsx_path: str | Path) -> int:
    """Number of sheets in the workbook, or 0 if it cannot be opened."""
    try:
        from openpyxl import load_workbook

        wb = load_workbook(str(xlsx_path), read_only=True)
        try:
            return len(wb.sheetnames)
        finally:
            wb.close()
    except Exception:
        return 0


def list_workbook_versions(xlsx_path: str | Path) -> list[ArtifactVersion]:
    """List saved versions for a workbook (oldest first), or ``[]`` if no
    history exists yet. Delegates to the shared reader over this workbook's
    hidden version dir."""
    return list_versions(workbook_version_dir(xlsx_path))


def snapshot_workbook_version(
    xlsx_path: str | Path,
    *,
    label: str,
    kind: str,
    grade: str = "",
) -> list[ArtifactVersion]:
    """Binary-snapshot the current .xlsx, append it to the index, return history.

    The whole workbook file is ``copy2``-ed to
    ``<dir>/.<stem>.versions/versions/v{index:03d}.xlsx`` (preserving mtime);
    an ``ArtifactVersion`` record is appended to ``index.json``. ``kind`` is
    coerced to ``"patch"`` if it is not one of ``generate``/``patch``/
    ``restore``; ``slide_count`` is the sheet count; ``label`` is truncated to
    120 chars. The on-disk field layout matches the shared/ppt store exactly.
    """
    src = Path(xlsx_path)
    vdir = _versions_subdir(xlsx_path)
    vdir.mkdir(parents=True, exist_ok=True)

    existing = list_workbook_versions(xlsx_path)
    index = len(existing)
    version_id = f"v{index:03d}"
    snap_path = vdir / f"{version_id}.xlsx"
    shutil.copy2(src, snap_path)

    entry = ArtifactVersion(
        version_id=version_id,
        index=index,
        label=label[:120],
        kind=kind if kind in _VALID_KINDS else "patch",
        created_at=_now_iso(),
        slide_count=_count_sheets(xlsx_path),
        grade=grade,
        slideir_path=str(snap_path).replace("\\", "/"),
    )
    history = existing + [entry]
    _index_path(xlsx_path).write_text(
        json.dumps([v.model_dump(mode="json") for v in history],
                   ensure_ascii=False, indent=2),
        encoding="utf-8")
    return history


def restore_workbook_version(xlsx_path: str | Path, version_id: str) -> ArtifactVersion:
    """Restore a saved snapshot over the live workbook and record it.

    Locates the snapshot for ``version_id`` — preferring the deterministic
    ``<dir>/.<stem>.versions/versions/<version_id>.xlsx`` path (so rollback
    survives a relocated/copied workspace), falling back to the recorded
    absolute path — copies it back over ``xlsx_path``, then immediately takes a
    fresh ``kind="restore"`` snapshot (restore is itself a new version so the
    history stays linear and re-rollable). Returns that new restore record.

    Raises ``KeyError`` if ``version_id`` is unknown, ``FileNotFoundError`` if
    its snapshot file is missing.
    """
    target: ArtifactVersion | None = None
    for v in list_workbook_versions(xlsx_path):
        if v.version_id == version_id:
            target = v
            break
    if target is None:
        raise KeyError(f"version {version_id} not found for {xlsx_path}")

    snap_path = _versions_subdir(xlsx_path) / f"{version_id}.xlsx"
    if not snap_path.exists():
        recorded = Path(target.slideir_path)
        if not recorded.exists():
            raise FileNotFoundError(f"snapshot for {version_id} is missing")
        snap_path = recorded

    shutil.copy2(snap_path, Path(xlsx_path))
    history = snapshot_workbook_version(
        xlsx_path, label=f"restore {version_id}", kind="restore")
    return history[-1]


__all__ = [
    "workbook_version_dir",
    "list_workbook_versions",
    "snapshot_workbook_version",
    "restore_workbook_version",
]
