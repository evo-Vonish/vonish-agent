"""Generic artifact version store — IR snapshots for history & rollback.

Extracted from ``ppt_engine/versions.py``. Every generate / patch / restore
writes a snapshot of the artifact's IR into ``<artifact_dir>/versions/`` and
appends an entry to ``versions/index.json``. A restore re-renders the
artifact from a chosen snapshot.

**Disk-format compatibility contract**: the on-disk layout and the
``ArtifactVersion`` field names/semantics here are IDENTICAL to
ppt_engine's existing ``DeckVersion`` + ``versions/index.json``:

  * directory: ``<artifact_dir>/versions/``
  * index file: ``versions/index.json`` — a JSON array of version records
  * snapshot file: ``versions/v{index:03d}.slideir.json`` — a JSON array of
    IR items (``model_dump(mode="json")`` per item)
  * record fields: ``version_id, index, label, kind, created_at,
    slide_count, grade, slideir_path`` — unchanged names/types.

This means ppt_engine's *existing* ``outputs/ppt/<deck_id>/versions/`` trees
can be read back by these generic functions with no migration, and
conversely anything this module writes is readable by ppt_engine's own
``versions.py`` unchanged. The generic functions are parameterised over the
IR item type via ``item_loader``/``item_dumper`` callables instead of
importing ``SlideIR`` directly — this is the only real change from the
ppt_engine original, and it does not touch the wire format.

docx_engine / xlsx_engine should import and use these functions directly
rather than writing their own version store.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, TypeVar

from .schema_base import ArtifactVersion

T = TypeVar("T")

# type of a callable that turns one IR item into a JSON-safe dict
ItemDumper = Callable[[T], dict[str, Any]]
# type of a callable that turns one JSON dict back into an IR item
ItemLoader = Callable[[dict[str, Any]], T]


def _default_dumper(item: Any) -> dict[str, Any]:
    """Best-effort dump for pydantic v2 models (``model_dump(mode="json")``)."""
    if hasattr(item, "model_dump"):
        return item.model_dump(mode="json")
    if isinstance(item, dict):
        return item
    raise TypeError(
        f"cannot dump item of type {type(item)!r} — pass an explicit item_dumper"
    )


def _versions_dir(artifact_dir: Path) -> Path:
    return artifact_dir / "versions"


def _index_path(artifact_dir: Path) -> Path:
    return _versions_dir(artifact_dir) / "index.json"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def list_versions(artifact_dir: Path) -> list[ArtifactVersion]:
    """List saved versions for an artifact directory (oldest first), or ``[]``
    if no version history exists yet."""
    idx = _index_path(artifact_dir)
    if not idx.exists():
        return []
    try:
        raw = json.loads(idx.read_text(encoding="utf-8"))
        return [ArtifactVersion.model_validate(v) for v in raw]
    except Exception:
        return []


def snapshot_version(
    artifact_dir: Path,
    items: list[T],
    *,
    label: str,
    kind: str,
    grade: str = "",
    item_dumper: ItemDumper = _default_dumper,
) -> list[ArtifactVersion]:
    """Write an IR snapshot, append it to the index, and return full history.

    ``items`` is any list of IR objects (SlideIR for ppt, DocIR/pages for
    docx, SheetLayout list for xlsx, ...); each is turned into a JSON-safe
    dict via ``item_dumper`` (defaults to ``model_dump(mode="json")`` for
    pydantic models). The on-disk filename/field layout matches
    ppt_engine's existing ``DeckVersion``/``index.json`` format exactly.
    """
    vdir = _versions_dir(artifact_dir)
    vdir.mkdir(parents=True, exist_ok=True)
    existing = list_versions(artifact_dir)
    index = len(existing)
    version_id = f"v{index:03d}"
    snap_path = vdir / f"{version_id}.slideir.json"
    snap_path.write_text(
        json.dumps([item_dumper(it) for it in items], ensure_ascii=False, indent=2),
        encoding="utf-8")
    entry = ArtifactVersion(
        version_id=version_id, index=index, label=label[:120],
        kind=kind if kind in ("generate", "patch", "restore") else "patch",
        created_at=_now_iso(), slide_count=len(items), grade=grade,
        slideir_path=str(snap_path).replace("\\", "/"))
    history = existing + [entry]
    _index_path(artifact_dir).write_text(
        json.dumps([v.model_dump(mode="json") for v in history], ensure_ascii=False, indent=2),
        encoding="utf-8")
    return history


def load_version_items(
    artifact_dir: Path,
    version_id: str,
    *,
    item_loader: ItemLoader,
) -> list[T]:
    """Load the IR item list from a saved snapshot.

    ``item_loader`` turns each raw JSON dict back into the caller's IR type
    (e.g. ``SlideIR.model_validate``). Mirrors ppt_engine's
    ``load_version_slides`` fallback behaviour: prefer the deterministic
    filename under ``artifact_dir`` (so rollback survives a relocated/copied
    workspace), fall back to the recorded absolute path.
    """
    for v in list_versions(artifact_dir):
        if v.version_id == version_id:
            path = artifact_dir / "versions" / f"{version_id}.slideir.json"
            if not path.exists():
                recorded = Path(v.slideir_path)
                if not recorded.exists():
                    raise FileNotFoundError(f"snapshot for {version_id} is missing")
                path = recorded
            raw = json.loads(path.read_text(encoding="utf-8"))
            return [item_loader(d) for d in raw]
    raise KeyError(f"version {version_id} not found in {artifact_dir}")


__all__ = [
    "ItemDumper",
    "ItemLoader",
    "list_versions",
    "snapshot_version",
    "load_version_items",
]
