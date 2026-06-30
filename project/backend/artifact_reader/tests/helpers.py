"""测试 helper：用源 XML 当裁判（不信解析器自报数字）。"""
from __future__ import annotations

import os
import zipfile

from lxml import etree

from artifact_reader.ooxml.xml_utils import NS

FILES_DIR = os.path.join(os.path.dirname(__file__), "files")

# spTree 直接子节点中算作“一个 element”的标签（与 reader.iter_sptree_children 一致）
_SKIP = {"nvGrpSpPr", "grpSpPr"}


def fixture(name: str) -> str:
    return os.path.join(FILES_DIR, name)


def count_sptree_top_children(pptx_path: str, slide_no: int) -> int:
    """用 lxml 独立复算某 slide 的 spTree 顶层（直接）子节点数（A1 裁判）。

    跳过 nvGrpSpPr/grpSpPr 容器元数据；其余直接子节点（sp/pic/graphicFrame/grpSp/
    cxnSp/mc:AlternateContent/...）各算一个。
    """
    part = "ppt/slides/slide%d.xml" % slide_no
    with zipfile.ZipFile(pptx_path) as z:
        root = etree.fromstring(z.read(part))
    sptree = root.find(".//p:cSld/p:spTree", NS)
    n = 0
    for child in sptree:
        ln = etree.QName(child).localname
        if ln in _SKIP:
            continue
        n += 1
    return n


def xpath_resolves(pptx_path: str, part: str, xpath_expr: str) -> bool:
    """在源 XML part 上执行 element 的 provenance.xpath，确认能定位到节点（A4）。"""
    with zipfile.ZipFile(pptx_path) as z:
        if part not in z.namelist():
            return False
        root = etree.fromstring(z.read(part))
    tree = root.getroottree()
    try:
        nodes = tree.xpath(xpath_expr, namespaces=NS)
    except etree.XPathEvalError:
        return False
    return len(nodes) > 0
