"""XLSX auto-repair — AUTO-only, mechanical, unambiguous fixes.

Wraps ``artifact_engine_shared.autorepair_base.repair_loop`` (validate ->
apply AUTO fixes -> re-validate, <=3 rounds, same control flow ppt_engine
uses). The fix list here is deliberately SHORT, per the design spec: formula
correctness issues (FORMULA_ERROR_VALUE / CIRCULAR_REFERENCE /
INCOMPATIBLE_FUNCTION / HARDCODED_SHOULD_BE_FORMULA / MERGE_BREAKS_FORMULA_REF)
are ``fix_strategy=AGENT`` in the validator and are never touched here —
"auto-repairing" a formula bug by guessing is how you turn a visible bug into
a silent one (e.g. wrapping in IFERROR masks a real business-logic error).

Everything this module fixes operates directly on the **openpyxl Workbook
object** re-opened from the just-rendered .xlsx (not on ``WorkbookLayout``),
because the issues it fixes (number format, gridlines, header style
consistency, column width, stray unmerge) are presentation-layer facts that
live in the OOXML itself and are cheapest to patch in place before a
re-validate + re-save, mirroring how ``_finalize_workbook`` will call this
(open -> repair -> save -> re-validate).
"""
from __future__ import annotations

from typing import Optional

from openpyxl import load_workbook

from artifact_engine_shared.autorepair_base import repair_loop
from artifact_engine_shared.schema_base import FixStrategy, ValidationReport

from .schema import WorkbookPlan
from .validator import XlsxValidator

__all__ = ["apply_auto_fixes", "xlsx_repair_loop"]


def apply_auto_fixes(wb_path: str, report: ValidationReport, theme_id: str = "minimal") -> int:
    """Mutate the .xlsx file at ``wb_path`` in place, resolving every
    ``fix_strategy == AUTO`` issue in ``report``. Returns the count actually
    applied. Opens/saves the workbook exactly once regardless of how many
    AUTO issues are present in this round. ``theme_id`` is accepted for
    interface symmetry with ``xlsx_repair_loop``/possible future AUTO
    actions that need theme tokens, but no current fix action reads it —
    see the note below on style actions being enforced at render time
    instead."""
    auto_issues = [i for i in report.issues if i.fix_strategy == FixStrategy.AUTO]
    if not auto_issues:
        return 0

    try:
        wb = load_workbook(wb_path, data_only=False)
    except Exception:
        return 0

    fixed = 0

    for issue in auto_issues:
        action = issue.suggested_fix.action if issue.suggested_fix else ""
        params = issue.suggested_fix.parameters if issue.suggested_fix else {}
        sheet_name = params.get("sheet") or issue.slide_id
        ws = wb[sheet_name] if sheet_name in wb.sheetnames else None

        try:
            if action == "coerce_text_number_to_numeric" and ws is not None:
                if _fix_text_number(ws, params.get("cell", "")):
                    issue.auto_fixed = True
                    fixed += 1

            elif action == "unmerge_in_data_range" and ws is not None:
                rng = params.get("range", "")
                if rng and _fix_unmerge(ws, rng):
                    issue.auto_fixed = True
                    fixed += 1

            elif action == "fix_number_format" and ws is not None:
                # COLUMN_WIDTH_ANOMALY reuses this action name (see
                # validator.py's placeholder note) — clamp to a sane range
                # rather than actually touching number_format.
                col = params.get("column", "")
                if col and _fix_column_width(ws, col):
                    issue.auto_fixed = True
                    fixed += 1
        except Exception:
            continue

    # Note on the design-spec's other listed AUTO actions
    # (hide_gridlines / apply_header_style / apply_alt_row_style /
    # shift_content_to_start_cell): these are already unconditionally
    # enforced by ``renderer.py`` at render time (every sheet gets
    # gridlines-hidden + header/alt-row styling from the active theme, and
    # ``build_sheet_layout`` always starts content at ``start_cell``), so
    # there is no post-render drift for the validator to catch or this loop
    # to correct — they're "auto-fixed" by construction, not by a repair
    # pass. Nothing further to do here for those.

    if fixed:
        try:
            wb.save(wb_path)
        except Exception:
            return 0
    return fixed


def _fix_text_number(ws, cell_ref: str) -> bool:
    if not cell_ref:
        return False
    cell = ws[cell_ref]
    v = cell.value
    if not isinstance(v, str):
        return False
    raw = v.strip().replace(",", "")
    is_percent = raw.endswith("%")
    if is_percent:
        raw = raw[:-1]
    try:
        num = float(raw)
    except ValueError:
        return False
    cell.value = (num / 100.0) if is_percent else num
    return True


def _fix_unmerge(ws, range_ref: str) -> bool:
    try:
        ws.unmerge_cells(range_ref)
        return True
    except Exception:
        return False


def _fix_column_width(ws, col_letter: str, *, min_w: float = 6.0, max_w: float = 60.0) -> bool:
    dim = ws.column_dimensions.get(col_letter)
    if dim is None or dim.width is None:
        return False
    new_w = max(min_w, min(max_w, dim.width))
    if new_w == dim.width:
        return False
    dim.width = new_w
    return True


def xlsx_repair_loop(
    wb_path: str,
    plan: Optional[WorkbookPlan] = None,
    *,
    max_rounds: int = 3,
) -> tuple[ValidationReport, int]:
    """Validate + auto-fix the .xlsx file at ``wb_path`` in place, up to
    ``max_rounds`` times. Thin wrapper around the shared ``repair_loop``
    control flow — ``validate``/``apply_fixes`` close over ``wb_path`` so
    each round re-opens the just-saved file (the file itself IS the mutable
    state here, unlike ppt_engine where SlideIR objects are mutated
    in-memory and rendered once at the end)."""
    theme_id = plan.theme_id if plan else "minimal"

    def _validate() -> ValidationReport:
        return XlsxValidator().validate(wb_path, plan=plan)

    def _apply(report: ValidationReport) -> int:
        return apply_auto_fixes(wb_path, report, theme_id=theme_id)

    return repair_loop(validate=_validate, apply_fixes=_apply, max_rounds=max_rounds)
