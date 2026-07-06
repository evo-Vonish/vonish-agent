"""表格高保真解析（raw lxml）。

python-docx 的 ``Table`` 给不出 tcPr 里的 tcBorders / shd / gridSpan / vMerge，
故直接解析 ``w:tbl`` 的原始 XML：

- 行列数：行 = ``w:tr`` 个数；列数 = tblGrid 的 ``w:gridCol`` 个数（回退到最宽一行
  的 tc 计数，含 gridSpan 展开）。
- 每个 cell：row/col 逻辑位置、gridSpan、vMerge（restart/continue）、四向边框
  （style/size/color，来自 tcBorders，回退 tblBorders）、shading fill、width（tcW）、
  以及 cell 段落的 runs（复用 paragraphs 模块）。
"""
from __future__ import annotations

from typing import Dict, List, Optional

from ...ooxml.xml_utils import NS, to_int, local_name
from . import paragraphs as para_mod

_W = NS["w"]


def _wq(tag: str) -> str:
    return "{%s}%s" % (_W, tag)


def _wattr(el, name: str, default=None):
    if el is None:
        return default
    v = el.get("{%s}%s" % (_W, name))
    return v if v is not None else default


def _border(borders_el, side: str) -> Optional[dict]:
    """从 tcBorders/tblBorders 取某一侧边框。val='nil'/'none' 视为无边框（返回其记录，
    style=nil，便于 agent 区分“显式无边框”与“未定义”）。"""
    if borders_el is None:
        return None
    el = borders_el.find(_wq(side))
    if el is None:
        return None
    return {
        "style": _wattr(el, "val"),
        "size": to_int(_wattr(el, "sz")),   # 八分之一磅
        "color": _wattr(el, "color"),
        "space": to_int(_wattr(el, "space")),
    }


def _cell_borders(tc_pr, tbl_borders_el) -> Dict[str, Optional[dict]]:
    """四向边框，cell 级 tcBorders 优先，回退表级 tblBorders。"""
    tc_borders = tc_pr.find(_wq("tcBorders")) if tc_pr is not None else None
    out: Dict[str, Optional[dict]] = {}
    for side in ("top", "bottom", "left", "right"):
        b = _border(tc_borders, side)
        if b is None:
            b = _border(tbl_borders_el, side)
        out[side] = b
    return out


def _shading(tc_pr) -> Optional[str]:
    """cell shading fill hex（w:shd@fill），auto/none → None。"""
    if tc_pr is None:
        return None
    shd = tc_pr.find(_wq("shd"))
    if shd is None:
        return None
    fill = _wattr(shd, "fill")
    if fill is None or str(fill).lower() in ("auto", "none"):
        return None
    return fill


def _cell_width(tc_pr) -> Optional[dict]:
    if tc_pr is None:
        return None
    tcw = tc_pr.find(_wq("tcW"))
    if tcw is None:
        return None
    return {"w": to_int(_wattr(tcw, "w")), "type": _wattr(tcw, "type")}


def _grid_span(tc_pr) -> int:
    if tc_pr is None:
        return 1
    gs = tc_pr.find(_wq("gridSpan"))
    if gs is None:
        return 1
    return to_int(_wattr(gs, "val")) or 1


def _v_merge(tc_pr) -> Optional[str]:
    """vMerge：'restart'（合并起始）/'continue'（被合并）；无 vMerge → None。
    ``<w:vMerge/>`` 无 val 时按 OOXML 语义等价 'continue'。"""
    if tc_pr is None:
        return None
    vm = tc_pr.find(_wq("vMerge"))
    if vm is None:
        return None
    val = _wattr(vm, "val")
    return val or "continue"


def parse_table(tbl_el) -> dict:
    """解析 ``w:tbl`` → content dict（rows/cols/cells/tbl_borders/style）。"""
    tbl_pr = tbl_el.find(_wq("tblPr"))
    tbl_borders_el = tbl_pr.find(_wq("tblBorders")) if tbl_pr is not None else None
    tbl_style = None
    if tbl_pr is not None:
        st = tbl_pr.find(_wq("tblStyle"))
        if st is not None:
            tbl_style = _wattr(st, "val")

    # 列数：优先 tblGrid
    grid = tbl_el.find(_wq("tblGrid"))
    grid_cols = len(grid.findall(_wq("gridCol"))) if grid is not None else 0

    tr_list = tbl_el.findall(_wq("tr"))
    rows = len(tr_list)

    cells: List[dict] = []
    max_logical_cols = 0
    for r_idx, tr in enumerate(tr_list):
        col_cursor = 0
        for tc in tr.findall(_wq("tc")):
            tc_pr = tc.find(_wq("tcPr"))
            span = _grid_span(tc_pr)
            vmerge = _v_merge(tc_pr)

            # cell 段落 runs（合并该 cell 内所有段落的 runs）
            cell_runs: List[dict] = []
            cell_text_parts: List[str] = []
            for p in tc.findall(_wq("p")):
                p_runs = para_mod.extract_runs(p)
                cell_runs.extend(p_runs)
                cell_text_parts.append(para_mod.paragraph_text(p_runs))

            cells.append({
                "row": r_idx,
                "col": col_cursor,
                "grid_span": span,
                "v_merge": vmerge,
                "borders": _cell_borders(tc_pr, tbl_borders_el),
                "shading_fill": _shading(tc_pr),
                "width": _cell_width(tc_pr),
                "text": "\n".join(t for t in cell_text_parts if t),
                "runs": cell_runs,
            })
            col_cursor += span
        max_logical_cols = max(max_logical_cols, col_cursor)

    cols = grid_cols or max_logical_cols

    return {
        "rows": rows,
        "cols": cols,
        "style": tbl_style,
        "tbl_borders": {
            side: _border(tbl_borders_el, side)
            for side in ("top", "bottom", "left", "right", "insideH", "insideV")
        },
        "cells": cells,
    }


def table_summary(content: dict) -> str:
    return "table %dx%d" % (content.get("rows", 0), content.get("cols", 0))


def table_search_text(content: dict) -> str:
    parts = []
    for cell in content.get("cells", []):
        t = cell.get("text")
        if t:
            parts.append(t)
    return " ".join(parts)
