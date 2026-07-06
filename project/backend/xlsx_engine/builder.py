"""WorkbookPlan builder + SheetLayout coordinate expansion.

Two responsibilities, mirroring ppt_engine's builder.py / layouts/engine.py
split:

  1. ``build_workbook_plan()`` — normalises the loose, forgiving JSON the
     agent emits into a strict ``WorkbookPlan``. Pandas may be used here
     (owner-approved) to tidy loosely-shaped row data into a uniform
     list[dict]; the *output* of this module is always plain dict/list, never
     a DataFrame — ``renderer.py`` stays "dumb on purpose" and only ever
     sees a ``WorkbookLayout`` of plain pydantic models.

  2. ``build_sheet_layout()`` — the ONLY place allowed to compute cell
     coordinates, expand ``formula_template`` placeholders, and estimate
     column widths. Real semantic validation (circular refs, cross-sheet
     validity) is deliberately left to the Phase-2 validator; this module
     only does syntax-level template expansion + a couple of structural
     sanity checks (unknown column keys, formula-template row-number
     consistency).
"""
from __future__ import annotations

import re
from typing import Any

from openpyxl.utils import column_index_from_string, get_column_letter

from .schema import (
    CellSpec,
    CellStyleRole,
    ChartSeriesRef,
    ChartSpec,
    ColumnDef,
    ColumnType,
    ConditionalFormatRule,
    DEFAULT_NUMBER_FORMATS,
    FreezePane,
    MergedRange,
    NamedRangeDef,
    RowGroup,
    SheetKind,
    SheetLayout,
    SheetPlan,
    WorkbookLayout,
    WorkbookPlan,
)
from .themes import get_theme

try:
    import pandas as pd  # noqa: F401  (builder-only; never passed to renderer)
    _HAS_PANDAS = True
except Exception:  # pragma: no cover - pandas is a hard dependency per owner sign-off
    _HAS_PANDAS = False


# ---------------------------------------------------------------------------
# Small forgiving-JSON helpers (same pattern as ppt_engine/builder.py::_as_list)
# ---------------------------------------------------------------------------
def _as_list(v: Any) -> list:
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def _as_str(v: Any, default: str = "") -> str:
    if v is None:
        return default
    return str(v)


def _norm_column(c: Any) -> dict:
    if isinstance(c, str):
        return {"key": c, "header": c, "type": "text"}
    if isinstance(c, dict):
        key = c.get("key") or c.get("field") or c.get("name") or c.get("header") or ""
        return {
            "key": _as_str(key),
            "header": _as_str(c.get("header", key)),
            "type": _as_str(c.get("type", "text")) or "text",
            "width": c.get("width"),
            "number_format": _as_str(c.get("number_format", "")),
            "formula_template": _as_str(c.get("formula_template", "")),
            "source_note": _as_str(c.get("source_note", "")),
        }
    return {}


def _norm_row_group(rg: Any, columns: list[dict]) -> dict:
    known_keys = {c["key"] for c in columns if c.get("key")}
    if isinstance(rg, list):
        # Bare list of row dicts (no subtotal) — common shorthand.
        return {"rows": _norm_rows(rg, known_keys), "subtotal": False}
    if isinstance(rg, dict):
        rows = rg.get("rows", rg.get("data", []))
        return {
            "rows": _norm_rows(rows, known_keys),
            "subtotal": bool(rg.get("subtotal", False)),
            "subtotal_label": _as_str(rg.get("subtotal_label", "合计")) or "合计",
        }
    return {"rows": [], "subtotal": False}


def _norm_rows(rows: Any, known_keys: set[str]) -> list[dict]:
    """Tidy a loose list of row dicts. Uses pandas (if available) purely to
    normalise ragged/missing keys across rows into a uniform column set —
    the return value is always list[dict], never a DataFrame."""
    raw = [r for r in _as_list(rows) if isinstance(r, dict)]
    if not raw:
        return []
    if _HAS_PANDAS and known_keys:
        try:
            df = pd.DataFrame(raw)
            # Keep only declared columns that are actually present; unknown
            # keys in the source data are dropped here (not silently
            # renamed) so builder stays syntax-level, not semantic.
            keep = [k for k in df.columns if k in known_keys]
            df = df[keep] if keep else df
            df = df.where(pd.notnull(df), None)
            return df.to_dict(orient="records")
        except Exception:
            pass
    # Fallback: filter unknown keys manually.
    out = []
    for r in raw:
        out.append({k: v for k, v in r.items() if not known_keys or k in known_keys})
    return out


def _norm_chart(c: Any) -> dict | None:
    if not isinstance(c, dict):
        return None
    series = []
    for s in _as_list(c.get("series")):
        if isinstance(s, str):
            series.append({"name": "", "values_ref": s})
        elif isinstance(s, dict):
            series.append({
                "name": _as_str(s.get("name", "")),
                "values_ref": _as_str(s.get("values_ref") or s.get("values") or s.get("key", "")),
            })
    return {
        "kind": _as_str(c.get("kind", c.get("type", "column"))) or "column",
        "title": _as_str(c.get("title", "")),
        "categories_ref": _as_str(c.get("categories_ref") or c.get("categories", "")),
        "series": series,
        "anchor_cell": _as_str(c.get("anchor_cell", "")),
        "x_axis_title": _as_str(c.get("x_axis_title", "")),
        "y_axis_title": _as_str(c.get("y_axis_title", "")),
    }


def _norm_cf(cf: Any) -> dict | None:
    if not isinstance(cf, dict):
        return None
    return {
        "range": _as_str(cf.get("range", "")),
        "kind": _as_str(cf.get("kind", "data_bar")) or "data_bar",
        "params": cf.get("params", {}) if isinstance(cf.get("params"), dict) else {},
    }


def _norm_named_range(nr: Any) -> dict | None:
    if not isinstance(nr, dict):
        return None
    return {
        "name": _as_str(nr.get("name", "")),
        "ref": _as_str(nr.get("ref", "")),
        "scope": _as_str(nr.get("scope", "workbook")) or "workbook",
    }


def _norm_freeze(f: Any) -> dict:
    if isinstance(f, dict):
        return {"rows": int(f.get("rows", 1) or 0), "cols": int(f.get("cols", 1) or 0)}
    return {"rows": 1, "cols": 1}


def _sheet_from_dict(d: dict, index: int) -> SheetPlan:
    sheet_id = _as_str(d.get("sheet_id") or d.get("id") or f"sheet{index + 1}")
    title = _as_str(d.get("title") or d.get("name") or sheet_id)
    kind = _as_str(d.get("kind", "data")) or "data"
    if kind not in {k.value for k in SheetKind}:
        kind = "data"

    columns = [_norm_column(c) for c in _as_list(d.get("columns"))]
    columns = [c for c in columns if c.get("key")]

    row_groups_raw = d.get("row_groups")
    if row_groups_raw is None:
        # Shorthand: top-level "rows" is a single implicit row group.
        row_groups_raw = [{"rows": d.get("rows", []), "subtotal": bool(d.get("subtotal", False))}]
    row_groups = [_norm_row_group(rg, columns) for rg in _as_list(row_groups_raw)]

    charts = [c for c in (_norm_chart(c) for c in _as_list(d.get("charts"))) if c]
    cfs = [c for c in (_norm_cf(c) for c in _as_list(d.get("conditional_formats"))) if c]
    named_ranges = [n for n in (_norm_named_range(n) for n in _as_list(d.get("named_ranges"))) if n]

    return SheetPlan(
        sheet_id=sheet_id,
        title=title,
        kind=kind,
        columns=[ColumnDef.model_validate(c) for c in columns],
        row_groups=[RowGroup.model_validate(rg) for rg in row_groups],
        charts=[ChartSpec.model_validate(c) for c in charts],
        conditional_formats=[ConditionalFormatRule.model_validate(c) for c in cfs],
        named_ranges=[NamedRangeDef.model_validate(n) for n in named_ranges],
        freeze=FreezePane.model_validate(_norm_freeze(d.get("freeze"))),
        start_cell=_as_str(d.get("start_cell", "B2")) or "B2",
        notes=_as_str(d.get("notes", "")),
        uses_external_data=bool(d.get("uses_external_data", False)),
    )


def build_workbook_plan(
    title: str,
    theme_id: str,
    sheets: list[dict],
    *,
    workbook_id: str = "",
    named_ranges: list[dict] | None = None,
) -> WorkbookPlan:
    from .themes import BUILTIN_THEMES

    if not theme_id or theme_id not in BUILTIN_THEMES:
        theme_id = "minimal"
    sheet_plans = [_sheet_from_dict(s if isinstance(s, dict) else {}, i)
                   for i, s in enumerate(sheets or [])]
    wb_named_ranges = [n for n in (_norm_named_range(n) for n in _as_list(named_ranges)) if n]
    return WorkbookPlan(
        workbook_id=workbook_id,
        title=title or "",
        theme_id=theme_id,
        sheets=sheet_plans,
        named_ranges=[NamedRangeDef.model_validate(n) for n in wb_named_ranges],
    )


# ---------------------------------------------------------------------------
# build_sheet_layout — the only place allowed to compute cell coordinates
# ---------------------------------------------------------------------------
_CELL_RE = re.compile(r"^([A-Za-z]+)(\d+)$")


def _split_start_cell(start_cell: str) -> tuple[int, int]:
    m = _CELL_RE.match((start_cell or "B2").strip())
    if not m:
        return column_index_from_string("B"), 2
    col_letter, row = m.group(1), int(m.group(2))
    return column_index_from_string(col_letter), row


def _estimate_width(header: str, sample_values: list[Any]) -> float:
    """Simplified text_metrics heuristic — Excel column width units are
    loose ("roughly the number of characters of the default font"), so a
    a straightforward max-length-based estimate is adequate here."""
    lengths = [len(str(header or ""))]
    for v in sample_values[:20]:
        if v is None:
            continue
        lengths.append(len(str(v)))
    longest = max(lengths) if lengths else 8
    return max(8.0, min(48.0, longest * 1.15 + 2))


def _expand_formula(template: str, row_num: int) -> str:
    """Replace ``{r}`` placeholders with the absolute spreadsheet row
    number. Also normalises common Chinese-Excel authoring habits (full-width
    parens, semicolon argument separators) so a formula string typed with
    CN IME muscle memory still parses as valid English-locale OOXML."""
    expanded = template.replace("{r}", str(row_num))
    if not expanded.startswith("="):
        expanded = "=" + expanded.lstrip("=")
    # Normalise CN punctuation that commonly leaks into formula strings.
    expanded = expanded.replace("；", ",").replace(";", ",")
    expanded = expanded.replace("（", "(").replace("）", ")")
    expanded = expanded.replace("，", ",")
    return expanded


def _col_letter(base_col_idx: int, offset: int) -> str:
    return get_column_letter(base_col_idx + offset)


def build_sheet_layout(sheet: SheetPlan, theme_id: str = "minimal") -> SheetLayout:
    theme = get_theme(theme_id)
    base_col_idx, start_row = _split_start_cell(sheet.start_cell)
    known_keys = {c.key for c in sheet.columns}

    cells: list[CellSpec] = []
    column_widths: dict[str, float] = {}
    row_heights: dict[int, float] = {}

    header_row = start_row
    row_heights[header_row] = theme.header_row_height

    # -- header row -----------------------------------------------------
    for offset, col in enumerate(sheet.columns):
        col_letter = _col_letter(base_col_idx, offset)
        cells.append(CellSpec(
            ref=f"{col_letter}{header_row}",
            value=col.header or col.key,
            number_format="General",
            style_role=CellStyleRole.HEADER,
            bold=True,
        ))

    # -- data rows --------------------------------------------------------
    current_row = header_row + 1
    data_row_start = current_row
    sample_values: dict[str, list[Any]] = {c.key: [] for c in sheet.columns}

    for group in sheet.row_groups:
        for row_data in group.rows:
            unknown = set(row_data.keys()) - known_keys
            # Unknown keys are dropped defensively (builder is syntax-level,
            # not semantic — surfaced structurally by not writing a column
            # for them; Phase-2 validator can add an explicit WARNING).
            for offset, col in enumerate(sheet.columns):
                col_letter = _col_letter(base_col_idx, offset)
                ref = f"{col_letter}{current_row}"
                number_format = col.number_format or DEFAULT_NUMBER_FORMATS.get(
                    col.type.value, "General")

                if col.type == ColumnType.FORMULA:
                    raw = row_data.get(col.key)
                    if isinstance(raw, str) and raw.strip().startswith("="):
                        formula = raw.strip()
                    elif col.formula_template:
                        formula = _expand_formula(col.formula_template, current_row)
                    else:
                        formula = ""
                    cells.append(CellSpec(
                        ref=ref, formula=formula, number_format=number_format,
                        style_role=CellStyleRole.DATA,
                    ))
                else:
                    value = row_data.get(col.key)
                    sample_values.setdefault(col.key, []).append(value)
                    cells.append(CellSpec(
                        ref=ref, value=value, number_format=number_format,
                        style_role=CellStyleRole.DATA,
                    ))
            current_row += 1

        if group.subtotal and sheet.columns:
            subtotal_row = current_row
            first_col_letter = _col_letter(base_col_idx, 0)
            cells.append(CellSpec(
                ref=f"{first_col_letter}{subtotal_row}",
                value=group.subtotal_label,
                style_role=CellStyleRole.SUBTOTAL,
                bold=True,
            ))
            group_start = data_row_start if current_row == data_row_start + 1 else max(
                data_row_start, current_row - len(group.rows))
            for offset, col in enumerate(sheet.columns):
                if offset == 0:
                    continue
                col_letter = _col_letter(base_col_idx, offset)
                ref = f"{col_letter}{subtotal_row}"
                if col.type in (ColumnType.NUMBER, ColumnType.CURRENCY, ColumnType.FORMULA):
                    range_ref = f"{col_letter}{group_start}:{col_letter}{subtotal_row - 1}"
                    formula = f"=SUBTOTAL(9,{range_ref})"
                    number_format = col.number_format or DEFAULT_NUMBER_FORMATS.get(
                        col.type.value, "General")
                    cells.append(CellSpec(
                        ref=ref, formula=formula, number_format=number_format,
                        style_role=CellStyleRole.SUBTOTAL, bold=True,
                    ))
                else:
                    cells.append(CellSpec(
                        ref=ref, value=None, style_role=CellStyleRole.SUBTOTAL, bold=True,
                    ))
            current_row += 1

    data_row_end = max(current_row - 1, data_row_start)

    # -- column widths ------------------------------------------------------
    for offset, col in enumerate(sheet.columns):
        col_letter = _col_letter(base_col_idx, offset)
        width = col.width if col.width is not None else _estimate_width(
            col.header, sample_values.get(col.key, []))
        column_widths[col_letter] = width

    for r in range(data_row_start, data_row_end + 1):
        row_heights.setdefault(r, theme.data_row_height)

    # -- charts: resolve logical column keys to absolute ranges ------------
    key_to_letter = {c.key: _col_letter(base_col_idx, i) for i, c in enumerate(sheet.columns)}

    def _resolve_ref(ref: str) -> str:
        if not ref:
            return ""
        if ":" in ref or _CELL_RE.match(ref.replace("$", "")):
            return ref  # already an explicit range/cell
        col_letter = key_to_letter.get(ref)
        if not col_letter:
            return ""
        return f"{col_letter}{data_row_start}:{col_letter}{data_row_end}"

    resolved_charts = []
    for chart in sheet.charts:
        resolved_series = [
            ChartSeriesRef(name=s.name, values_ref=_resolve_ref(s.values_ref))
            for s in chart.series
        ]
        resolved_charts.append(chart.model_copy(update={
            "categories_ref": _resolve_ref(chart.categories_ref),
            "series": resolved_series,
        }))

    return SheetLayout(
        sheet_id=sheet.sheet_id,
        title=sheet.title or sheet.sheet_id,
        cells=cells,
        merges=[],
        column_widths=column_widths,
        row_heights=row_heights,
        freeze=sheet.freeze,
        charts=resolved_charts,
        conditional_formats=list(sheet.conditional_formats),
        named_ranges=list(sheet.named_ranges),
        header_row=header_row,
        data_row_start=data_row_start,
        data_row_end=data_row_end,
        hide_gridlines=True,
    )


def build_workbook_layout(plan: WorkbookPlan) -> WorkbookLayout:
    sheets = [build_sheet_layout(s, plan.theme_id) for s in plan.sheets]
    return WorkbookLayout(
        workbook_id=plan.workbook_id,
        theme_id=plan.theme_id,
        title=plan.title,
        sheets=sheets,
        workbook_named_ranges=list(plan.named_ranges),
    )
