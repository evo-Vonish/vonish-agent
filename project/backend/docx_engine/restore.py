"""Restore a generated DOCX from a named DocSpec snapshot."""
from __future__ import annotations

from pathlib import Path

from .engine import generate_document
from .patch import _resolve_document
from .versions import load_document_version


def restore_document_version(workspace_dir: str | Path, document_path: str, version_id: str):
    root = Path(workspace_dir).resolve()
    docx_path = _resolve_document(root, document_path)
    spec = load_document_version(docx_path, version_id)
    return generate_document(
        spec,
        docx_path,
        workspace_root=str(root),
        run_quality_gate=True,
        version_kind="restore",
        version_label=f"Restored from {version_id}",
    )
