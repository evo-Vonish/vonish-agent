"""表格解析：graphic_frame.has_table → rows/cols/cells（含 span / is_merge_origin）。"""
from __future__ import annotations

from typing import Optional


def parse_table(graphic_frame) -> dict:
    """返回 content dict：{rows, cols, cells[[{text,row_span,col_span,is_merge_origin}]]}。

    合并单元格：python-pptx cell.span_height/span_width 给跨度；被合并掉的非起始格
    cell.is_spanned=True，起始格 is_merge_origin。
    """
    table = graphic_frame.table
    rows = len(table.rows)
    cols = len(table.columns)
    cells_out = []
    for r in range(rows):
        row_cells = []
        for c in range(cols):
            cell = table.cell(r, c)
            try:
                row_span = int(cell.span_height)
            except Exception:
                row_span = 1
            try:
                col_span = int(cell.span_width)
            except Exception:
                col_span = 1
            try:
                is_origin = bool(cell.is_merge_origin)
            except Exception:
                is_origin = (row_span > 1 or col_span > 1)
            row_cells.append({
                "text": cell.text,
                "row_span": row_span,
                "col_span": col_span,
                "is_merge_origin": is_origin,
            })
        cells_out.append(row_cells)
    return {"rows": rows, "cols": cols, "cells": cells_out}


def table_summary(content: dict) -> str:
    return "%dx%d" % (content.get("rows", 0), content.get("cols", 0))


def table_search_text(content: dict) -> str:
    parts = []
    for row in content.get("cells", []):
        for cell in row:
            if cell.get("text"):
                parts.append(cell["text"])
    return " ".join(parts)
