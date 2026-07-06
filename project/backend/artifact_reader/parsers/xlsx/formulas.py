"""单元格级解析：公式原文 + 缓存值双轨读出、样式(fill/font/border/number_format)、
合并区判定。

双开哲学（对齐 xlsx-engine-design-spec.md 的 parse_xlsx 契约）：
- ``data_only=False`` workbook 给公式原文（'=' 开头的字符串）—— 这是本 parser 存在的
  核心原因（services/document_preview.py::preview_xlsx 用 data_only=True 会丢公式，
  这正是要被取代的行为）。
- ``data_only=True`` workbook 给上次 Excel/WPS 打开后缓存的计算结果；引擎自产的全新
  文件通常没有缓存（值为 None），如实记录，不伪造。
"""
from __future__ import annotations

from typing import Any, Dict, Optional


def cell_style(cell) -> Dict[str, Any]:
    """提取单元格样式：fill/font/border/number_format。全程 try/except，单字段失败
    不影响其余字段（不崩溃铁律）。"""
    style: Dict[str, Any] = {}

    try:
        nf = cell.number_format
        if nf and nf != "General":
            style["number_format"] = nf
    except Exception:
        pass

    try:
        font = cell.font
        if font is not None:
            font_out = {}
            if font.name:
                font_out["name"] = font.name
            if font.size:
                font_out["size"] = float(font.size)
            if font.bold:
                font_out["bold"] = True
            if font.italic:
                font_out["italic"] = True
            color = getattr(font, "color", None)
            if color is not None and getattr(color, "rgb", None) and isinstance(color.rgb, str):
                font_out["color"] = color.rgb
            if font_out:
                style["font"] = font_out
    except Exception:
        pass

    try:
        fill = cell.fill
        if fill is not None and fill.fill_type not in (None, "none"):
            fg = getattr(fill, "fgColor", None)
            rgb = getattr(fg, "rgb", None) if fg is not None else None
            if isinstance(rgb, str) and rgb not in ("00000000",):
                style["fill"] = {"type": fill.fill_type, "fg_color": rgb}
    except Exception:
        pass

    try:
        border = cell.border
        if border is not None:
            sides = {}
            for side_name in ("left", "right", "top", "bottom"):
                side = getattr(border, side_name, None)
                if side is not None and side.style:
                    sides[side_name] = side.style
            if sides:
                style["border"] = sides
    except Exception:
        pass

    try:
        align = cell.alignment
        if align is not None and (align.horizontal or align.vertical or align.wrap_text):
            align_out = {}
            if align.horizontal:
                align_out["horizontal"] = align.horizontal
            if align.vertical:
                align_out["vertical"] = align.vertical
            if align.wrap_text:
                align_out["wrap_text"] = True
            if align_out:
                style["alignment"] = align_out
    except Exception:
        pass

    return style


def cell_formula_and_value(formula_cell, cached_cell) -> Dict[str, Any]:
    """从 data_only=False 单元格取公式原文/字面值；从 data_only=True 同坐标单元格取
    缓存计算结果（可能为 None——文件从未被 Excel/WPS 打开保存过时如实记录 None，不伪造）。

    返回 {"value":..., "formula":"", "cached_value":...}：
    - 若 formula_cell.data_type == 'f'（或值以 '=' 开头）：视为公式单元格，
      formula=原文，value=None（value 字段留给非公式场景语义更清晰）。
    - 否则：value=formula_cell.value（字面值），formula=""。
    """
    raw = formula_cell.value
    is_formula = False
    try:
        is_formula = formula_cell.data_type == "f"
    except Exception:
        pass
    if not is_formula and isinstance(raw, str) and raw.startswith("="):
        is_formula = True

    cached_value = None
    if cached_cell is not None:
        try:
            cached_value = cached_cell.value
        except Exception:
            cached_value = None

    if is_formula:
        return {"value": None, "formula": raw if isinstance(raw, str) else "", "cached_value": cached_value}
    return {"value": raw, "formula": "", "cached_value": cached_value}


def merge_anchor_map(ws) -> Dict[str, str]:
    """{cell_coord: merge_range_str} —— 覆盖合并区内所有坐标(含左上角锚点自身)，
    供逐格判定 is_merged_anchor / merge_range。"""
    out: Dict[str, str] = {}
    try:
        for rng in ws.merged_cells.ranges:
            rng_str = str(rng)
            for row in ws[rng_str]:
                for c in row:
                    out[c.coordinate] = rng_str
    except Exception:
        pass
    return out
