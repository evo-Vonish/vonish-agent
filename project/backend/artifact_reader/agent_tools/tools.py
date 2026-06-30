"""Agent 工具层（按完整 schema 设计，四种 page_type 通用）。

保证 Agent 永不一次吞下整个 JSON：
- inspect：只返回摘要（source/page_count/每页元信息/counts/support 分布/issue 摘要），
  绝不返回任何 element content（A8：无 runs/cells/series/data_url）。
- read_page：返回该页完整对象。
- read_object：按 id 跨页查单个 element（不存在返回 None）。
- search_text：在 global_index.text_index 上匹配，返回 [{element_id,page_index,snippet}]。

设计约束：不写任何 page_type=="slide" 之类的格式硬编码分支（为 DOCX/XLSX/PDF 预留）。
"""
from __future__ import annotations

from typing import List, Optional


def inspect(ir: dict) -> dict:
    """文档级摘要，不含任何 element content。"""
    pages_summary = []
    for page in ir.get("pages", []):
        pages_summary.append({
            "page_index": page.get("page_index"),
            "page_type": page.get("page_type"),
            "title": page.get("title"),
            "element_count": len(page.get("elements", [])),
            "has_notes": bool(page.get("notes")),
            "issue_count": len(page.get("issues", [])),
        })

    # support_level 分布
    support_dist = {}
    for page in ir.get("pages", []):
        for el in page.get("elements", []):
            sl = el.get("support_level")
            support_dist[sl] = support_dist.get(sl, 0) + 1

    # issues 按 code 计数
    issue_by_code = {}
    for issue in ir.get("issues", []):
        code = issue.get("code")
        issue_by_code[code] = issue_by_code.get(code, 0) + 1

    gi = ir.get("global_index", {})
    return {
        "source": ir.get("source"),
        "page_count": len(ir.get("pages", [])),
        "pages": pages_summary,
        "counts": gi.get("counts", {}),
        "support_distribution": support_dist,
        "issues_summary": issue_by_code,
        "issue_total": len(ir.get("issues", [])),
    }


def read_page(ir: dict, page_index: int) -> Optional[dict]:
    """返回该页完整对象（含 elements）。越界返回 None。"""
    for page in ir.get("pages", []):
        if page.get("page_index") == page_index:
            return page
    return None


def read_object(ir: dict, element_id: str) -> Optional[dict]:
    """跨页按 id 查单个 element。用 global_index.by_id 定位页再取。不存在返回 None。"""
    by_id = ir.get("global_index", {}).get("by_id", {})
    entry = by_id.get(element_id)
    if entry is None:
        return None
    page = read_page(ir, entry.get("page_index"))
    if page is None:
        return None
    for el in page.get("elements", []):
        if el.get("id") == element_id:
            return el
    return None


def search_text(ir: dict, query: str) -> List[dict]:
    """在 global_index.text_index 上匹配，返回 [{element_id,page_index,snippet}]。"""
    if not query:
        return []
    q = query.lower()
    results = []
    for entry in ir.get("global_index", {}).get("text_index", []):
        text = entry.get("text") or ""
        if q in text.lower():
            idx = text.lower().find(q)
            start = max(0, idx - 20)
            snippet = text[start:idx + len(query) + 20]
            results.append({
                "element_id": entry.get("element_id"),
                "page_index": entry.get("page_index"),
                "snippet": snippet,
            })
    return results
