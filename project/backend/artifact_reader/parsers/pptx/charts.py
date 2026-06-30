"""图表解析：python-pptx API 优先 → 失败降级解 chart XML numCache/strCache。

value_source 如实标注（A6）：
- python_pptx_api  : API 读到 series.values（cached）→ full。
- chart_xml_cache  : API 失败，解 c:numCache/c:strCache → partial + CHART_VALUE_FROM_CACHE。
- (无)             : 两者皆失败 → detected_only + CHART_DATA_UNRESOLVED。
"""
from __future__ import annotations

from typing import Optional, Tuple

from ...ir import issues as I
from ...ir import support as S
from ...ooxml.xml_utils import NS, findall, find


def _chart_type_name(chart) -> Optional[str]:
    try:
        ct = chart.chart_type
        name = str(ct).split(".")[-1].split(" ")[0]
        # XL_CHART_TYPE 如 COLUMN_CLUSTERED / LINE / PIE → 归一成 bar/line/pie/...
        low = name.lower()
        if "column" in low or "bar" in low:
            return "bar"
        if "line" in low:
            return "line"
        if "pie" in low:
            return "pie"
        if "area" in low:
            return "area"
        if "scatter" in low or "xy" in low:
            return "scatter"
        return low
    except Exception:
        return None


def parse_chart_api(graphic_frame) -> Optional[dict]:
    """用 python-pptx API 读 categories / series / values。任一步抛错返回 None。"""
    try:
        chart = graphic_frame.chart
    except Exception:
        return None
    try:
        categories = [str(c) for c in chart.plots[0].categories] if chart.plots else []
    except Exception:
        categories = []
    series_out = []
    try:
        for plot in chart.plots:
            for ser in plot.series:
                try:
                    values = [None if v is None else float(v) for v in ser.values]
                except Exception:
                    values = []
                series_out.append({"name": ser.name, "values": values})
    except Exception:
        return None
    if not series_out:
        return None
    # 至少有一个 series 有非空 values 才算 API 成功
    if not any(s["values"] for s in series_out):
        return None
    return {
        "chart_type": _chart_type_name(chart),
        "categories": categories,
        "series": series_out,
        "value_source": "python_pptx_api",
    }


def parse_chart_xml_cache(chart_root) -> Optional[dict]:
    """从 chartN.xml 的 c:numCache/c:strCache 抽取 categories/series（降级路径）。"""
    if chart_root is None:
        return None
    # 找第一个绘图类型容器（c:barChart/c:lineChart/...）
    plot_area = find(chart_root, ".//c:plotArea")
    if plot_area is None:
        return None
    sers = findall(plot_area, ".//c:ser")
    if not sers:
        return None
    categories = []
    series_out = []
    chart_type = None
    for plot_el in plot_area:
        ln = plot_el.tag.split("}")[-1]
        if ln.endswith("Chart"):
            base = ln[:-5].lower()
            if "bar" in base:
                chart_type = "bar"
            elif "line" in base:
                chart_type = "line"
            elif "pie" in base:
                chart_type = "pie"
            else:
                chart_type = base
            break
    for i, ser in enumerate(sers):
        # series name
        name = None
        tx = find(ser, "c:tx")
        if tx is not None:
            strref = find(tx, ".//c:strCache/c:pt/c:v")
            if strref is not None:
                name = strref.text
            else:
                vnode = find(tx, ".//c:v")
                name = vnode.text if vnode is not None else None
        # categories（只取第一条 series 的 cat 作为公共类别）
        if i == 0:
            cat = find(ser, "c:cat")
            if cat is not None:
                for v in findall(cat, ".//c:pt/c:v"):
                    categories.append(v.text)
        # values
        values = []
        val = find(ser, "c:val")
        if val is not None:
            for v in findall(val, ".//c:numCache/c:pt/c:v"):
                try:
                    values.append(float(v.text))
                except (TypeError, ValueError):
                    values.append(None)
            if not values:
                for v in findall(val, ".//c:pt/c:v"):
                    try:
                        values.append(float(v.text))
                    except (TypeError, ValueError):
                        values.append(None)
        series_out.append({"name": name, "values": values})
    if not any(s["values"] for s in series_out):
        return None
    return {
        "chart_type": chart_type,
        "categories": categories,
        "series": series_out,
        "value_source": "chart_xml_cache",
    }
