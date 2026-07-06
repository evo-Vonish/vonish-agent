"""WorkbookLayout -> .xlsx renderer. "Dumb on purpose."

Only ever reads a ``WorkbookLayout`` (plain pydantic models — no DataFrame,
no agent-facing loose JSON). Writes cell values/formulas, header/alt-row
styling, column widths, freeze panes, named ranges; delegates every chart and
conditional-format call to ``chart_lib``/``conditional_format_lib`` (the only
legal openpyxl chart/CF call sites).

Formula cells are written as plain '=' -prefixed strings via
``cell.value = formula`` — openpyxl never evaluates them, it just persists
the formula text into the OOXML, which is exactly what we want (P0 red line:
never pre-compute in Python a value Excel could derive).

Each chart / conditional-format placement is independently try/except'd so
one malformed spec cannot abort the whole workbook (same degrade-gracefully
philosophy as ppt_engine's ``_render_image``).
"""
from __future__ import annotations

import logging
import os

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.worksheet import Worksheet

from . import chart_lib, conditional_format_lib
from .schema import CellSpec, CellStyleRole, SheetLayout, WorkbookLayout
from .themes import XlsxTheme, get_theme

logger = logging.getLogger(__name__)

__all__ = ["XlsxRenderer", "render_workbook"]


class XlsxRenderer:
    def render(self, layout: WorkbookLayout, out_path: str) -> str:
        theme = get_theme(layout.theme_id)
        wb = Workbook()
        wb.remove(wb.active)

        for sheet in layout.sheets:
            ws = wb.create_sheet(title=_safe_sheet_title(sheet.title or sheet.sheet_id))
            ws.sheet_view.showGridLines = not sheet.hide_gridlines
            self._apply_freeze(ws, sheet)

            for cell in sheet.cells:
                self._write_cell(ws, cell, theme)

            for m in sheet.merges:
                try:
                    ws.merge_cells(m.ref)
                except Exception:
                    logger.warning("xlsx_engine: failed to merge range %s on %s", m.ref, sheet.sheet_id)

            for col, width in sheet.column_widths.items():
                try:
                    ws.column_dimensions[col].width = width
                except Exception:
                    continue

            for row, height in sheet.row_heights.items():
                try:
                    ws.row_dimensions[row].height = height
                except Exception:
                    continue

            self._apply_alt_row_bands(ws, sheet, theme)

            for cf in sheet.conditional_formats:
                try:
                    conditional_format_lib.apply_conditional_format(ws, cf, theme)
                except Exception:
                    logger.warning("xlsx_engine: conditional format failed on %s range=%s",
                                    sheet.sheet_id, cf.range)

            for chart in sheet.charts:
                try:
                    chart_lib.place_chart(ws, chart, theme)
                except Exception:
                    logger.warning("xlsx_engine: chart placement failed on %s title=%s",
                                    sheet.sheet_id, chart.title)

            self._apply_sheet_named_ranges(wb, ws, sheet)

        self._apply_workbook_named_ranges(wb, layout)

        os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
        wb.save(out_path)
        return out_path

    # -- cells ---------------------------------------------------------
    def _write_cell(self, ws: Worksheet, cell: CellSpec, theme: XlsxTheme) -> None:
        try:
            target = ws[cell.ref]
        except Exception:
            logger.warning("xlsx_engine: invalid cell ref %s", cell.ref)
            return

        if cell.formula:
            formula = cell.formula if cell.formula.startswith("=") else f"={cell.formula}"
            target.value = formula
        else:
            target.value = cell.value

        if cell.number_format:
            try:
                target.number_format = cell.number_format
            except Exception:
                pass

        self._apply_style(target, cell, theme)

    def _apply_style(self, target, cell: CellSpec, theme: XlsxTheme) -> None:
        tokens = theme.tokens
        role = cell.style_role
        font_name = theme.font_body

        if role == CellStyleRole.HEADER:
            target.font = Font(name=font_name, size=theme.font_size_header,
                                bold=True, color=tokens.header_text)
            target.fill = PatternFill(start_color=tokens.header_bg, end_color=tokens.header_bg,
                                       fill_type="solid")
            target.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            target.border = _thin_border(tokens.border)
        elif role == CellStyleRole.SUBTOTAL:
            target.font = Font(name=font_name, size=theme.font_size_body, bold=True)
            target.fill = PatternFill(start_color=tokens.bg_light, end_color=tokens.bg_light,
                                       fill_type="solid")
            target.border = _thin_border(tokens.border)
        elif role == CellStyleRole.TITLE:
            target.font = Font(name=font_name, size=theme.font_size_title, bold=True,
                                color=tokens.text_dark)
        elif role == CellStyleRole.SOURCE_NOTE:
            target.font = Font(name=font_name, size=max(theme.font_size_body - 2, 8), italic=True,
                                color=tokens.text_dark)
        else:
            target.font = Font(name=font_name, size=theme.font_size_body,
                                bold=cell.bold, color=tokens.text_dark)
            target.border = _thin_border(tokens.border)

    def _apply_alt_row_bands(self, ws: Worksheet, sheet: SheetLayout, theme: XlsxTheme) -> None:
        """Apply alternating-row fill to data rows that don't already carry
        an explicit style role (header/subtotal/title cells keep theirs)."""
        if sheet.data_row_end < sheet.data_row_start:
            return
        fill = PatternFill(start_color=theme.tokens.alt_row, end_color=theme.tokens.alt_row,
                            fill_type="solid")
        styled_refs = {c.ref for c in sheet.cells if c.style_role != CellStyleRole.DATA}
        for row in range(sheet.data_row_start, sheet.data_row_end + 1, 2):
            for col_letter in sheet.column_widths.keys():
                ref = f"{col_letter}{row}"
                if ref in styled_refs:
                    continue
                try:
                    ws[ref].fill = fill
                except Exception:
                    continue

    # -- freeze / named ranges -------------------------------------------
    def _apply_freeze(self, ws: Worksheet, sheet: SheetLayout) -> None:
        freeze = sheet.freeze
        if freeze.rows <= 0 and freeze.cols <= 0:
            return
        from openpyxl.utils import get_column_letter

        freeze_row = sheet.header_row + freeze.rows if freeze.rows > 0 else 1
        freeze_col_idx = freeze.cols + 1 if freeze.cols > 0 else 1
        freeze_col = get_column_letter(freeze_col_idx)
        ws.freeze_panes = f"{freeze_col}{freeze_row}"

    def _apply_sheet_named_ranges(self, wb: Workbook, ws: Worksheet, sheet: SheetLayout) -> None:
        for nr in sheet.named_ranges:
            try:
                ref = nr.ref if "!" in nr.ref else f"'{ws.title}'!{nr.ref}"
                defined = DefinedName(nr.name, attr_text=ref)
                ws.defined_names[nr.name] = defined
            except Exception:
                logger.warning("xlsx_engine: failed to define sheet-scoped name %s", nr.name)

    def _apply_workbook_named_ranges(self, wb: Workbook, layout: WorkbookLayout) -> None:
        for nr in layout.workbook_named_ranges:
            try:
                wb.defined_names[nr.name] = DefinedName(nr.name, attr_text=nr.ref)
            except Exception:
                logger.warning("xlsx_engine: failed to define workbook-scoped name %s", nr.name)


def _thin_border(color: str) -> Border:
    side = Side(style="thin", color=color)
    return Border(left=side, right=side, top=side, bottom=side)


_INVALID_SHEET_CHARS = set('[]:*?/\\')


def _safe_sheet_title(title: str) -> str:
    cleaned = "".join(c for c in (title or "Sheet") if c not in _INVALID_SHEET_CHARS)
    cleaned = cleaned.strip() or "Sheet"
    return cleaned[:31]


def render_workbook(layout: WorkbookLayout, out_path: str) -> str:
    return XlsxRenderer().render(layout, out_path)
