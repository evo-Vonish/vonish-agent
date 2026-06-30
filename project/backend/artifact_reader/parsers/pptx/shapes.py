"""形状树遍历（含 group 递归、z-order）+ 几何 + 文本 runs。

核心铁律（任务书 §4 A1）：遍历 spTree 的每一个直接子元素都必须产出恰好一个 element，
不允许 continue 跳过。本模块**不直接走 python-pptx 的 shapes 迭代器**（它会忽略
mc:AlternateContent / 未知节点），而是以 **原始 spTree 的直接子元素（lxml）** 为权威遍历
源，对每个子节点判定类型；能用 python-pptx 高层 API 的就借用其 shape 对象，不能的走兜底。

z_index = spTree 文档序（先出现=底层）。group 内部用 group 自己的子序。
"""
from __future__ import annotations

from typing import List, Optional

from pptx.util import Emu

from ...ir import bbox as bbox_mod
from ...ir import issues as I
from ...ir import support as S
from ...ooxml.xml_utils import (NS, find, findall, local_name, prefixed_name,
                                 to_int, xpath)

# spTree 直接子元素中“非形状”的元数据标签（不产 element，但也不算丢弃）
_NON_SHAPE_TAGS = {"nvGrpSpPr", "grpSpPr"}


def iter_sptree_children(sptree):
    """返回 spTree（或 grpSp）下应产出 element 的直接子元素（lxml），
    跳过 nvGrpSpPr/grpSpPr 这类容器元数据。"""
    out = []
    for child in sptree:
        ln = local_name(child)
        if ln in _NON_SHAPE_TAGS:
            continue
        out.append(child)
    return out


def shape_kind(child) -> str:
    """根据 lxml 标签的本地名归类 spTree 直接子节点。"""
    return local_name(child)


def extract_runs(txBody_or_tf) -> List[dict]:
    """从 python-pptx text_frame 抽取 runs（含 font 名/字号/粗斜/颜色）。"""
    runs: List[dict] = []
    if txBody_or_tf is None:
        return runs
    for para in txBody_or_tf.paragraphs:
        for run in para.runs:
            font = run.font
            color_hex = None
            try:
                if font.color and font.color.type is not None and font.color.rgb is not None:
                    color_hex = str(font.color.rgb)
            except Exception:
                color_hex = None
            size_pt = None
            try:
                if font.size is not None:
                    size_pt = font.size.pt
            except Exception:
                size_pt = None
            runs.append({
                "text": run.text,
                "bold": bool(font.bold) if font.bold is not None else False,
                "italic": bool(font.italic) if font.italic is not None else False,
                "font_name": font.name,
                "font_size_pt": size_pt,
                "color": color_hex,
            })
    return runs


def shape_text(tf) -> str:
    """结构化文本：用 paragraphs/runs 重组，软换行用 \n（避免裸 .text 的 \v）。"""
    if tf is None:
        return ""
    lines = []
    for para in tf.paragraphs:
        lines.append("".join(r.text for r in para.runs))
    return "\n".join(lines)


def emu_geometry(shape):
    """返回 (left, top, width, height)（EMU int 或 None）。"""
    def g(v):
        try:
            return int(v) if v is not None else None
        except (TypeError, ValueError):
            return None
    try:
        return g(shape.left), g(shape.top), g(shape.width), g(shape.height)
    except Exception:
        return None, None, None, None


def xfrm_geometry(el):
    """从原始 XML 的 a:xfrm/a:off + a:ext 取 EMU 几何（兜底，shape 无 API 时用）。"""
    xfrm = find(el, ".//a:xfrm")
    if xfrm is None:
        return None, None, None, None
    off = find(xfrm, "a:off")
    ext = find(xfrm, "a:ext")
    if off is None or ext is None:
        return None, None, None, None
    return (to_int(off.get("x")), to_int(off.get("y")),
            to_int(ext.get("cx")), to_int(ext.get("cy")))
