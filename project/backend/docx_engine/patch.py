"""Targeted CanvasPage patches for documents created by this engine."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .engine import generate_document
from .schema import DocDesignSpec, PageDesign


_SECTION_ID = re.compile(r"^sec(\d+)(?:[.:].*)?$")
_CANVAS_FIELDS = {
    "variant", "template_id", "background_image_path", "background_fit",
    "gradient_strength", "overlay_opacity", "accent_opacity", "line_weight_pt",
    "border_weight_pt",
}
_DEFAULT_TEMPLATE = {
    "cover-page": ("cover", "cover-editorial"),
    "chapter-opener": ("chapter", "chapter-brief"),
    "closing-summary": ("closing", "closing-impact"),
}


def _resolve_document(workspace_root: Path, document_path: str) -> Path:
    candidate = (workspace_root / document_path).resolve()
    try:
        candidate.relative_to(workspace_root)
    except ValueError as exc:
        raise ValueError("document_path must stay inside the current workspace") from exc
    if candidate.suffix.lower() != ".docx" or not candidate.is_file():
        raise FileNotFoundError(f"Document not found: {document_path}")
    return candidate


def _section_index(target: str, count: int) -> int:
    match = _SECTION_ID.match((target or "").strip())
    if not match:
        raise ValueError("target must be a generated section id such as sec0 or sec2.page-design-1")
    index = int(match.group(1))
    if not 0 <= index < count:
        raise IndexError(f"target section index {index} out of range")
    return index


def _default_canvas(template_id: str) -> PageDesign:
    kind, template = _DEFAULT_TEMPLATE.get(template_id, ("cover", "cover-editorial"))
    return PageDesign(kind=kind, template_id=template)


def apply_document_patch(
    workspace_dir: str | Path,
    document_path: str,
    operations: list[dict[str, Any]],
) -> Any:
    """Patch CanvasPage tokens without altering body content.

    The DOCX itself is regenerated from its persisted DocSpec, but each
    operation is constrained to the CanvasPage of one stable ``secN`` target.
    This retains all document text, tables, charts and section ordering.
    """
    root = Path(workspace_dir).resolve()
    docx_path = _resolve_document(root, document_path)
    spec_path = docx_path.with_suffix(".docspec.json")
    if not spec_path.is_file():
        raise FileNotFoundError("DocSpec sidecar not found; patch_document only works on generated documents")
    spec = DocDesignSpec.model_validate(json.loads(spec_path.read_text(encoding="utf-8")))
    if not operations:
        raise ValueError("operations is required")

    changed = 0
    for raw in operations:
        if not isinstance(raw, dict):
            raise ValueError("Each patch operation must be an object")
        op = str(raw.get("op") or "")
        index = _section_index(str(raw.get("target") or ""), len(spec.sections))
        section = spec.sections[index]
        if section.template_id not in _DEFAULT_TEMPLATE:
            raise ValueError("Target is not a CanvasPage section")

        if op == "reset_canvas_design":
            section.content.canvas = _default_canvas(section.template_id)
            changed += 1
            continue

        if op not in ("set_canvas_style", "set_canvas_background"):
            raise ValueError(f"Unsupported document patch operation: {op}")
        changes = raw.get("changes") if isinstance(raw.get("changes"), dict) else {}
        if op == "set_canvas_background" and raw.get("value"):
            changes = {**changes, "background_image_path": str(raw["value"])}
        safe_changes = {key: value for key, value in changes.items() if key in _CANVAS_FIELDS}
        if not safe_changes:
            raise ValueError("Canvas patch contained no supported changes")
        current = section.content.canvas or _default_canvas(section.template_id)
        kind, default_template = _DEFAULT_TEMPLATE[section.template_id]
        payload = current.model_dump()
        payload.update(safe_changes)
        payload["kind"] = kind
        if not payload.get("template_id"):
            payload["template_id"] = default_template
        section.content.canvas = PageDesign.model_validate(payload)
        changed += 1

    if not changed:
        raise ValueError("No CanvasPage changes were applied")
    return generate_document(
        spec,
        docx_path,
        workspace_root=str(root),
        run_quality_gate=True,
        version_kind="patch",
        version_label=f"CanvasPage patch: {changed} operation(s)",
    )
