"""Version snapshots for generated DOCX artifacts.

The source of truth remains DocSpec. Each snapshot additionally retains the
rendered DOCX and DocIR for inspection, while restoration always regenerates
the current document through the normal validation and CanvasPage pipeline.
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from .schema import DocDesignSpec


class DocumentVersion(BaseModel):
    version_id: str
    index: int
    label: str = ""
    kind: Literal["generate", "patch", "restore"] = "generate"
    created_at: str
    grade: str = ""
    docspec_path: str
    docir_path: str
    docx_path: str


def _versions_dir(docx_path: Path) -> Path:
    return docx_path.parent / f"{docx_path.stem}.versions"


def _index_path(docx_path: Path) -> Path:
    return _versions_dir(docx_path) / "index.json"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def list_document_versions(docx_path: str | Path) -> list[DocumentVersion]:
    index_path = _index_path(Path(docx_path))
    if not index_path.is_file():
        return []
    try:
        raw = json.loads(index_path.read_text(encoding="utf-8"))
        return [DocumentVersion.model_validate(item) for item in raw]
    except (OSError, ValueError, TypeError):
        return []


def snapshot_document_version(
    docx_path: str | Path,
    workspace_root: str | Path,
    *,
    label: str,
    kind: Literal["generate", "patch", "restore"],
    grade: str = "",
) -> list[DocumentVersion]:
    """Copy the generated artifact sidecars into a linear immutable snapshot."""
    output = Path(docx_path).resolve()
    root = Path(workspace_root).resolve()
    version_dir = _versions_dir(output)
    version_dir.mkdir(parents=True, exist_ok=True)
    history = list_document_versions(output)
    version_id = f"v{len(history):03d}"

    source_paths = {
        "docx": output,
        "docspec": output.with_suffix(".docspec.json"),
        "docir": output.with_suffix(".docir.json"),
    }
    snapshot_paths: dict[str, Path] = {}
    for label_name, source in source_paths.items():
        if not source.is_file():
            raise FileNotFoundError(f"Cannot snapshot missing generated file: {source.name}")
        suffix = ".docx" if label_name == "docx" else f".{label_name}.json"
        destination = version_dir / f"{version_id}{suffix}"
        shutil.copy2(source, destination)
        snapshot_paths[label_name] = destination

    def _relative(path: Path) -> str:
        try:
            return str(path.relative_to(root)).replace("\\", "/")
        except ValueError:
            return str(path).replace("\\", "/")

    entry = DocumentVersion(
        version_id=version_id,
        index=len(history),
        label=label[:120],
        kind=kind,
        created_at=_now_iso(),
        grade=grade,
        docspec_path=_relative(snapshot_paths["docspec"]),
        docir_path=_relative(snapshot_paths["docir"]),
        docx_path=_relative(snapshot_paths["docx"]),
    )
    history.append(entry)
    _index_path(output).write_text(
        json.dumps([item.model_dump() for item in history], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return history


def load_document_version(docx_path: str | Path, version_id: str) -> DocDesignSpec:
    output = Path(docx_path).resolve()
    version = next((item for item in list_document_versions(output) if item.version_id == version_id), None)
    if version is None:
        raise KeyError(f"Version '{version_id}' not found")
    source = _versions_dir(output) / f"{version_id}.docspec.json"
    if not source.is_file():
        source = Path(version.docspec_path)
    if not source.is_file():
        raise FileNotFoundError(f"Snapshot for version '{version_id}' is missing")
    return DocDesignSpec.model_validate(json.loads(source.read_text(encoding="utf-8")))
