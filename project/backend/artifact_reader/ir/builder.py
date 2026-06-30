"""page-first 装配层（自建核心）。

职责：
- 持有正在构建的 artifact_ir dict（source / pages / issues）。
- 提供 add_element / add_page，维护 shape_id -> element_id 映射（供动画外键解析）。
- 完成后 finalize()：构建 global_index（仅导航/搜索，不载 content，呼应 G3），
  并把 element/page/issue 的引用关系收尾。

North Star：page_index 优先；global_index 只放 id/type/page_index/label + 搜索用 text，
不放任何 element content（runs/cells/series/data_url）。
"""
from __future__ import annotations

from typing import Dict, List, Optional

from .issues import IssueSink

ARTIFACT_IR_VERSION = "0.1.0"
PARSER_VERSION = "artifact_reader/0.1.0"


class IRBuilder:
    def __init__(self, source: dict):
        self.source = source
        self.issues = IssueSink()
        self.pages: List[dict] = []
        # shape_id(int) -> element_id，按 page 分组（动画 spTgt@spid 解析用）
        self._shape_id_map: Dict[int, Dict[int, str]] = {}
        # element_id -> 用于 text_index 的搜索文本
        self._text_index_entries: List[dict] = []

    # ---- page 级 ----
    def new_page(self, page_index: int, page_type: str, page_ref: dict,
                 size: Optional[dict], transition: Optional[dict] = None,
                 title: Optional[str] = None, notes: Optional[str] = None) -> dict:
        page = {
            "page_index": page_index,
            "page_type": page_type,
            "page_ref": page_ref,
            "size": size,
            "transition": transition,
            "title": title,
            "notes": notes,
            "elements": [],
            "issues": [],
        }
        self.pages.append(page)
        self._shape_id_map.setdefault(page_index, {})
        return page

    def add_element(self, page: dict, element: dict,
                    search_text: Optional[str] = None,
                    shape_id: Optional[int] = None):
        """把 element 加入 page，登记 shape_id 映射与搜索文本。"""
        page["elements"].append(element)
        pidx = page["page_index"]
        if shape_id is not None:
            self._shape_id_map[pidx][int(shape_id)] = element["id"]
        if search_text:
            self._text_index_entries.append({
                "element_id": element["id"],
                "page_index": pidx,
                "text": search_text,
            })

    def element_id_for_shape(self, page_index: int, shape_id: int) -> Optional[str]:
        return self._shape_id_map.get(page_index, {}).get(int(shape_id))

    def link_issue(self, page: dict, element: dict, issue_id: str):
        """把一条 issue 同时挂到 element.issue_refs 与 page.issues。"""
        if issue_id not in element["issue_refs"]:
            element["issue_refs"].append(issue_id)
        if issue_id not in page["issues"]:
            page["issues"].append(issue_id)

    # ---- 收尾 ----
    def finalize(self) -> dict:
        global_index = self._build_global_index()
        return {
            "artifact_ir_version": ARTIFACT_IR_VERSION,
            "source": self.source,
            "pages": self.pages,
            "global_index": global_index,
            "issues": self.issues.all(),
            "semantic_chunks": [],
        }

    def _build_global_index(self) -> dict:
        by_id: Dict[str, dict] = {}
        by_type: Dict[str, List[str]] = {}
        counts: Dict[str, int] = {"pages": len(self.pages), "elements": 0}
        support_counts: Dict[str, int] = {}
        core_image = 0

        for page in self.pages:
            for el in page["elements"]:
                eid = el["id"]
                etype = el["type"]
                by_id[eid] = {
                    "page_index": page["page_index"],
                    "type": etype,
                    "label": el.get("label"),
                }
                by_type.setdefault(etype, []).append(eid)
                counts["elements"] += 1
                counts[etype] = counts.get(etype, 0) + 1
                sl = el["support_level"]
                support_counts[sl] = support_counts.get(sl, 0) + 1
                # core image 统计
                content = el.get("content") or {}
                if etype == "image" and content.get("embedded") is True:
                    core_image += 1

        counts["core_image"] = core_image
        for sl, n in support_counts.items():
            counts["support_%s" % sl] = n

        return {
            "by_id": by_id,
            "by_type": by_type,
            "text_index": self._text_index_entries,
            "counts": counts,
        }
