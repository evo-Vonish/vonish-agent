"""段落 + run 高保真解析（raw lxml）。

python-docx 的 ``Run.font`` 只暴露 ascii 字体 / 粗斜 / 颜色的一部分，且不区分
ascii 与 eastAsia 字体、不给 highlight/strike，故本模块直接解析 ``w:p`` 的原始 XML：

- 段落级：pStyle、对齐（jc）、缩进（ind）、间距（spacing）、编号（numPr）、
  以及从 pStyle 派生的 is_heading / heading_level（Heading1..N 及中文 标题1..N）。
- run 级：文本、ascii 字体、eastAsia 字体、字号（sz 半磅值 / 2 = pt）、粗体、斜体、
  下划线、颜色 hex、highlight、strike。

一个 ``w:p`` 的 run 里可能夹带 ``w:drawing``（图片）——那部分由 drawings 模块单独
处理；本模块只提取文本 run（``w:t``），忽略 drawing/br 等非文本内容（但记录段落是否
含 page break，供 reader 决定是否单独产 element）。
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional

from ...ooxml.xml_utils import NS, find, findall, local_name, to_int

_W = NS["w"]


def _wq(tag: str) -> str:
    """'b' -> '{w-ns}b'（Clark notation）。"""
    return "{%s}%s" % (_W, tag)


def _wattr(el, name: str, default=None):
    """取 w: 命名空间属性值。"""
    if el is None:
        return default
    v = el.get("{%s}%s" % (_W, name))
    return v if v is not None else default


def _bool_toggle(rpr, tag: str) -> bool:
    """OOXML toggle 属性（b/i/strike）：元素存在且 val 非 '0'/'false'/'off' 即为真。"""
    el = rpr.find(_wq(tag)) if rpr is not None else None
    if el is None:
        return False
    val = _wattr(el, "val")
    if val is None:
        return True
    return str(val).lower() not in ("0", "false", "off", "none")


def _underline(rpr) -> Optional[str]:
    """下划线：返回样式字符串（single/double/...）或 None（none/无）。"""
    if rpr is None:
        return None
    el = rpr.find(_wq("u"))
    if el is None:
        return None
    val = _wattr(el, "val")
    if val is None or str(val).lower() == "none":
        return None
    return val


def _color(rpr) -> Optional[str]:
    if rpr is None:
        return None
    el = rpr.find(_wq("color"))
    if el is None:
        return None
    val = _wattr(el, "val")
    if val is None or str(val).lower() == "auto":
        return None
    return val


def _highlight(rpr) -> Optional[str]:
    if rpr is None:
        return None
    el = rpr.find(_wq("highlight"))
    if el is None:
        return None
    val = _wattr(el, "val")
    if val is None or str(val).lower() == "none":
        return None
    return val


def _fonts(rpr) -> Dict[str, Optional[str]]:
    """ascii / eastAsia / hAnsi / cs 字体。"""
    out = {"ascii": None, "eastAsia": None, "hAnsi": None, "cs": None}
    if rpr is None:
        return out
    rfonts = rpr.find(_wq("rFonts"))
    if rfonts is None:
        return out
    for k in out:
        out[k] = _wattr(rfonts, k)
    return out


def _size_pt(rpr) -> Optional[float]:
    """w:sz 为半磅值；pt = sz / 2。"""
    if rpr is None:
        return None
    el = rpr.find(_wq("sz"))
    if el is None:
        return None
    raw = to_int(_wattr(el, "val"))
    if raw is None:
        return None
    return raw / 2.0


def parse_run(r_el) -> Optional[dict]:
    """解析单个 ``w:r`` 为 run dict；纯 drawing/无文本 run 返回 None（文本为空但存在
    ``w:t`` 的 run 仍产出，以保真空文本 run 的样式，如占位符）。"""
    # 收集文本（w:t + w:tab + w:br 软换行）
    texts: List[str] = []
    has_text_node = False
    for child in r_el:
        ln = local_name(child)
        if ln == "t":
            has_text_node = True
            texts.append(child.text or "")
        elif ln == "tab":
            texts.append("\t")
        elif ln == "br":
            # page break 由段落级统计；软/列换行记为换行符
            br_type = _wattr(child, "type")
            if br_type != "page":
                texts.append("\n")
        elif ln == "cr":
            texts.append("\n")
    if not has_text_node:
        return None  # drawing-only / 域字符等非文本 run，交由 drawings 模块处理

    text = "".join(texts)
    rpr = r_el.find(_wq("rPr"))
    fonts = _fonts(rpr)
    return {
        "text": text,
        "font_ascii": fonts["ascii"],
        "font_east_asia": fonts["eastAsia"],
        "font_hansi": fonts["hAnsi"],
        "size_pt": _size_pt(rpr),
        "bold": _bool_toggle(rpr, "b"),
        "italic": _bool_toggle(rpr, "i"),
        "underline": _underline(rpr),
        "color": _color(rpr),
        "highlight": _highlight(rpr),
        "strike": _bool_toggle(rpr, "strike") or _bool_toggle(rpr, "dstrike"),
    }


def extract_runs(p_el) -> List[dict]:
    """段落里所有文本 run（含超链接内部的 run）。"""
    runs: List[dict] = []
    for r_el in p_el.iter(_wq("r")):
        run = parse_run(r_el)
        if run is not None:
            runs.append(run)
    return runs


# --- 段落级属性 ---------------------------------------------------------------

_HEADING_STYLE_RE = re.compile(r"^(?:Heading|heading)\s*([1-9])$")
# 中文样式名变体：标题1 / 标题 1 / 标题一
_CN_HEADING_RE = re.compile(r"^标题\s*([1-9１-９一二三四五六七八九])$")
_CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
           "六": 6, "七": 7, "八": 8, "九": 9,
           "１": 1, "２": 2, "３": 3, "４": 4, "５": 5,
           "６": 6, "７": 7, "８": 8, "９": 9}


def heading_level_from_style(style_id: Optional[str]) -> Optional[int]:
    """从 pStyle val 派生标题级别；非标题返回 None。

    命中 Word 内建 ``Heading1..9`` / ``Heading 1`` 及中文 ``标题1..9`` / ``标题一``。
    python-docx 渲染 heading 时写 ``<w:pStyle w:val="Heading1"/>``（无空格）。
    """
    if not style_id:
        return None
    s = style_id.strip()
    m = _HEADING_STYLE_RE.match(s)
    if m:
        return int(m.group(1))
    # 允许 "Heading1" 无空格
    m2 = re.match(r"^(?:Heading|heading)([1-9])$", s)
    if m2:
        return int(m2.group(1))
    m3 = _CN_HEADING_RE.match(s)
    if m3:
        tok = m3.group(1)
        if tok.isdigit():
            return int(tok)
        return _CN_NUM.get(tok)
    return None


def paragraph_properties(p_el) -> dict:
    """段落级属性 dict（style / align / indent / spacing / numbering / heading）。"""
    ppr = p_el.find(_wq("pPr"))
    style_id = None
    align = None
    indent = None
    spacing = None
    numbering = None

    if ppr is not None:
        pstyle = ppr.find(_wq("pStyle"))
        if pstyle is not None:
            style_id = _wattr(pstyle, "val")
        jc = ppr.find(_wq("jc"))
        if jc is not None:
            align = _wattr(jc, "val")
        ind = ppr.find(_wq("ind"))
        if ind is not None:
            indent = {
                "left": to_int(_wattr(ind, "left")) or to_int(_wattr(ind, "start")),
                "right": to_int(_wattr(ind, "right")) or to_int(_wattr(ind, "end")),
                "first_line": to_int(_wattr(ind, "firstLine")),
                "hanging": to_int(_wattr(ind, "hanging")),
            }
        sp = ppr.find(_wq("spacing"))
        if sp is not None:
            spacing = {
                "before": to_int(_wattr(sp, "before")),
                "after": to_int(_wattr(sp, "after")),
                "line": to_int(_wattr(sp, "line")),
                "line_rule": _wattr(sp, "lineRule"),
            }
        numpr = ppr.find(_wq("numPr"))
        if numpr is not None:
            ilvl = numpr.find(_wq("ilvl"))
            numid = numpr.find(_wq("numId"))
            numbering = {
                "ilvl": to_int(_wattr(ilvl, "val")) if ilvl is not None else None,
                "num_id": to_int(_wattr(numid, "val")) if numid is not None else None,
            }

    heading_level = heading_level_from_style(style_id)
    return {
        "style": style_id,
        "align": align,
        "indent": indent,
        "spacing": spacing,
        "numbering": numbering,
        "is_heading": heading_level is not None,
        "heading_level": heading_level,
    }


def has_page_break(p_el) -> bool:
    """段落内是否含 ``<w:br w:type="page"/>``（渲染层强制分页）。"""
    for br in p_el.iter(_wq("br")):
        if _wattr(br, "type") == "page":
            return True
    return False


def paragraph_text(runs: List[dict]) -> str:
    return "".join(r.get("text") or "" for r in runs)
