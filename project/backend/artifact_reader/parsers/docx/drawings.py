"""图片 / 绘图 / 线条解析（raw lxml）。

覆盖两代表达：
- 现代 DrawingML：``w:drawing`` 里的 ``wp:inline``/``wp:anchor``，内部可能是
  图片（``pic:pic`` + ``a:blip@r:embed``）、文本框/形状（``wps:wsp``）、或
  仅带 ``a:ln`` 的线条/连接符。
- 遗留 VML：``w:pict`` 里的 ``v:line`` / ``v:shape`` / ``v:rect`` 等。

图片只记录元数据 + asset 引用（media part 路径、rId、EMU/pt 尺寸、inline/anchored），
绝不内联原始字节（对齐 pptx images 模块）。
"""
from __future__ import annotations

from typing import List, Optional, Tuple

from ...ooxml.xml_utils import NS, to_int, local_name

_W = NS["w"]
_A = NS["a"]
_WP = NS["wp"]
_PIC = NS["pic"]
_R = NS["r"]
_V = NS["v"]
_EMU_PER_PT = 12700


def _wq(tag):
    return "{%s}%s" % (_W, tag)


def _aq(tag):
    return "{%s}%s" % (_A, tag)


def _wpq(tag):
    return "{%s}%s" % (_WP, tag)


def _emu_to_pt(emu) -> Optional[float]:
    if emu is None:
        return None
    return round(emu / _EMU_PER_PT, 2)


# --- 图片检测 -----------------------------------------------------------------

def find_blip_embed(drawing_el) -> Optional[str]:
    """返回 ``a:blip@r:embed`` 的 rId（图片关系 id），无则 None。"""
    for blip in drawing_el.iter(_aq("blip")):
        rid = blip.get("{%s}embed" % _R) or blip.get("{%s}link" % _R)
        if rid:
            return rid
    return None


def drawing_extent(drawing_el) -> Tuple[Optional[int], Optional[int]]:
    """(cx, cy) EMU：优先 wp:extent（inline/anchor 都有），回退 a:ext。"""
    ext = drawing_el.find(".//" + _wpq("extent"))
    if ext is not None:
        return to_int(ext.get("cx")), to_int(ext.get("cy"))
    a_ext = drawing_el.find(".//" + _aq("ext"))
    if a_ext is not None:
        return to_int(a_ext.get("cx")), to_int(a_ext.get("cy"))
    return None, None


def is_anchored(drawing_el) -> bool:
    """含 ``wp:anchor`` → 浮动锚定；否则（``wp:inline``）为内联。"""
    return drawing_el.find(_wpq("anchor")) is not None


def parse_image_drawing(drawing_el, rels: dict, resolve) -> Optional[dict]:
    """把含图片的 ``w:drawing`` 解析为图片 content dict。

    rels: {rId: {"target":..., ...}}；resolve(target) → 包内 part 名。
    仅元数据，不内联字节。
    """
    rid = find_blip_embed(drawing_el)
    if rid is None:
        return None
    media_part = None
    if rid in rels:
        media_part = resolve(rels[rid]["target"])
    cx, cy = drawing_extent(drawing_el)
    anchored = is_anchored(drawing_el)

    # docPr 名称/描述（alt text）
    name = alt = None
    docpr = drawing_el.find(".//" + _wpq("docPr"))
    if docpr is not None:
        name = docpr.get("name")
        alt = docpr.get("descr")

    return {
        "image_meta": {
            "media_part": media_part,
            "r_embed": rid,
            "width_emu": cx,
            "height_emu": cy,
            "width_pt": _emu_to_pt(cx),
            "height_pt": _emu_to_pt(cy),
            "name": name,
            "alt_text": alt,
        },
        "placement": "anchored" if anchored else "inline",
        "embedded": False,
        "data_url": None,
    }


# --- 绘图/线条（非图片）-------------------------------------------------------

def _line_props_from_ln(ln_el) -> dict:
    """从 ``a:ln`` 提取线条属性：颜色 hex、weight(pt)、dash。"""
    props = {"color": None, "weight_pt": None, "dash": None}
    if ln_el is None:
        return props
    w_emu = to_int(ln_el.get("w"))
    props["weight_pt"] = _emu_to_pt(w_emu)
    # 颜色：a:solidFill/a:srgbClr@val
    fill = ln_el.find(_aq("solidFill"))
    if fill is not None:
        srgb = fill.find(_aq("srgbClr"))
        if srgb is not None:
            props["color"] = srgb.get("val")
    dash = ln_el.find(_aq("prstDash"))
    if dash is not None:
        props["dash"] = dash.get("val")
    return props


def parse_drawingml_shape(drawing_el) -> dict:
    """现代 DrawingML 里的非图片对象（wps 形状 / 仅 a:ln 的线条 / 连接符）。

    返回 {kind, geometry, extent, line}。
    """
    cx, cy = drawing_extent(drawing_el)
    # 几何原型 prstGeom@prst（line/rect/roundRect/...）
    prst = None
    geom = drawing_el.find(".//" + _aq("prstGeom"))
    if geom is not None:
        prst = geom.get("prst")

    # 是否文本框（wps:txbx 有内容）
    has_textbox = drawing_el.find(".//" + "{%s}txbx" % NS["wps"]) is not None

    ln = drawing_el.find(".//" + _aq("ln"))
    line = _line_props_from_ln(ln)

    if has_textbox:
        kind = "textbox"
    elif prst == "line" or prst == "straightConnector1" or (prst and "onnector" in prst):
        kind = "connector" if prst and "onnector" in prst else "line"
    elif prst:
        kind = "autoshape"
    elif ln is not None:
        kind = "line"
    else:
        kind = "drawing"

    # 文本框内文本
    text = None
    if has_textbox:
        texts = [t.text for t in drawing_el.iter(_aq("t")) if t.text]
        if texts:
            text = "".join(texts)

    return {
        "kind": kind,
        "geometry": prst,
        "extent": {"cx": cx, "cy": cy, "cx_pt": _emu_to_pt(cx), "cy_pt": _emu_to_pt(cy)},
        "line": line,
        "text": text,
        "framework": "drawingml",
    }


# --- 遗留 VML ----------------------------------------------------------------

def _parse_vml_style(style_str: Optional[str]) -> dict:
    """VML 的 style="width:1pt;height:2pt;..." 解析为 dict。"""
    out: dict = {}
    if not style_str:
        return out
    for part in style_str.split(";"):
        if ":" in part:
            k, _, v = part.partition(":")
            out[k.strip()] = v.strip()
    return out


def parse_vml_pict(pict_el) -> dict:
    """遗留 ``w:pict`` 里的 VML 对象（v:line / v:shape / v:rect / v:oval）。"""
    # 找第一个 v: 图元
    target = None
    tag_local = None
    for child in pict_el.iter():
        ln = local_name(child)
        if ln in ("line", "shape", "rect", "oval", "roundrect", "polyline", "curve"):
            target = child
            tag_local = ln
            break

    kind_map = {
        "line": "line", "polyline": "line", "curve": "line",
        "shape": "autoshape", "rect": "autoshape",
        "oval": "autoshape", "roundrect": "autoshape",
    }
    kind = kind_map.get(tag_local, "drawing")

    color = weight_pt = dash = None
    geom = {}
    text = None
    if target is not None:
        style = _parse_vml_style(target.get("style"))
        geom = style
        # v:line 用 from/to 端点
        if tag_local == "line":
            geom = {"from": target.get("from"), "to": target.get("to")}
        # 描边：strokecolor / strokeweight，或子 v:stroke
        color = target.get("strokecolor")
        weight_pt_str = target.get("strokeweight")
        if weight_pt_str:
            # 形如 "1.5pt"
            weight_pt = weight_pt_str.replace("pt", "").strip()
            try:
                weight_pt = float(weight_pt)
            except (TypeError, ValueError):
                weight_pt = weight_pt_str
        stroke = None
        for c in target.iter():
            if local_name(c) == "stroke":
                stroke = c
                break
        if stroke is not None:
            color = stroke.get("color") or color
            dash = stroke.get("dashstyle")
        # 文本框内文本
        texts = [t.text for t in target.iter() if local_name(t) == "textpath" and t.get("string")]
        tp = target.find(".//{%s}textpath" % _V)
        if tp is not None and tp.get("string"):
            text = tp.get("string")

    return {
        "kind": kind,
        "geometry": geom,
        "extent": None,
        "line": {"color": color, "weight_pt": weight_pt, "dash": dash},
        "text": text,
        "framework": "vml",
    }
