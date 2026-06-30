"""OPC 包访问：zip 打开、[Content_Types].xml、_rels 解析、按 part 名取原始 XML。

只读。绝不写回（任务书 §4 铁律：只读不写 pptx）。
"""
from __future__ import annotations

import hashlib
import os
import zipfile
from typing import Dict, Optional

from lxml import etree

from .xml_utils import NS


class OPCPackage:
    """对 .pptx（OPC zip）的轻量只读封装，供原始 XML 解析层使用。"""

    def __init__(self, path: str):
        self.path = path
        with open(path, "rb") as f:
            self._bytes = f.read()
        self.size_bytes = len(self._bytes)
        self.bytes_sha256 = hashlib.sha256(self._bytes).hexdigest()
        self._zip = zipfile.ZipFile(path, "r")
        self._names = set(self._zip.namelist())
        self._xml_cache: Dict[str, etree._Element] = {}

    # ---- 原始字节/XML 访问 ----
    def has_part(self, part_name: str) -> bool:
        return part_name in self._names

    def read_bytes(self, part_name: str) -> Optional[bytes]:
        if part_name not in self._names:
            return None
        return self._zip.read(part_name)

    def read_xml(self, part_name: str) -> Optional[etree._Element]:
        """读取并缓存某 part 的 XML 根元素。失败/不存在返回 None。"""
        if part_name in self._xml_cache:
            return self._xml_cache[part_name]
        if part_name not in self._names:
            return None
        try:
            root = etree.fromstring(self._zip.read(part_name))
        except etree.XMLSyntaxError:
            return None
        self._xml_cache[part_name] = root
        return root

    # ---- 关系解析 ----
    def rels_for(self, part_name: str) -> Dict[str, dict]:
        """返回某 part 的关系表 {rId: {"type":..., "target":..., "mode":...}}。

        _rels 路径：dir/_rels/<base>.rels。target 相对该 part 目录。
        """
        directory, base = os.path.split(part_name)
        rels_part = "%s/_rels/%s.rels" % (directory, base) if directory else "_rels/%s.rels" % base
        root = self.read_xml(rels_part)
        result: Dict[str, dict] = {}
        if root is None:
            return result
        for rel in root.findall("rel:Relationship", NS):
            rid = rel.get("Id")
            result[rid] = {
                "type": rel.get("Type"),
                "target": rel.get("Target"),
                "mode": rel.get("TargetMode", "Internal"),
            }
        return result

    def resolve_target(self, part_name: str, target: str) -> str:
        """把某 part 的相对 rel target 归一成 zip 内绝对 part 名（去掉 ../）。"""
        directory = os.path.dirname(part_name)
        joined = os.path.normpath(os.path.join(directory, target))
        return joined.replace(os.sep, "/").lstrip("/")

    def content_types(self) -> Dict[str, str]:
        """返回 [Content_Types].xml 的 part->content_type 映射（仅 Override，够用）。"""
        root = self.read_xml("[Content_Types].xml")
        result: Dict[str, str] = {}
        if root is None:
            return result
        for ov in root.findall("ct:Override", NS):
            result[ov.get("PartName", "").lstrip("/")] = ov.get("ContentType")
        return result

    def close(self):
        try:
            self._zip.close()
        except Exception:
            pass
