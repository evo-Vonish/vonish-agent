"""OOXML 命名空间表 + xpath/lxml 帮助函数。

任务书 §1 指定的 NS 表与 EMU 常量集中于此。所有原始 XML 解析（timing/transition/
chart cache/SmartArt/AlternateContent）都通过这里的帮助函数走 lxml，保证 xpath
与 provenance 一致。
"""
from __future__ import annotations

from typing import List, Optional

from lxml import etree

# 任务书 §1 命名空间表（逐字）
NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
    "dgm": "http://schemas.openxmlformats.org/drawingml/2006/diagram",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
    "p14": "http://schemas.microsoft.com/office/powerpoint/2010/main",
    "ct": "http://schemas.openxmlformats.org/package/2006/content-types",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
    "a14": "http://schemas.microsoft.com/office/drawing/2010/main",
    # WordprocessingML (docx reader, Phase 3)
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "pic": "http://schemas.openxmlformats.org/drawingml/2006/picture",
    "wps": "http://schemas.microsoft.com/office/word/2010/wordprocessingShape",
    "v": "urn:schemas-microsoft-com:vml",     # legacy VML (w:pict / v:line / v:shape)
    "o": "urn:schemas-microsoft-com:office:office",
    "w10": "urn:schemas-microsoft-com:office:word",
}

EMU_PER_INCH = 914400
EMU_PER_PT = 12700

# 反向表：namespace-uri -> prefix，用于把 lxml 的 {uri}local 还原成 prefix:local
_URI_TO_PREFIX = {uri: prefix for prefix, uri in NS.items()}


def qn(tag: str) -> str:
    """'p:sp' -> '{namespace-uri}sp'（Clark notation），用于 lxml 标签比较/构造。"""
    prefix, _, local = tag.partition(":")
    if not local:  # 无前缀
        return prefix
    return "{%s}%s" % (NS[prefix], local)


def local_name(el: etree._Element) -> str:
    """返回元素的本地名（去掉命名空间）。"""
    return etree.QName(el).localname


def prefixed_name(el: etree._Element) -> str:
    """返回 'p:sp' 风格的带前缀名；未知命名空间回退到 '{uri}local'。"""
    q = etree.QName(el)
    prefix = _URI_TO_PREFIX.get(q.namespace)
    if prefix is None:
        # 未知命名空间：保留完整 Clark 记法，便于诚实记录 native_type
        return q.text
    return "%s:%s" % (prefix, q.localname)


def findall(el: etree._Element, path: str) -> List[etree._Element]:
    return el.findall(path, NS)


def find(el: etree._Element, path: str) -> Optional[etree._Element]:
    return el.find(path, NS)


def xpath(el: etree._Element, expr: str) -> list:
    """在 element 上执行 xpath，自动注入 NS 表。"""
    return el.xpath(expr, namespaces=NS)


def build_child_xpath(root_tag: str, parent_prefix_path: str, child: etree._Element,
                      siblings_before: dict) -> str:
    """为 spTree 的某个直接/嵌套子节点构造形如
    '/p:sld/p:cSld/p:spTree/p:sp[2]' 的 xpath。

    siblings_before: {prefixed_name: count_so_far(1-based index for this child)}。
    返回 parent_prefix_path + '/' + prefixed_name + '[index]'。
    """
    name = prefixed_name(child)
    idx = siblings_before.get(name, 0) + 1
    siblings_before[name] = idx
    return "%s/%s[%d]" % (parent_prefix_path, name, idx)


def to_int(value, default=None):
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default
