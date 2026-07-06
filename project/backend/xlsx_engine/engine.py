"""XLSX engine orchestration entry point.

Phase 1 scope was ``WorkbookPlan -> build_workbook_layout -> render_workbook
-> .xlsx path`` with no quality gate. Phase 2 adds ``_finalize_workbook``:

    WorkbookPlan -> build_workbook_layout -> render_workbook
      -> repair_loop(validate -> AUTO-fix -> re-validate, <=3 rounds)
      -> WorkbookGenerationResult{..., validation: ValidationReport}

mirroring ppt_engine's ``_finalize_deck`` shape (validate+repair happens
after the first render, in place on the saved .xlsx file, then the report is
attached to the result — see engine.py's docstring in ppt_engine for the
prose version of this contract). ``generate_workbook`` defaults the quality
gate ON (``run_quality_gate=True``); callers that explicitly want the old
Phase-1 "just render, don't validate" behaviour (e.g. internal previews, or
a future patch_spreadsheet call that wants to defer validation) can pass
``run_quality_gate=False`` and get a ``validation=None`` result, same as
before this file existed.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Optional

from artifact_engine_shared.schema_base import ValidationReport

from .autorepair import xlsx_repair_loop
from .builder import build_workbook_layout
from .renderer import render_workbook
from .schema import WorkbookLayout, WorkbookPlan
from .validator import XlsxValidator


@dataclass
class WorkbookGenerationResult:
    workbook_id: str
    xlsx_path: str
    plan: WorkbookPlan
    layout: WorkbookLayout
    sheet_count: int
    validation: Optional[ValidationReport] = None
    repair_rounds: int = 0


def _finalize_workbook(
    plan: WorkbookPlan,
    layout: WorkbookLayout,
    xlsx_path: str,
    *,
    max_repair_rounds: int = 3,
) -> tuple[Optional[ValidationReport], int]:
    """Validate + auto-repair the just-rendered .xlsx file in place.

    Unlike ppt_engine (which mutates an in-memory SlideIR and renders once at
    the very end), xlsx's mutable state during repair IS the saved file
    itself — ``xlsx_repair_loop`` re-opens/edits/re-saves ``xlsx_path``
    directly for each AUTO fix round (see autorepair.py docstring). After the
    loop settles, ``xlsx_path`` on disk reflects every AUTO fix that was
    applied; ``layout``/``plan`` in memory are NOT re-synced from those
    mechanical edits (they were style/format nudges only, not structural
    changes the IR needs to reflect) — this matches the design spec's
    "renderer stays dumb, validator/autorepair own the OOXML file" split.
    """
    report, rounds = xlsx_repair_loop(xlsx_path, plan=plan, max_rounds=max_repair_rounds)
    return report, rounds


def generate_workbook(
    plan: WorkbookPlan,
    out_path: str,
    *,
    run_quality_gate: bool = True,
    max_repair_rounds: int = 3,
) -> WorkbookGenerationResult:
    """Build + render a WorkbookPlan to a .xlsx file on disk.

    When ``run_quality_gate`` is True (default), the result also carries a
    populated ``validation: ValidationReport`` — callers MUST check
    ``result.validation.deliverable`` before presenting the workbook as a
    finished deliverable (see prompt_blocks rule in the design spec: a
    ``deliverable=false`` report must never be silently handed to the user
    as "done"). Pass ``run_quality_gate=False`` to skip validation entirely
    (``result.validation`` stays ``None``) for callers that don't need a
    gated result (e.g. quick internal previews).
    """
    if not plan.workbook_id:
        plan = plan.model_copy(update={"workbook_id": f"wb_{uuid.uuid4().hex[:12]}"})

    layout = build_workbook_layout(plan)
    xlsx_path = render_workbook(layout, out_path)

    validation: Optional[ValidationReport] = None
    repair_rounds = 0
    if run_quality_gate:
        validation, repair_rounds = _finalize_workbook(
            plan, layout, xlsx_path, max_repair_rounds=max_repair_rounds)

    return WorkbookGenerationResult(
        workbook_id=plan.workbook_id,
        xlsx_path=xlsx_path,
        plan=plan,
        layout=layout,
        sheet_count=len(layout.sheets),
        validation=validation,
        repair_rounds=repair_rounds,
    )


def validate_existing_workbook(xlsx_path: str, plan: Optional[WorkbookPlan] = None
                                ) -> ValidationReport:
    """Run the validator standalone against an already-rendered .xlsx file,
    without any render/repair step. Useful for Phase 3/4 (patch_spreadsheet
    re-validation, review_formulas) once those land — exposed now so those
    phases don't need to reach into ``validator.py`` internals directly."""
    return XlsxValidator().validate(xlsx_path, plan=plan)
