"""VonishAgent XLSX Artifact Engine — core data contract.

Two-layer IR, mirroring ppt_engine's DeckDesignSpec -> SlideIR split (see
memory: xlsx-engine-design-spec.md):

    WorkbookPlan   (agent fills: sheet structure + column defs + formula
                    intent; never fills cell coordinates)
      -> SheetLayout  (engine-computed deterministic coordinate expansion;
                       the agent does not participate in this step)
      -> XLSX         (openpyxl renderer, "dumb on purpose")
      -> ValidationReport (Phase 2 — not wired yet)

Geometry contract: xlsx has no pixel canvas. "Position" is a cell reference
(``Sheet!A1`` style) or a column letter / row number. Column widths are in
Excel's character-width units; row heights in points.

The model only ever emits a WorkbookPlan (theme id + sheet/column/row
definitions + formula intent via ``formula_template``). It must never
pre-compute in Python a number that Excel could derive via formula — that is
this engine's P0 red line (see ``ColumnDef.type == FORMULA`` and
``RowGroup.subtotal``).

Base geometry/validator/patch/preview/version types are shared across all
three artifact engines and imported from ``artifact_engine_shared.schema_base``
rather than redeclared here (``PageMeta``/``ArtifactPreview``/``ArtifactVersion``/
``ValidatorIssue``/``ValidationReport``/``PatchOperation`` etc.).
"""
from __future__ import annotations

from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from artifact_engine_shared.schema_base import SCHEMA_VERSION  # re-exported

__all__ = [
    "SCHEMA_VERSION",
    "ColumnType",
    "ColumnDef",
    "RowGroup",
    "NamedRangeDef",
    "ConditionalFormatRule",
    "ChartSeriesRef",
    "ChartSpec",
    "FreezePane",
    "SheetKind",
    "SheetPlan",
    "WorkbookPlan",
    "CellStyleRole",
    "CellSpec",
    "MergedRange",
    "SheetLayout",
    "WorkbookLayout",
]


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------
class ColumnType(str, Enum):
    TEXT = "text"
    NUMBER = "number"
    CURRENCY = "currency"
    PERCENT = "percent"
    DATE = "date"
    DATETIME = "datetime"
    FORMULA = "formula"
    BOOLEAN = "boolean"


class SheetKind(str, Enum):
    COVER = "cover"
    DATA = "data"
    SUMMARY = "summary"
    CALC = "calc"
    SOURCES = "sources"


class CellStyleRole(str, Enum):
    HEADER = "header"
    DATA = "data"
    ALT_ROW = "alt_row"
    SUBTOTAL = "subtotal"
    TITLE = "title"
    SOURCE_NOTE = "source_note"


# Number formats keyed by ColumnType — renderer/builder default lookup.
# Kept here (schema-adjacent) rather than in themes, since these are
# structural/semantic, not visual-token, defaults.
DEFAULT_NUMBER_FORMATS: dict[str, str] = {
    ColumnType.TEXT.value: "General",
    ColumnType.NUMBER.value: "#,##0.00",
    ColumnType.CURRENCY.value: '"¥"#,##0.00',
    ColumnType.PERCENT.value: "0.0%",
    ColumnType.DATE.value: "yyyy-mm-dd",
    ColumnType.DATETIME.value: "yyyy-mm-dd hh:mm",
    ColumnType.FORMULA.value: "#,##0.00",
    ColumnType.BOOLEAN.value: "General",
}


# ---------------------------------------------------------------------------
# WorkbookPlan (agent-facing IR — Phase 1)
# ---------------------------------------------------------------------------
class ColumnDef(BaseModel):
    """One logical column in a sheet. Agent refers to it by ``key`` inside
    ``RowGroup.rows`` dicts and inside formula templates."""
    key: str
    header: str = ""
    type: ColumnType = ColumnType.TEXT
    width: Optional[float] = None       # None -> autosize heuristic in builder
    number_format: str = ""             # "" -> derive from type at build time
    # Only used when type == FORMULA. "{r}" is replaced with the 1-based
    # spreadsheet row number of the row being expanded, e.g.
    # "=C{r}*D{r}" or "=SUMIF(Data!A:A,A{r},Data!C:C)".
    formula_template: str = ""
    source_note: str = ""               # external-data provenance (Phase 2 checks non-empty)


class RowGroup(BaseModel):
    """A contiguous block of data rows, optionally closed with a formula
    subtotal row. ``rows`` values are keyed by ``ColumnDef.key``; formula
    columns may be omitted (builder expands them from ``formula_template``)
    or explicitly given a literal formula string starting with '='."""
    rows: list[dict[str, Any]] = Field(default_factory=list)
    subtotal: bool = False              # append a SUM()/SUBTOTAL() formula row
    subtotal_label: str = "合计"


class NamedRangeDef(BaseModel):
    name: str
    ref: str                            # e.g. "Sheet1!$B$3:$B$20"
    scope: Literal["workbook", "sheet"] = "workbook"


class ConditionalFormatRule(BaseModel):
    range: str                          # e.g. "C3:C20" (sheet-relative)
    kind: Literal["data_bar", "color_scale", "icon_set", "cell_value"]
    params: dict[str, Any] = Field(default_factory=dict)


class ChartSeriesRef(BaseModel):
    name: str = ""
    # Either a resolved sheet range ("Sheet1!$C$3:$C$20") or a logical
    # ColumnDef.key the builder resolves against the sheet's data range.
    values_ref: str = ""


class ChartSpec(BaseModel):
    kind: Literal["bar", "column", "line", "pie", "area", "scatter"] = "column"
    title: str = ""
    categories_ref: str = ""            # resolved range or ColumnDef.key
    series: list[ChartSeriesRef] = Field(default_factory=list)
    anchor_cell: str = ""               # "" -> renderer auto-places
    x_axis_title: str = ""
    y_axis_title: str = ""


class FreezePane(BaseModel):
    rows: int = 1                       # header rows to freeze
    cols: int = 1                       # left-side label columns to freeze


class SheetPlan(BaseModel):
    sheet_id: str
    title: str = ""
    kind: SheetKind = SheetKind.DATA
    columns: list[ColumnDef] = Field(default_factory=list)
    row_groups: list[RowGroup] = Field(default_factory=list)
    charts: list[ChartSpec] = Field(default_factory=list)
    conditional_formats: list[ConditionalFormatRule] = Field(default_factory=list)
    named_ranges: list[NamedRangeDef] = Field(default_factory=list)
    freeze: FreezePane = Field(default_factory=FreezePane)
    start_cell: str = "B2"               # top-left of header row
    notes: str = ""
    uses_external_data: bool = False


class WorkbookPlan(BaseModel):
    spec_version: str = SCHEMA_VERSION
    workbook_id: str = ""
    title: str = ""
    theme_id: str = "minimal"
    sheets: list[SheetPlan] = Field(default_factory=list)
    named_ranges: list[NamedRangeDef] = Field(default_factory=list)
    created_at: str = ""
    agent_version: str = "vonish-xlsx-engine-1.0"


# ---------------------------------------------------------------------------
# SheetLayout (engine-computed deterministic IR — consumed by renderer)
# ---------------------------------------------------------------------------
class CellSpec(BaseModel):
    ref: str                            # "C5" (sheet-relative, no sheet prefix)
    value: Any = None
    formula: str = ""                   # "=" -prefixed formula text; mutually
                                         # exclusive with ``value`` in practice
    number_format: str = "General"
    style_role: CellStyleRole = CellStyleRole.DATA
    bold: bool = False


class MergedRange(BaseModel):
    ref: str                            # "B2:D2"


class SheetLayout(BaseModel):
    sheet_id: str
    title: str = ""
    cells: list[CellSpec] = Field(default_factory=list)
    merges: list[MergedRange] = Field(default_factory=list)
    column_widths: dict[str, float] = Field(default_factory=dict)   # "C" -> width
    row_heights: dict[int, float] = Field(default_factory=dict)     # row -> pts
    freeze: FreezePane = Field(default_factory=FreezePane)
    charts: list[ChartSpec] = Field(default_factory=list)           # refs resolved to absolute ranges
    conditional_formats: list[ConditionalFormatRule] = Field(default_factory=list)
    named_ranges: list[NamedRangeDef] = Field(default_factory=list)
    header_row: int = 2
    data_row_start: int = 3
    data_row_end: int = 3
    hide_gridlines: bool = True


class WorkbookLayout(BaseModel):
    workbook_id: str = ""
    theme_id: str = "minimal"
    title: str = ""
    sheets: list[SheetLayout] = Field(default_factory=list)
    workbook_named_ranges: list[NamedRangeDef] = Field(default_factory=list)
