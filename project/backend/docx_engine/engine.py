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

Phase 1.5 (LibreOffice preview) and Phase 4 (stable addressing/patch) are
still NOT wired in here.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from artifact_engine_shared.schema_base import ValidationReport

from .autorepair import docx_repair_loop
from .builder import build_doc_spec
from .registry import get_theme_registry
from .renderer import render_docx
from .schema import DocDesignSpec, DocIR, DocResult, DocTheme
from .templates.engine import build_doc_ir
from .validator import DocxValidator


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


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

    validation: Optional[ValidationReport] = None
    repair_rounds = 0
    if run_quality_gate:
        log, validation, repair_rounds = _finalize_document(
            doc_ir, theme, out_path, workspace_root=workspace_root,
            max_repair_rounds=max_repair_rounds)
    else:
        log = render_docx(doc_ir, theme, out_path, workspace_root=workspace_root)

    element_count = len(doc_ir.all_elements())
    result = DocResult(
        artifact_id=str(uuid.uuid4()),
        doc_id=spec.doc_id or doc_ir.doc_id,
        title=spec.title,
        theme_id=theme.theme_id,
        docx_path=str(out_path),
        section_count=len(doc_ir.sections),
        element_count=element_count,
        generation_log=log,
        created_at=_now_iso(),
        validation=validation,
        repair_rounds=repair_rounds,
    )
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
