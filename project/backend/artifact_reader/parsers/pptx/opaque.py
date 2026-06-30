"""未知/兜底对象：AlternateContent / SmartArt / 媒体 / OLE / 未知 native_type。

铁律（A1）：遍历 spTree 每个直接子节点必产恰好一个 element，绝不静默丢弃。
本模块提供针对各类“python-pptx 看不见或抛错”的节点的兜底构造器。
"""
from __future__ import annotations

from typing import Optional, Tuple

from ...ir import issues as I
from ...ir import support as S
from ...ooxml.xml_utils import (NS, find, findall, local_name, prefixed_name,
                                 to_int, xpath)


def graphic_data_uri(el) -> Optional[str]:
    """取 graphicFrame 内 a:graphicData@uri，用于判定 chart/table/diagram/ole/media。"""
    gd = find(el, ".//a:graphic/a:graphicData")
    if gd is None:
        return None
    return gd.get("uri")


def is_smartart(el) -> bool:
    uri = graphic_data_uri(el)
    return uri is not None and "diagram" in uri


def is_chart_frame(el) -> bool:
    uri = graphic_data_uri(el)
    return uri is not None and uri.endswith("/chart")


def is_table_frame(el) -> bool:
    uri = graphic_data_uri(el)
    return uri is not None and uri.endswith("/table")


def is_ole_frame(el) -> bool:
    uri = graphic_data_uri(el)
    return uri is not None and "ole" in uri.lower()


def has_media(el) -> bool:
    """检测 p14:media / a:videoFile / a:audioFile（视频/音频）。"""
    if find(el, ".//p14:media") is not None:
        return True
    if find(el, ".//a:videoFile") is not None or find(el, ".//a:audioFile") is not None:
        return True
    return False


def extract_smartart_text(package, slide_part: str, el):
    """从 diagrams/dataN.xml 提取节点文本+层级（dgm:）。

    通过 graphicFrame 内的 dsp/dgm 关系定位 data part。返回 (nodes, data_part_name) 或 (None, None)。
    """
    # graphicFrame 的 dgm relIds 在 a:graphicData/dgm:relIds@r:dm
    rel_ids = find(el, ".//*[@{http://schemas.openxmlformats.org/officeDocument/2006/relationships}dm]")
    data_part = None
    if rel_ids is not None:
        dm = rel_ids.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}dm")
        if dm:
            rels = package.rels_for(slide_part)
            if dm in rels:
                data_part = package.resolve_target(slide_part, rels[dm]["target"])
    # 兜底：扫描 slide rels 找含 diagrams/data 的 target
    if data_part is None:
        for rid, info in package.rels_for(slide_part).items():
            tgt = info.get("target") or ""
            if "diagrams/data" in tgt:
                data_part = package.resolve_target(slide_part, tgt)
                break
    if data_part is None:
        return None, None
    root = package.read_xml(data_part)
    if root is None:
        return None, data_part
    nodes = []
    # dgm:ptLst/dgm:pt[@type='node']/dgm:t//a:t
    for pt in findall(root, ".//dgm:pt"):
        ptype = pt.get("type")
        if ptype not in (None, "node"):
            continue
        texts = [t.text for t in findall(pt, ".//a:t") if t.text]
        if texts:
            nodes.append({"text": "".join(texts), "level": 1})
    if not nodes:
        return None, data_part
    return nodes, data_part


def alternate_content_branch(el):
    """对 mc:AlternateContent：优先取 mc:Choice，失败取 mc:Fallback。

    返回 (branch_element, branch_name) 或 (None, None)。
    """
    choice = find(el, "mc:Choice")
    if choice is not None and len(choice):
        return choice, "Choice"
    fallback = find(el, "mc:Fallback")
    if fallback is not None and len(fallback):
        return fallback, "Fallback"
    return None, None
