"""图表解析：openpyxl chart 对象能读则记录类型/标题/序列范围，读不到走 opaque 兜底
（照抄 parsers/pptx/opaque.py 的"检测到但未解析"哲学，不静默丢弃）。

openpyxl 对图表是只读友好但类型繁多（BarChart/LineChart/PieChart/AreaChart/
ScatterChart/...），v1 用 type(chart).__name__ 做类型映射，映射不到的记录原始
类名，不假装认识。数值本身不重复读（validator/agent 需要时可用 series 的 ref 回查
cell_range block），这里只记录"引用了哪些 range"这一元信息，保持 parser 层职责单一。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

_CHART_TYPE_MAP = {
    "BarChart": "bar",  # refined to "column" below when barDir=="col" (matches
                        # xlsx_engine.schema.ChartSpec.kind vocabulary: bar==horizontal,
                        # column==vertical — openpyxl uses one BarChart class for both).
    "LineChart": "line",
    "PieChart": "pie",
    "AreaChart": "area",
    "ScatterChart": "scatter",
    "DoughnutChart": "doughnut",
    "RadarChart": "radar",
    "BubbleChart": "bubble",
    "StockChart": "stock",
    "SurfaceChart": "surface",
}


def _ref_to_str(ref) -> Optional[str]:
    """openpyxl Reference/str -> 'Sheet1!$A$1:$A$10' 风格字符串。"""
    if ref is None:
        return None
    try:
        return str(ref)
    except Exception:
        return None


def parse_chart(chart) -> Optional[Dict[str, Any]]:
    """尝试用 openpyxl chart 对象结构化解析。失败返回 None（调用方走 opaque 兜底）。"""
    try:
        cls_name = type(chart).__name__
        chart_type = _CHART_TYPE_MAP.get(cls_name, cls_name)
        if cls_name == "BarChart":
            bar_dir = getattr(chart, "barDir", None)
            chart_type = "bar" if bar_dir == "bar" else "column"

        title = None
        try:
            t = chart.title
            if t is not None:
                # openpyxl Title 对象文本路径较深，尽力取纯文本
                rich = getattr(t, "tx", None)
                rich = getattr(rich, "rich", None) if rich is not None else None
                if rich is not None:
                    paras = getattr(rich, "p", None) or []
                    texts = []
                    for p in paras:
                        for r in (getattr(p, "r", None) or []):
                            if getattr(r, "t", None):
                                texts.append(r.t)
                    title = "".join(texts) if texts else None
                elif isinstance(t, str):
                    title = t
        except Exception:
            title = None

        categories_ref = None
        series_out: List[Dict[str, Any]] = []
        for s in (getattr(chart, "series", None) or []):
            val_ref = None
            try:
                if s.val is not None and s.val.numRef is not None:
                    val_ref = _ref_to_str(s.val.numRef.f)
            except Exception:
                pass
            name = None
            try:
                if s.tx is not None and s.tx.strRef is not None:
                    name = _ref_to_str(s.tx.strRef.f)
            except Exception:
                pass
            if categories_ref is None:
                try:
                    if s.cat is not None:
                        if s.cat.numRef is not None:
                            categories_ref = _ref_to_str(s.cat.numRef.f)
                        elif s.cat.strRef is not None:
                            categories_ref = _ref_to_str(s.cat.strRef.f)
                except Exception:
                    pass
            series_out.append({"name": name, "values_ref": val_ref})

        return {
            "chart_type": chart_type,
            "title": title,
            "categories_ref": categories_ref,
            "series": series_out,
            "anchor_cell": None,
            "value_source": "openpyxl_chart_api",
        }
    except Exception:
        return None


def opaque_chart_content(chart) -> Dict[str, Any]:
    """图表检测到但结构化解析失败/不支持时的兜底 content。"""
    native = type(chart).__name__ if chart is not None else "unknown_chart"
    return {
        "chart_type": None,
        "title": None,
        "categories_ref": None,
        "series": [],
        "anchor_cell": None,
        "value_source": None,
        "native_class": native,
    }
