"""EMU 常量 + canonical bbox 构造。

canonical bbox 统一为 top_left 原点、EMU 单位（PPTX）。几何缺失返回 None（调用方据此
挂 BBOX_UNAVAILABLE issue 并标 partial）。
"""
from __future__ import annotations

from typing import Optional

from ..ooxml.xml_utils import EMU_PER_INCH, EMU_PER_PT  # noqa: F401  (re-export)


def make_bbox(left, top, width, height, unit: str = "EMU") -> Optional[dict]:
    """从 EMU 几何构造 canonical bbox。任一坐标为 None 则整体返回 None。"""
    if left is None or top is None or width is None or height is None:
        return None
    return {
        "x": int(left),
        "y": int(top),
        "w": int(width),
        "h": int(height),
        "unit": unit,
        "coord_origin": "top_left",
    }
