"""Unit tests for the XLSX workbook version store (Phase 4).

Exercises the binary-snapshot contract in ``xlsx_engine/versions.py``: the
hidden per-workbook version dir, monotonically-increasing snapshots, the empty
history case, byte-exact restore, restore-records-a-new-version, kind coercion,
and the unknown-version-id error.

Run from ``F:/Projects/VonishAgent/project/backend``::

    .venv/Scripts/python.exe -m pytest tests/unit/test_xlsx_versions.py -q
"""
from __future__ import annotations

from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from xlsx_engine.versions import (
    list_workbook_versions,
    restore_workbook_version,
    snapshot_workbook_version,
    workbook_version_dir,
)


def _write_workbook(path: Path, cell_value: str, *, extra_sheet: bool = False) -> None:
    """Write a minimal real .xlsx with A1 = ``cell_value`` (and an optional
    second sheet so ``slide_count`` can be asserted > 1)."""
    wb = Workbook()
    wb.active["A1"] = cell_value
    if extra_sheet:
        wb.create_sheet("Second")
    wb.save(str(path))
    wb.close()


def _a1(path: Path) -> str:
    wb = load_workbook(str(path), read_only=True)
    try:
        return wb.active["A1"].value
    finally:
        wb.close()


# ---------------------------------------------------------------------------
# Version dir shape
# ---------------------------------------------------------------------------
def test_version_dir_is_hidden_and_per_workbook(tmp_path):
    a = tmp_path / "budget.xlsx"
    b = tmp_path / "forecast.xlsx"
    da = workbook_version_dir(a)
    db = workbook_version_dir(b)

    assert da.name == ".budget.versions"
    assert db.name == ".forecast.versions"
    assert da != db
    # merely asking for the dir must not create it
    assert not da.exists()


# ---------------------------------------------------------------------------
# Empty history
# ---------------------------------------------------------------------------
def test_list_empty_history(tmp_path):
    path = tmp_path / "wb.xlsx"
    _write_workbook(path, "hello")
    assert list_workbook_versions(path) == []


# ---------------------------------------------------------------------------
# Snapshot: index increments, files land on disk
# ---------------------------------------------------------------------------
def test_snapshot_increments_and_writes_files(tmp_path):
    path = tmp_path / "wb.xlsx"
    _write_workbook(path, "v0", extra_sheet=True)

    h1 = snapshot_workbook_version(path, label="generate", kind="generate")
    h2 = snapshot_workbook_version(path, label="edit one", kind="patch")
    h3 = snapshot_workbook_version(path, label="edit two", kind="patch")

    assert [v.version_id for v in h1] == ["v000"]
    assert [v.version_id for v in h2] == ["v000", "v001"]
    assert [v.version_id for v in h3] == ["v000", "v001", "v002"]
    assert [v.index for v in h3] == [0, 1, 2]
    assert [v.kind for v in h3] == ["generate", "patch", "patch"]

    # sheet count captured (two sheets: active + "Second")
    assert all(v.slide_count == 2 for v in h3)

    # every snapshot file exists at the deterministic path
    vdir = workbook_version_dir(path) / "versions"
    for vid in ("v000", "v001", "v002"):
        assert (vdir / f"{vid}.xlsx").exists(), f"missing snapshot {vid}"
    assert (vdir / "index.json").exists()

    # list_workbook_versions reads the same history back
    assert [v.version_id for v in list_workbook_versions(path)] == ["v000", "v001", "v002"]


# ---------------------------------------------------------------------------
# Kind coercion
# ---------------------------------------------------------------------------
def test_illegal_kind_coerced_to_patch(tmp_path):
    path = tmp_path / "wb.xlsx"
    _write_workbook(path, "x")
    history = snapshot_workbook_version(path, label="weird", kind="frobnicate")
    assert history[-1].kind == "patch"


def test_label_truncated_to_120(tmp_path):
    path = tmp_path / "wb.xlsx"
    _write_workbook(path, "x")
    history = snapshot_workbook_version(path, label="A" * 500, kind="patch")
    assert len(history[-1].label) == 120


# ---------------------------------------------------------------------------
# Restore: byte content comes back + a restore version is recorded
# ---------------------------------------------------------------------------
def test_restore_recovers_content_and_records_version(tmp_path):
    path = tmp_path / "wb.xlsx"

    # v000 has A1 == "original"
    _write_workbook(path, "original")
    snapshot_workbook_version(path, label="generate", kind="generate")

    # mutate the live file to A1 == "changed" and snapshot that as v001
    _write_workbook(path, "changed")
    snapshot_workbook_version(path, label="edit", kind="patch")
    assert _a1(path) == "changed"

    # roll back to v000
    restored = restore_workbook_version(path, "v000")

    # live file content is back to the original
    assert _a1(path) == "original"

    # restore recorded a new linear version (v002, kind="restore")
    assert restored.kind == "restore"
    assert restored.version_id == "v002"
    assert restored.label == "restore v000"

    history = list_workbook_versions(path)
    assert [v.kind for v in history] == ["generate", "patch", "restore"]
    assert len(history) == 3


def test_restore_snapshot_is_byte_identical(tmp_path):
    path = tmp_path / "wb.xlsx"
    _write_workbook(path, "keep-me")
    snapshot_workbook_version(path, label="generate", kind="generate")
    original_bytes = path.read_bytes()

    _write_workbook(path, "throwaway")
    snapshot_workbook_version(path, label="edit", kind="patch")

    restore_workbook_version(path, "v000")
    assert path.read_bytes() == original_bytes


# ---------------------------------------------------------------------------
# Restore errors
# ---------------------------------------------------------------------------
def test_restore_unknown_version_raises_keyerror(tmp_path):
    path = tmp_path / "wb.xlsx"
    _write_workbook(path, "x")
    snapshot_workbook_version(path, label="generate", kind="generate")
    with pytest.raises(KeyError):
        restore_workbook_version(path, "v999")


def test_restore_missing_snapshot_file_raises_filenotfound(tmp_path):
    path = tmp_path / "wb.xlsx"
    _write_workbook(path, "x")
    snapshot_workbook_version(path, label="generate", kind="generate")

    # delete the snapshot file but leave the index entry pointing nowhere real
    vdir = workbook_version_dir(path) / "versions"
    (vdir / "v000.xlsx").unlink()
    # the index's recorded slideir_path points at the now-deleted file too,
    # so both the deterministic path and the fallback are gone
    with pytest.raises(FileNotFoundError):
        restore_workbook_version(path, "v000")
