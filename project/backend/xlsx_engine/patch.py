"""Cell-addressed patch protocol for generated workbooks (Phase 4).

Unlike ppt (whose patches mutate a SlideIR json and re-render), an openpyxl
workbook IS an editable structured representation — so a spreadsheet patch is
"copy the file, open the copy, apply ops, save, atomically replace". The
original file is never modified in place; a crash mid-patch leaves it intact.

Addressing is ``sheet`` + ``target`` (``"C5"`` or ``"C5:C20"``) — naturally
stable, human-readable, and identical to the coordinates the read parser and
the validator already speak. No synthetic element ids.

The two structural op families (``insert_row``/``delete_row`` and the column
twins) are the Phase-4 landmine: openpyxl moves cell values only, so after the
op this module replays Excel's reference fixing across formulas / merges /
conditional formats / chart refs+anchors / defined names via
:mod:`.ref_shift` (see that module's docstring for the verified breakage
matrix).

After every patch the caller re-runs the full quality gate
(``xlsx_repair_loop``) — a patch can introduce a circular reference or an
incompatible function just as easily as a fresh generate, and a
``deliverable=false`` report must reach the agent, not vanish.
"""
from __future__ import annotations

import os
import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from artifact_engine_shared.schema_base import SCHEMA_VERSION, ValidationReport

from .ref_shift import ShiftReport, ShiftSpec, shift_workbook_references

PatchOp = Literal[
    "set_value", "set_formula", "set_number_format", "set_style_role",
    "insert_row", "delete_row", "insert_column", "delete_column",
    "merge_cells", "unmerge_cells", "delete_range",
    "add_conditional_format", "update_chart",
]

_STRUCTURAL: dict[str, tuple[str, str]] = {
    "insert_row": ("insert", "row"),
    "delete_row": ("delete", "row"),
    "insert_column": ("insert", "col"),
    "delete_column": ("delete", "col"),
}

_STYLE_ROLES = {"header", "data", "alt_row", "subtotal", "title", "source_note"}


class SpreadsheetPatchOperation(BaseModel):
    op: PatchOp
    sheet: str
    target: str = ""                 # "C5" / "C5:C20"; unused for structural ops
    value: Optional[Any] = None
    formula: Optional[str] = None
    changes: dict[str, Any] = Field(default_factory=dict)


class SpreadsheetPatch(BaseModel):
    protocol_version: str = SCHEMA_VERSION
    patch_id: str = ""
    workbook_id: str = ""
    operations: list[SpreadsheetPatchOperation] = Field(default_factory=list)
    reasoning: str = ""


@dataclass
class PatchOpResult:
    index: int
    op: str
    sheet: str
    target: str
    applied: bool
    error: str = ""


@dataclass
class SpreadsheetPatchResult:
    xlsx_path: str
    patch_id: str
    applied_count: int = 0
    skipped_count: int = 0
    op_results: list[PatchOpResult] = field(default_factory=list)
    shift_report: ShiftReport = field(default_factory=ShiftReport)
    validation: Optional[ValidationReport] = None
    repair_rounds: int = 0


# ---------------------------------------------------------------------------
# per-op handlers (each raises on failure; the apply loop catches per-op)
# ---------------------------------------------------------------------------
def _cells_in(ws, target: str):
    """Yield cells for a single-cell or range target."""
    area = ws[target]
    if hasattr(area, "value"):  # single Cell
        yield area
        return
    for row in area:
        for cell in row:
            yield cell


def _op_set_value(wb, ws, op, _report):
    if op.value is None and not op.changes:
        raise ValueError("set_value needs `value`")
    for cell in _cells_in(ws, op.target):
        cell.value = op.value


def _op_set_formula(wb, ws, op, _report):
    formula = op.formula if op.formula is not None else op.value
    if not isinstance(formula, str) or not formula.strip():
        raise ValueError("set_formula needs a non-empty `formula` string")
    formula = formula.strip()
    if not formula.startswith("="):
        formula = "=" + formula
    cells = list(_cells_in(ws, op.target))
    # Range targets get Excel's fill-down/right semantics: the formula is
    # anchored at the range's first cell and relative refs translate per cell.
    from openpyxl.formula.translate import Translator
    origin = cells[0].coordinate
    for cell in cells:
        if cell.coordinate == origin:
            cell.value = formula
        else:
            cell.value = Translator(formula, origin=origin).translate_formula(cell.coordinate)


def _op_set_number_format(wb, ws, op, _report):
    fmt = op.changes.get("number_format") or op.value
    if not isinstance(fmt, str) or not fmt:
        raise ValueError("set_number_format needs changes.number_format (or `value`) as a string")
    for cell in _cells_in(ws, op.target):
        cell.number_format = fmt


def _op_set_style_role(wb, ws, op, _report):
    role = (op.changes.get("role") or op.value or "").strip()
    if role not in _STYLE_ROLES:
        raise ValueError(f"set_style_role role must be one of {sorted(_STYLE_ROLES)}")
    # Reuse the renderer's role styling so patched cells match generated ones.
    # The original theme_id isn't persisted inside the .xlsx, so the caller may
    # pass changes.theme_id; otherwise the default theme's tokens are used
    # (documented in the tool schema — exact colours may differ from the
    # original theme).
    from .renderer import XlsxRenderer
    from .schema import CellSpec
    from .themes import get_theme
    theme = get_theme(op.changes.get("theme_id"))
    renderer = XlsxRenderer()
    for cell in _cells_in(ws, op.target):
        spec = CellSpec(ref=cell.coordinate, style_role=role)
        renderer._apply_style(cell, spec, theme)


def _op_merge(wb, ws, op, _report):
    if ":" not in op.target:
        raise ValueError("merge_cells target must be a range like 'B2:D2'")
    ws.merge_cells(op.target)


def _op_unmerge(wb, ws, op, _report):
    ws.unmerge_cells(op.target)


def _op_delete_range(wb, ws, op, _report):
    for cell in _cells_in(ws, op.target):
        cell.value = None


def _op_add_conditional_format(wb, ws, op, _report):
    from .conditional_format_lib import CF_BUILDERS, apply_conditional_format
    from .schema import ConditionalFormatRule
    from .themes import get_theme
    kind = op.changes.get("kind", "")
    if kind not in CF_BUILDERS:
        raise ValueError(f"add_conditional_format kind must be one of {sorted(CF_BUILDERS)}")
    rule = ConditionalFormatRule(
        range=op.target, kind=kind, params=op.changes.get("params") or {})
    apply_conditional_format(ws, rule, get_theme(op.changes.get("theme_id")))


def _op_update_chart(wb, ws, op, _report):
    charts = list(getattr(ws, "_charts", []))
    if not charts:
        raise ValueError(f"sheet {ws.title!r} has no charts")
    idx = int(op.changes.get("index", 0))
    if not (0 <= idx < len(charts)):
        raise ValueError(f"chart index {idx} out of range (sheet has {len(charts)})")
    chart = charts[idx]
    changed = False
    title = op.changes.get("title")
    if isinstance(title, str) and title:
        chart.title = title
        changed = True
    if not changed:
        raise ValueError("update_chart supports changes.title (chart data moves "
                         "automatically when rows/columns are inserted or deleted)")


_HANDLERS = {
    "set_value": _op_set_value,
    "set_formula": _op_set_formula,
    "set_number_format": _op_set_number_format,
    "set_style_role": _op_set_style_role,
    "merge_cells": _op_merge,
    "unmerge_cells": _op_unmerge,
    "delete_range": _op_delete_range,
    "add_conditional_format": _op_add_conditional_format,
    "update_chart": _op_update_chart,
}


def _apply_structural(wb, ws, op, report: ShiftReport):
    kind, axis = _STRUCTURAL[op.op]
    at = op.changes.get("at")
    if at is None and op.target:
        # allow target="4" (row ops) / target="C" (column ops) as the position
        t = op.target.strip().strip("$")
        if axis == "row" and t.isdigit():
            at = int(t)
        elif axis == "col" and t.isalpha():
            from openpyxl.utils import column_index_from_string
            at = column_index_from_string(t.upper())
    if at is None:
        raise ValueError(f"{op.op} needs changes.at (1-based index)")
    at = int(at)
    count = int(op.changes.get("count", 1))
    if at < 1 or count < 1:
        raise ValueError(f"{op.op} requires at>=1 and count>=1")
    if axis == "row":
        (ws.insert_rows if kind == "insert" else ws.delete_rows)(at, count)
    else:
        (ws.insert_cols if kind == "insert" else ws.delete_cols)(at, count)
    shift_workbook_references(
        wb, ShiftSpec(sheet=ws.title, kind=kind, axis=axis, at=at, count=count), report)


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------
def apply_spreadsheet_patch(
    xlsx_path: str,
    patch: SpreadsheetPatch,
    *,
    run_quality_gate: bool = True,
    max_repair_rounds: int = 3,
) -> SpreadsheetPatchResult:
    """Apply ``patch`` to the workbook file at ``xlsx_path``.

    Works on a temp copy and atomically replaces the original only after a
    successful save — the original is never at risk. Individual failed ops are
    recorded on ``op_results`` (applied=False + error) without aborting the
    rest, matching the shared patch-dispatch philosophy; a patch where EVERY
    op failed leaves the file untouched.

    When ``run_quality_gate`` is True (default) the patched file goes straight
    back through ``xlsx_repair_loop`` — check ``result.validation.deliverable``
    before presenting the workbook as done.
    """
    from openpyxl import load_workbook

    src = Path(xlsx_path)
    if not src.exists():
        raise FileNotFoundError(f"workbook not found: {xlsx_path}")
    if not patch.patch_id:
        patch = patch.model_copy(update={"patch_id": f"patch_{uuid.uuid4().hex[:10]}"})

    result = SpreadsheetPatchResult(xlsx_path=str(src), patch_id=patch.patch_id)
    tmp = src.with_name(src.stem + f".{patch.patch_id}.tmp.xlsx")
    shutil.copy2(src, tmp)
    try:
        wb = load_workbook(str(tmp))
        for i, op in enumerate(patch.operations):
            try:
                if op.sheet not in wb.sheetnames:
                    raise ValueError(f"sheet {op.sheet!r} not found "
                                     f"(sheets: {wb.sheetnames})")
                ws = wb[op.sheet]
                if op.op in _STRUCTURAL:
                    _apply_structural(wb, ws, op, result.shift_report)
                else:
                    handler = _HANDLERS.get(op.op)
                    if handler is None:
                        raise ValueError(f"unknown op {op.op!r}")
                    handler(wb, ws, op, result.shift_report)
                result.op_results.append(PatchOpResult(
                    index=i, op=op.op, sheet=op.sheet, target=op.target, applied=True))
                result.applied_count += 1
            except Exception as exc:
                result.op_results.append(PatchOpResult(
                    index=i, op=op.op, sheet=op.sheet, target=op.target,
                    applied=False, error=str(exc)[:300]))
                result.skipped_count += 1
        if result.applied_count == 0:
            # nothing applied -> leave the original byte-identical
            return result
        wb.save(str(tmp))
        os.replace(str(tmp), str(src))
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass

    if run_quality_gate:
        from .autorepair import xlsx_repair_loop
        report, rounds = xlsx_repair_loop(str(src), plan=None, max_rounds=max_repair_rounds)
        result.validation = report
        result.repair_rounds = rounds
    return result


__all__ = [
    "PatchOp",
    "SpreadsheetPatchOperation",
    "SpreadsheetPatch",
    "PatchOpResult",
    "SpreadsheetPatchResult",
    "apply_spreadsheet_patch",
]
