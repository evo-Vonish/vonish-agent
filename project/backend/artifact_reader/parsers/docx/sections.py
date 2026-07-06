"""Word SECTION（sectPr）解析 + 文档 body 的 section 切分（raw lxml）。

docx 没有渲染前的固定分页，故按 ``w:sectPr`` 把 body 直接子节点切成逻辑 page：
每个含 sectPr 的段落是一个 section 的结尾（sectPr 存在于该段落的 pPr 中），文档最后
一个 section 的 sectPr 直接是 body 的子元素（``w:body/w:sectPr``）。单 section 文档
即整篇一个 page。

sectPr 属性：页面尺寸（pgSz w/h/orient）、页边距（pgMar）、页眉/页脚引用
（headerReference/footerReference @r:id + @type）。
"""
from __future__ import annotations

from typing import List, Optional, Tuple

from ...ooxml.xml_utils import NS, to_int, local_name

_W = NS["w"]
_R = NS["r"]


def _wq(tag):
    return "{%s}%s" % (_W, tag)


def _wattr(el, name, default=None):
    if el is None:
        return default
    v = el.get("{%s}%s" % (_W, name))
    return v if v is not None else default


def parse_sect_pr(sect_pr) -> dict:
    """解析一个 ``w:sectPr`` → section 属性 dict。"""
    if sect_pr is None:
        return {}
    pg_sz = sect_pr.find(_wq("pgSz"))
    pg_mar = sect_pr.find(_wq("pgMar"))
    sect_type = sect_pr.find(_wq("type"))

    page_size = None
    orientation = "portrait"
    if pg_sz is not None:
        w = to_int(_wattr(pg_sz, "w"))
        h = to_int(_wattr(pg_sz, "h"))
        orientation = _wattr(pg_sz, "orient") or "portrait"
        page_size = {"w": w, "h": h, "unit": "twip"}

    margins = None
    if pg_mar is not None:
        margins = {
            k: to_int(_wattr(pg_mar, k))
            for k in ("top", "bottom", "left", "right", "header", "footer", "gutter")
        }

    headers = []
    for hr in sect_pr.findall(_wq("headerReference")):
        headers.append({"type": _wattr(hr, "type"),
                        "r_id": hr.get("{%s}id" % _R)})
    footers = []
    for fr in sect_pr.findall(_wq("footerReference")):
        footers.append({"type": _wattr(fr, "type"),
                        "r_id": fr.get("{%s}id" % _R)})

    return {
        "page_size": page_size,
        "orientation": orientation,
        "margins": margins,
        "section_type": _wattr(sect_type, "val") if sect_type is not None else None,
        "header_refs": headers,
        "footer_refs": footers,
    }


def split_body_into_sections(body) -> List[dict]:
    """把 body 的直接子节点切成 section 段。

    返回 [{"children": [lxml 子元素...], "sect_pr": <sectPr or None>}]。
    - 段落 pPr 里带 sectPr 的那个段落是当前 section 的**末尾**（该 sectPr 描述前面
      所有内容所在的 section），其后另起新 section。
    - body 末尾的 ``w:sectPr``（body 直接子元素）是最后一个 section 的属性。
    单 section 文档只返回一段。
    """
    sections: List[dict] = []
    current: List = []
    for child in body:
        ln = local_name(child)
        if ln == "sectPr":
            # body 级 sectPr：最后一个 section
            sections.append({"children": current, "sect_pr": child})
            current = []
            continue
        if ln == "p":
            ppr = child.find(_wq("pPr"))
            inner_sect = ppr.find(_wq("sectPr")) if ppr is not None else None
            if inner_sect is not None:
                # 该段落属于当前 section 并终结之
                current.append(child)
                sections.append({"children": current, "sect_pr": inner_sect})
                current = []
                continue
        current.append(child)

    # 若还有未闭合内容（无 body 级 sectPr 的异常文档），补一段
    if current:
        sections.append({"children": current, "sect_pr": None})

    if not sections:
        sections.append({"children": [], "sect_pr": None})
    return sections
