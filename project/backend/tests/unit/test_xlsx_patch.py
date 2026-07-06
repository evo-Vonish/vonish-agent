"""Unit tests for the XLSX engine's Phase-4 reference-shift + cell patch layer.

Exercises the two frozen contracts:

* ``xlsx_engine.ref_shift`` — the Phase-4 landmine: openpyxl's structural ops
  (``insert_rows``/``delete_rows``/…) move cell VALUES only, so this module
  replays Excel's reference fixing across the seven verified-broken surfaces
  (formulas / merges / conditional formats / chart refs + anchors / defined
  names). Tested at three levels: ``shift_cellpart`` (pure), ``shift_formula``
  (tokenizer-based, cross-sheet aware), and ``shift_workbook_references`` (the
  full seven-face integration).
* ``xlsx_engine.patch`` — ``apply_spreadsheet_patch``: copy-modify-atomic-
  replace, per-op isolation, structural ops that trigger the shift pass, and
  the post-patch quality gate.

Run from ``F:/Projects/VonishAgent/project/backend``::

    .venv/Scripts/python.exe -m pytest tests/unit/test_xlsx_patch.py -q

Console is cp932; nothing here prints non-ASCII (test data uses ASCII labels
and ASCII sheet names so the worksheet name equals the plan title without
character stripping).
"""
from __future__ import annotations

import glob
import os

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, OneCellAnchor
from openpyxl.drawing.xdr import XDRPositiveSize2D
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import PatternFill
from openpyxl.workbook.defined_name import DefinedName

from xlsx_engine.builder import build_workbook_layout, build_workbook_plan
from xlsx_engine.patch import (
    SpreadsheetPatch,
    SpreadsheetPatchOperation,
    apply_spreadsheet_patch,
)
from xlsx_engine.ref_shift import (
    REF_ERROR,
    ShiftReport,
    ShiftSpec,
    shift_cellpart,
    shift_formula,
    shift_workbook_references,
)
from xlsx_engine.renderer import render_workbook


def _op(**kw) -> SpreadsheetPatchOperation:
    return SpreadsheetPatchOperation(**kw)


def _patch(*ops: SpreadsheetPatchOperation) -> SpreadsheetPatch:
    return SpreadsheetPatch(operations=list(ops))


# ===========================================================================
# A. shift_cellpart — pure reference-shifting matrix
# ===========================================================================
class TestShiftCellpartRows:
    SPEC = ShiftSpec(sheet="S", kind="insert", axis="row", at=4, count=2)

    @pytest.mark.parametrize("ref, expected", [
        ("C3", "C3"),            # above the insert point -> untouched
        ("C5", "C7"),            # at/after -> +2
        ("$C$5", "$C$7"),        # absolute markers preserved
        ("C3:C5", "C3:C7"),      # range: only the endpoint past `at` moves
        ("A:B", "A:B"),          # whole-column ref immune to a row op
        ("5:10", "7:12"),        # whole-row ref both endpoints shift
    ])
    def test_insert_row_at4_count2(self, ref, expected):
        assert shift_cellpart(ref, self.SPEC) == expected


class TestShiftCellpartDeleteRows:
    SPEC = ShiftSpec(sheet="S", kind="delete", axis="row", at=3, count=2)

    def test_before_zone_untouched(self):
        assert shift_cellpart("B2", self.SPEC) == "B2"

    def test_inside_zone_becomes_ref_error(self):
        # single cell inside [3,4] is deleted outright -> None (renders #REF!)
        assert shift_cellpart("B4", self.SPEC) is None

    def test_range_clamped_when_end_past_zone(self):
        # B2:B6 -> zone [3,4] removed, B6 pulls back by 2 -> B2:B4
        assert shift_cellpart("B2:B6", self.SPEC) == "B2:B4"

    def test_range_entirely_inside_zone_deleted(self):
        assert shift_cellpart("B3:B4", self.SPEC) is None


class TestShiftCellpartColumns:
    SPEC = ShiftSpec(sheet="S", kind="insert", axis="col", at=3, count=1)

    @pytest.mark.parametrize("ref, expected", [
        ("D1", "E1"),            # col D (4) >= at(3) -> +1
        ("B1:D1", "B1:E1"),      # range: B stays, D -> E
        ("C:C", "D:D"),          # whole-column ref shifts under a col op
    ])
    def test_insert_col_at3(self, ref, expected):
        assert shift_cellpart(ref, self.SPEC) == expected


# ===========================================================================
# B. shift_formula — tokenizer-based, cross-sheet aware
# ===========================================================================
class TestShiftFormula:
    INS = ShiftSpec(sheet="Data", kind="insert", axis="row", at=4, count=2)

    def test_cross_sheet_prefix_offsets_on_other_sheet(self):
        # formula lives on Summary, refers to Data!C6; editing Data shifts it
        r = ShiftReport()
        out = shift_formula("=Data!C6+1", "Summary", self.INS, r)
        assert out == "=Data!C8+1"
        assert r.formulas_rewritten == 1

    def test_quoted_sheet_name_offsets(self):
        spec = ShiftSpec(sheet="My Sheet", kind="insert", axis="row", at=4, count=2)
        out = shift_formula("='My Sheet'!A5", "Summary", spec)
        assert out == "='My Sheet'!A7"

    def test_same_sheet_unprefixed_ref_offsets(self):
        # formula lives on Data (the edited sheet); an unprefixed C6 is Data!C6
        out = shift_formula("=C6+1", "Data", self.INS)
        assert out == "=C8+1"

    def test_other_sheet_unprefixed_ref_untouched(self):
        # formula lives on Summary; an unprefixed C6 means Summary!C6, NOT Data.
        # Editing Data must not touch it.
        out = shift_formula("=C6+1", "Summary", self.INS)
        assert out == "=C6+1"

    def test_deleted_cell_becomes_ref_error_and_counted(self):
        spec = ShiftSpec(sheet="Data", kind="delete", axis="row", at=3, count=2)
        r = ShiftReport()
        out = shift_formula("=Data!C4", "Summary", spec, r)
        assert REF_ERROR in out
        assert r.refs_broken == 1

    def test_unparsable_formula_returned_unchanged_and_recorded(self):
        # an unterminated string literal makes the openpyxl tokenizer raise;
        # the module must leave the text intact and log the location.
        r = ShiftReport()
        bad = '="unterminated'
        out = shift_formula(bad, "Data", self.INS, r, where="Data!A1")
        assert out == bad
        assert r.unparsable_formulas == ["Data!A1"]


# ===========================================================================
# C. shift_workbook_references — the full seven-face integration
# ===========================================================================
def _build_seven_face_workbook() -> Workbook:
    """A workbook that carries every one of the seven verified-broken surfaces
    on the ``Data`` sheet (plus a cross-sheet formula on ``Summary``), so a
    single ``insert_rows`` + ``shift_workbook_references`` pass has to fix all
    of them at once."""
    wb = Workbook()
    data = wb.active
    data.title = "Data"
    summ = wb.create_sheet("Summary")

    for i in range(3, 9):
        data[f"C{i}"] = i

    # (1a) same-sheet formula referencing a cell that will shift (C6, row >= 4)
    data["E6"] = "=C6*2"
    # (1b) cross-sheet formula on Summary referencing Data!C6
    summ["A1"] = "=Data!C6+1"
    # (2) merged range whose endpoints are past the insert point
    data.merge_cells("C5:D5")
    # (3) conditional format over C3:C8
    data.conditional_formatting.add(
        "C3:C8",
        CellIsRule(operator="greaterThan", formula=["4"],
                   fill=PatternFill(start_color="FFCCCC", end_color="FFCCCC",
                                    fill_type="solid")))
    # (4) chart: series ref over C3:C8 + an explicit object anchor low enough
    #     to be pushed down by an insert above it.
    chart = BarChart()
    chart.add_data(Reference(data, min_col=3, min_row=3, max_col=3, max_row=8),
                   titles_from_data=False)
    anchor = OneCellAnchor(_from=AnchorMarker(col=5, row=7),
                           ext=XDRPositiveSize2D(cx=5_000_000, cy=3_000_000))
    data.add_chart(chart, anchor)
    # (5) workbook defined name pointing at Data!$C$6
    wb.defined_names["mycell"] = DefinedName("mycell", attr_text="Data!$C$6")
    return wb


def test_shift_workbook_references_all_seven_faces():
    wb = _build_seven_face_workbook()
    data = wb["Data"]
    summ = wb["Summary"]

    spec = ShiftSpec(sheet="Data", kind="insert", axis="row", at=4, count=2)
    data.insert_rows(4, 2)              # openpyxl moves VALUES only
    report = shift_workbook_references(wb, spec)   # replay Excel's ref fixing

    # report counters: two formulas (E-cell on Data + A1 on Summary), one merge,
    # one CF, one chart, one defined name.
    assert report.formulas_rewritten == 2
    assert report.merges_shifted == 1
    assert report.cf_shifted == 1
    assert report.charts_shifted == 1
    assert report.names_shifted == 1
    assert report.refs_broken == 0
    assert report.unparsable_formulas == []

    # (1a) the same-sheet formula moved with its value cell (E6 -> E8) and its
    #      C6 reference became C8.
    assert data["E8"].value == "=C8*2"
    # (1b) cross-sheet formula offset
    assert summ["A1"].value == "=Data!C8+1"
    # (2) merged range endpoints shifted +2
    assert [str(m) for m in data.merged_cells.ranges] == ["C7:D7"]
    # (3) conditional-format sqref grew/shifted to C3:C10
    assert [str(cf.sqref) for cf in data.conditional_formatting] == ["C3:C10"]
    # (4) chart series ref extended, anchor pushed down (row 7 -> row 9, 0-based)
    series_ref = data._charts[0].series[0].val.numRef.f
    assert series_ref.endswith("$C$3:$C$10")
    assert data._charts[0].anchor._from.row == 9
    # (5) defined name reference offset
    assert wb.defined_names["mycell"].attr_text == "Data!$C$8"


# ===========================================================================
# D. apply_spreadsheet_patch — behavioural contract
# ===========================================================================
def _simple_workbook(tmp_path, name="s.xlsx"):
    """A tiny manual workbook: Sheet1 with C1..C5 = 10,20,30,40,50."""
    p = tmp_path / name
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    for i in range(1, 6):
        ws[f"C{i}"] = i * 10
    wb.save(str(p))
    return str(p)


def test_bad_op_is_isolated(tmp_path):
    p = _simple_workbook(tmp_path)
    result = apply_spreadsheet_patch(p, _patch(
        _op(op="set_value", sheet="Sheet1", target="A1", value="ok"),
        _op(op="set_value", sheet="NoSuchSheet", target="A1", value="bad"),
    ), run_quality_gate=False)

    assert result.applied_count == 1
    assert result.skipped_count == 1
    # the failed op is recorded with a non-empty error, not raised
    bad = result.op_results[1]
    assert bad.applied is False
    assert bad.error
    # the good op landed on disk
    ws = load_workbook(p)["Sheet1"]
    assert ws["A1"].value == "ok"


def test_all_ops_fail_leaves_file_byte_identical(tmp_path):
    p = _simple_workbook(tmp_path)
    before = open(p, "rb").read()

    result = apply_spreadsheet_patch(p, _patch(
        _op(op="set_value", sheet="NoSuchSheet", target="A1", value="x"),
    ), run_quality_gate=False)

    after = open(p, "rb").read()
    assert result.applied_count == 0
    assert result.skipped_count == 1
    assert before == after, "no op applied -> the original file must not change"


def test_set_formula_range_target_fills_relatively(tmp_path):
    p = _simple_workbook(tmp_path)
    apply_spreadsheet_patch(p, _patch(
        _op(op="set_formula", sheet="Sheet1", target="D2:D4", formula="=C2*2"),
    ), run_quality_gate=False)

    ws = load_workbook(p)["Sheet1"]
    # anchor cell keeps the authored formula; the rest translate relatively
    assert ws["D2"].value == "=C2*2"
    assert ws["D3"].value == "=C3*2"
    assert ws["D4"].value == "=C4*2"


def test_set_value_and_number_format(tmp_path):
    p = _simple_workbook(tmp_path)
    apply_spreadsheet_patch(p, _patch(
        _op(op="set_value", sheet="Sheet1", target="A1", value=1234.5),
        _op(op="set_number_format", sheet="Sheet1", target="A1",
            changes={"number_format": "#,##0.00"}),
    ), run_quality_gate=False)

    ws = load_workbook(p)["Sheet1"]
    assert ws["A1"].value == 1234.5
    assert ws["A1"].number_format == "#,##0.00"


def test_merge_unmerge_delete_range(tmp_path):
    p = _simple_workbook(tmp_path)

    # merge
    apply_spreadsheet_patch(p, _patch(
        _op(op="merge_cells", sheet="Sheet1", target="A1:B1")),
        run_quality_gate=False)
    ws = load_workbook(p)["Sheet1"]
    assert "A1:B1" in [str(m) for m in ws.merged_cells.ranges]

    # unmerge
    apply_spreadsheet_patch(p, _patch(
        _op(op="unmerge_cells", sheet="Sheet1", target="A1:B1")),
        run_quality_gate=False)
    ws = load_workbook(p)["Sheet1"]
    assert list(ws.merged_cells.ranges) == []

    # delete_range clears values in-place (C1..C3 -> None, C4 untouched)
    apply_spreadsheet_patch(p, _patch(
        _op(op="delete_range", sheet="Sheet1", target="C1:C3")),
        run_quality_gate=False)
    ws = load_workbook(p)["Sheet1"]
    assert ws["C1"].value is None
    assert ws["C2"].value is None
    assert ws["C4"].value == 40


def test_quality_gate_off_leaves_validation_none(tmp_path):
    p = _simple_workbook(tmp_path)
    result = apply_spreadsheet_patch(p, _patch(
        _op(op="set_value", sheet="Sheet1", target="A1", value="x")),
        run_quality_gate=False)
    assert result.validation is None


# --- D-⑤: insert_row end-to-end through the real engine ---------------------
def _engine_workbook_with_subtotal_and_chart(tmp_path, name="engine.xlsx"):
    """A real-engine workbook: an ASCII-titled ``Sales`` sheet with a SUBTOTAL
    row and a column chart whose series/categories resolve to absolute ranges.
    Built via build_workbook_plan -> build_workbook_layout -> render_workbook so
    the SUBTOTAL formula, chart refs and object anchor are exactly what the
    patch layer will see in production (see patch.py module docstring)."""
    plan = build_workbook_plan(
        title="Q1", theme_id="minimal",
        sheets=[{
            "sheet_id": "sales", "title": "Sales",
            "columns": [
                {"key": "region", "header": "Region", "type": "text"},
                {"key": "amount", "header": "Amount", "type": "currency"},
            ],
            "row_groups": [{
                "rows": [
                    {"region": "North", "amount": 100},
                    {"region": "South", "amount": 200},
                    {"region": "East", "amount": 150},
                ],
                "subtotal": True,
            }],
            "charts": [{
                "kind": "column", "title": "By Region",
                "categories_ref": "region",
                "series": [{"name": "Amount", "values_ref": "amount"}],
            }],
        }],
    )
    layout = build_workbook_layout(plan)
    out = str(tmp_path / name)
    render_workbook(layout, out)
    return out


def test_insert_row_end_to_end_subtotal_and_chart(tmp_path):
    p = _engine_workbook_with_subtotal_and_chart(tmp_path)

    # baseline: SUBTOTAL sums C3:C5 at C6, chart val ref covers C3:C6
    ws0 = load_workbook(p)["Sales"]
    assert ws0["C6"].value == "=SUBTOTAL(9,C3:C5)"
    assert ws0._charts[0].series[0].val.numRef.f.endswith("$C$3:$C$6")

    # insert one blank data row at row 4 (between North and South)
    result = apply_spreadsheet_patch(p, _patch(
        _op(op="insert_row", sheet="Sales", changes={"at": 4, "count": 1})),
        run_quality_gate=True, max_repair_rounds=2)

    assert result.applied_count == 1
    assert result.skipped_count == 0
    # the shift pass rewrote the SUBTOTAL formula and moved the chart
    assert result.shift_report.formulas_rewritten >= 1
    assert result.shift_report.charts_shifted == 1

    ws = load_workbook(p)["Sales"]
    # SUBTOTAL slid down to C7 and its range grew to include the new blank row
    assert ws["C7"].value == "=SUBTOTAL(9,C3:C6)"
    # chart series ref extended to the new subtotal boundary
    assert ws._charts[0].series[0].val.numRef.f.endswith("$C$3:$C$7")
    # the quality gate ran and the workbook is still deliverable
    assert result.validation is not None
    assert result.validation.deliverable is True


# ===========================================================================
# E. atomicity — no residual temp files after a patch
# ===========================================================================
def test_no_residual_temp_file_after_patch(tmp_path):
    p = _simple_workbook(tmp_path)
    apply_spreadsheet_patch(p, _patch(
        _op(op="set_value", sheet="Sheet1", target="A1", value="x")),
        run_quality_gate=False)
    leftovers = glob.glob(os.path.join(str(tmp_path), "*.tmp.xlsx"))
    assert leftovers == [], f"patch left temp file(s): {leftovers}"


def test_no_residual_temp_file_after_all_ops_fail(tmp_path):
    # the early-return "nothing applied" path still has to clean up its temp copy
    p = _simple_workbook(tmp_path)
    apply_spreadsheet_patch(p, _patch(
        _op(op="set_value", sheet="NoSuchSheet", target="A1", value="x")),
        run_quality_gate=False)
    leftovers = glob.glob(os.path.join(str(tmp_path), "*.tmp.xlsx"))
    assert leftovers == [], f"failed patch left temp file(s): {leftovers}"
