"""Engine entry point.

Phase 1 scope was ``DocDesignSpec -> build_doc_ir -> render_docx -> .docx
path`` with no quality gate. Phase 2 adds ``_finalize_document``:

    DocDesignSpec -> build_doc_ir
      -> repair_loop(validate -> AUTO-fix DocIR in place -> re-validate, <=3 rounds)
      -> render_docx (rendered ONCE, after repair settles — unlike xlsx_engine
         which repairs the already-saved file, docx mutates the in-memory IR
         first and only writes the .docx once at the end, mirroring
         ppt_engine's "mutate SlideIR, render once" shape)
      -> DocResult{..., validation: ValidationReport}

``generate_document`` defaults the quality gate ON (``run_quality_gate=True``).
Callers that explicitly want the old Phase-1 "just render, don't validate"
behaviour (e.g. quick internal previews) can pass ``run_quality_gate=False``
and get ``result.validation is None``, same as before this file existed.

CanvasPage preview rendering and targeted document patching are wired through
``preview.py`` / ``patch.py``. Body content remains flowing Word content;
patches are limited to stable CanvasPage design tokens.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from artifact_engine_shared.schema_base import (
    ArtifactPreview,
    FixStrategy,
    PageMeta,
    Severity,
    ValidationReport,
    ValidatorIssue,
)

from .autorepair import docx_repair_loop
from .builder import build_doc_spec
from .registry import get_theme_registry
from .renderer import render_docx
from .schema import DocDesignSpec, DocIR, DocResult, DocTheme, ElementRole
from .templates.engine import build_doc_ir
from .validator import DocxIssueType, DocxValidator


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _relative(path: Path, root: Path) -> str:
    try:
        return str(path.resolve().relative_to(root.resolve())).replace("\\", "/")
    except ValueError:
        return str(path.resolve()).replace("\\", "/")


def _section_title(section) -> str:
    for element in section.elements:
        if element.role in (ElementRole.TITLE, ElementRole.H1) and element.text.strip():
            return element.text.strip()[:100]
    return ""


def _preview_document(
    out_path: Path,
    doc_ir: DocIR,
    workspace_root: Path,
    report: Optional[ValidationReport],
    log: list[str],
) -> tuple[list[ArtifactPreview], list[PageMeta], dict[str, Any]]:
    from .preview import render_docx_previews

    preview_dir = out_path.parent / f"{out_path.stem}.previews"
    outcome = render_docx_previews(out_path, preview_dir)
    visual_qa: dict[str, Any] = {
        "available": outcome.available,
        "renderer": outcome.renderer,
        "reason": outcome.reason,
        "pages": [],
    }
    if not outcome.available:
        log.append(f"visual QA unavailable: {outcome.reason}")
        return [], [], visual_qa

    previews: list[ArtifactPreview] = []
    pages_meta: list[PageMeta] = []
    for page in outcome.pages:
        rel = _relative(page.path, workspace_root)
        title = _section_title(doc_ir.sections[page.index]) if page.index < len(doc_ir.sections) else ""
        page_id = f"page-{page.index + 1}"
        previews.append(ArtifactPreview(
            slide_id=page_id, slide_index=page.index, path=rel,
            width=page.width, height=page.height, title=title,
        ))
        pages_meta.append(PageMeta(
            page_id=page_id, page_index=page.index, layout_id="docx-page",
            title=title, preview=rel,
        ))
        page_info = {
            "page_id": page_id, "path": rel, "text_chars": page.text_chars,
            "blank": page.blank,
        }
        visual_qa["pages"].append(page_info)
        if page.blank and report is not None:
            issue = ValidatorIssue(
                id=f"docx-render-{page.index + 1}", type=DocxIssueType.RENDERED_PAGE_BLANK,
                severity=Severity.ERROR, slide_id=page_id, slide_index=page.index,
                message="Office-rendered document page is blank",
                fixable=False, fix_strategy=FixStrategy.AGENT,
            )
            report.issues.append(issue)
            report.summary.total_issues += 1
            report.summary.error_count += 1
            report.deliverable = False
            report.delivery_grade = "blocked"
            if issue.type not in report.blocking_issue_types:
                report.blocking_issue_types.append(issue.type)
    log.append(f"visual QA: rendered {len(outcome.pages)} page(s) with LibreOffice")
    return previews, pages_meta, visual_qa


def _finalize_document(
    doc_ir: DocIR,
    theme: DocTheme,
    out_path: Path,
    *,
    workspace_root: Optional[str],
    max_repair_rounds: int = 3,
) -> tuple[list[str], ValidationReport, int]:
    """Validate + auto-repair ``doc_ir`` in place, THEN render once.

    Returns ``(generation_log, validation_report, repair_rounds)``. Mirrors
    xlsx_engine's ``_finalize_workbook`` shape/naming, but the mutable state
    during repair is the in-memory ``DocIR`` (see module docstring) rather
    than a re-opened file — matching ppt_engine's repair shape instead.
    """
    report, rounds = docx_repair_loop(doc_ir, theme, max_rounds=max_repair_rounds)
    log = render_docx(doc_ir, theme, out_path, workspace_root=workspace_root)
    return log, report, rounds


def generate_document(
    spec: DocDesignSpec | dict[str, Any],
    out_path: str | Path,
    *,
    workspace_root: Optional[str] = None,
    run_quality_gate: bool = True,
    max_repair_rounds: int = 3,
    version_kind: str = "generate",
    version_label: str = "",
) -> DocResult:
    """DocDesignSpec (or loose dict) -> DocIR -> validate+repair -> .docx file.

    Accepts either a strict ``DocDesignSpec`` or a loose dict (in which case
    it is normalised via ``builder.build_doc_spec`` first, same tolerance
    model as ppt_engine). Returns a ``DocResult`` describing what was
    produced; ``generation_log`` carries any per-element degradations
    (missing images, failed chart renders) without raising.

    When ``run_quality_gate`` is True (default), ``result.validation`` is a
    populated ``ValidationReport`` — callers MUST check
    ``result.validation.deliverable`` before presenting the document as a
    finished deliverable (a ``deliverable=false`` report must never be
    silently handed to the user as "done"; see prompt_blocks rule in the
    design spec). Pass ``run_quality_gate=False`` to skip validation entirely
    (``result.validation`` stays ``None``).
    """
    if isinstance(spec, dict):
        spec = build_doc_spec(
            title=spec.get("title", ""),
            theme_id=spec.get("theme_id", "academic-report"),
            sections=spec.get("sections", []),
            doc_id=spec.get("doc_id", ""),
        )

    doc_ir: DocIR = build_doc_ir(spec)
    theme = get_theme_registry().get(spec.theme_id)
    out_path = Path(out_path)
    root = Path(workspace_root).resolve() if workspace_root else out_path.parent.resolve()
    doc_id = spec.doc_id or f"doc-{uuid.uuid4().hex[:12]}"
    spec.doc_id = doc_id
    doc_ir.doc_id = doc_id

    validation: Optional[ValidationReport] = None
    repair_rounds = 0
    if run_quality_gate:
        log, validation, repair_rounds = _finalize_document(
            doc_ir, theme, out_path, workspace_root=workspace_root,
            max_repair_rounds=max_repair_rounds)
    else:
        log = render_docx(doc_ir, theme, out_path, workspace_root=workspace_root)

    previews, pages_meta, visual_qa = _preview_document(out_path, doc_ir, root, validation, log)

    spec_path = out_path.with_suffix(".docspec.json")
    ir_path = out_path.with_suffix(".docir.json")
    manifest_path = out_path.with_suffix(".manifest.json")
    spec_path.write_text(spec.model_dump_json(indent=2), encoding="utf-8")
    ir_path.write_text(doc_ir.model_dump_json(indent=2), encoding="utf-8")

    element_count = len(doc_ir.all_elements())
    result = DocResult(
        artifact_id=doc_id,
        doc_id=doc_id,
        title=spec.title,
        theme_id=theme.theme_id,
        docx_path=_relative(out_path, root),
        doc_spec_path=_relative(spec_path, root),
        doc_ir_path=_relative(ir_path, root),
        manifest_path=_relative(manifest_path, root),
        previews=previews,
        pages_meta=pages_meta,
        visual_qa=visual_qa,
        section_count=len(doc_ir.sections),
        element_count=element_count,
        generation_log=log,
        created_at=_now_iso(),
        validation=validation,
        repair_rounds=repair_rounds,
    )
    manifest_path.write_text(result.model_dump_json(indent=2), encoding="utf-8")
    # This is advisory: it makes quality guidance immediately available to the
    # agent, but does not alter validation/deliverability or re-render the file.
    from .review import review_document

    review = review_document(root, result.docx_path)
    result.design_review = review.model_dump()
    from .versions import snapshot_document_version

    safe_kind = version_kind if version_kind in {"generate", "patch", "restore"} else "patch"
    history = snapshot_document_version(
        out_path,
        root,
        label=version_label or ("Generated document" if safe_kind == "generate" else safe_kind.title()),
        kind=safe_kind,
        grade=(validation.delivery_grade if validation is not None else ""),
    )
    result.versions = [item.model_dump() for item in history]
    manifest_path.write_text(result.model_dump_json(indent=2), encoding="utf-8")
    return result


def validate_document_ir(doc_ir: DocIR, theme: Optional[DocTheme] = None) -> ValidationReport:
    """Run the validator standalone against an in-memory ``DocIR``, without
    any render/repair step. Exposed for Phase 3/4 (patch_document
    re-validation, review_document) so those phases don't need to reach into
    ``validator.py`` internals directly."""
    return DocxValidator().validate(doc_ir, theme=theme)


def build_ir_only(spec: DocDesignSpec | dict[str, Any]) -> DocIR:
    """Expose the DocDesignSpec -> DocIR step alone (useful for tests/tools
    that want to inspect the IR without writing a file)."""
    if isinstance(spec, dict):
        spec = build_doc_spec(
            title=spec.get("title", ""),
            theme_id=spec.get("theme_id", "academic-report"),
            sections=spec.get("sections", []),
            doc_id=spec.get("doc_id", ""),
        )
    return build_doc_ir(spec)
