"""The one legal call site for openpyxl chart construction.

``renderer.py`` must never touch ``openpyxl.chart`` directly — everything
goes through :func:`place_chart` here, so chart-kind handling, series colour
application, and anchor placement stay in one place (mirrors the
xlsx-engine-design-spec.md contract: "chart_lib.py — the only legal wrapper
of openpyxl chart, bar/line/pie etc., series colours taken from theme
palette").

Each chart placement is wrapped in try/except by the caller (renderer) so a
single malformed chart spec cannot abort the whole workbook — same
degrade-gracefully philosophy as ppt_engine's ``_render_image``.
"""
from __future__ import annotations

from typing import Callable

from openpyxl.chart import AreaChart, BarChart, LineChart, PieChart, Reference, ScatterChart, Series
from openpyxl.chart.marker import Marker
from openpyxl.worksheet.worksheet import Worksheet

from .schema import ChartSpec
from .themes import XlsxTheme

__all__ = ["place_chart", "CHART_BUILDERS"]


def _parse_ref(ws: Worksheet, ref: str):
    """Parse a ``$C$3:$C$20`` / ``C3:C20`` local range into an
    ``openpyxl.chart.Reference``. Assumes ``ref`` already strips any sheet
    prefix (renderer resolves each chart against its own worksheet)."""
    local = ref.split("!")[-1]
    local = local.replace("$", "")
    if ":" in local:
        start, end = local.split(":", 1)
    else:
        start, end = local, local
    min_col, min_row = _split_cell(start)
    max_col, max_row = _split_cell(end)
    return Reference(ws, min_col=min_col, min_row=min_row, max_col=max_col, max_row=max_row)


def _split_cell(cell_ref: str) -> tuple[int, int]:
    from openpyxl.utils.cell import coordinate_from_string, column_index_from_string
    col_letter, row = coordinate_from_string(cell_ref)
    return column_index_from_string(col_letter), row


def _build_bar_or_column(ws: Worksheet, spec: ChartSpec, *, is_bar: bool) -> BarChart:
    chart = BarChart()
    chart.type = "bar" if is_bar else "col"
    chart.grouping = "clustered"
    return chart


def build_bar_chart(ws: Worksheet, spec: ChartSpec, theme: XlsxTheme) -> BarChart:
    return _build_bar_or_column(ws, spec, is_bar=True)


def build_column_chart(ws: Worksheet, spec: ChartSpec, theme: XlsxTheme) -> BarChart:
    return _build_bar_or_column(ws, spec, is_bar=False)


def build_line_chart(ws: Worksheet, spec: ChartSpec, theme: XlsxTheme) -> LineChart:
    chart = LineChart()
    chart.style = 2
    return chart


def build_pie_chart(ws: Worksheet, spec: ChartSpec, theme: XlsxTheme) -> PieChart:
    return PieChart()


def build_area_chart(ws: Worksheet, spec: ChartSpec, theme: XlsxTheme) -> AreaChart:
    return AreaChart()


def build_scatter_chart(ws: Worksheet, spec: ChartSpec, theme: XlsxTheme) -> ScatterChart:
    return ScatterChart()


CHART_BUILDERS: dict[str, Callable[[Worksheet, ChartSpec, XlsxTheme], object]] = {
    "bar": build_bar_chart,
    "column": build_column_chart,
    "line": build_line_chart,
    "pie": build_pie_chart,
    "area": build_area_chart,
    "scatter": build_scatter_chart,
}


def _apply_series_colors(chart, theme: XlsxTheme) -> None:
    palette = theme.tokens.series or [theme.tokens.accent, theme.tokens.header_bg]
    for i, series in enumerate(getattr(chart, "series", [])):
        color = palette[i % len(palette)]
        try:
            series.graphicalProperties.solidFill = color
            if hasattr(series, "marker") and series.marker is not None:
                series.marker.graphicalProperties.solidFill = color
        except Exception:
            continue


def _auto_anchor(ws: Worksheet) -> str:
    """Place the chart a couple of columns right of the sheet's current
    content, below the header row, so it never overlaps data by default."""
    max_col = ws.max_column or 1
    from openpyxl.utils import get_column_letter
    col = get_column_letter(max_col + 2)
    return f"{col}2"


def place_chart(ws: Worksheet, spec: ChartSpec, theme: XlsxTheme) -> None:
    """Build + place one chart on ``ws``. ``spec.categories_ref`` and each
    ``series.values_ref`` must already be absolute, sheet-local ranges
    (renderer/builder resolves logical column keys before calling this)."""
    builder = CHART_BUILDERS.get(spec.kind, build_column_chart)
    chart = builder(ws, spec, theme)
    chart.title = spec.title or None

    if spec.x_axis_title and hasattr(chart, "x_axis"):
        chart.x_axis.title = spec.x_axis_title
    if spec.y_axis_title and hasattr(chart, "y_axis"):
        chart.y_axis.title = spec.y_axis_title

    cats = _parse_ref(ws, spec.categories_ref) if spec.categories_ref else None

    for s in spec.series:
        if not s.values_ref:
            continue
        values = _parse_ref(ws, s.values_ref)
        series = Series(values, title=s.name or None)
        if cats is not None and spec.kind != "pie":
            try:
                chart.set_categories(cats)
            except Exception:
                pass
        chart.series.append(series)

    if cats is not None and spec.kind == "pie" and chart.series:
        try:
            chart.set_categories(cats)
        except Exception:
            pass

    _apply_series_colors(chart, theme)

    anchor = spec.anchor_cell or _auto_anchor(ws)
    ws.add_chart(chart, anchor)
