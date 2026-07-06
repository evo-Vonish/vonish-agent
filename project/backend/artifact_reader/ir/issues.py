"""issue 工厂 + code 常量（报告 §10.4 taxonomy）。

IssueSink 收集全局 issues 并分配确定性 id（issue_1, issue_2 ...）。每条 issue 带
真实 provenance（part+xpath），element 通过 issue_refs 引用其 id（A3：无悬空引用）。
"""
from __future__ import annotations

from typing import List, Optional

from .ids import issue_id

# ---- code 常量（报告 §10.4 + 任务书各步指定）----
ANIMATION_PARTIAL = "ANIMATION_PARTIAL"
CHART_VALUE_FROM_CACHE = "CHART_VALUE_FROM_CACHE"
CHART_DATA_UNRESOLVED = "CHART_DATA_UNRESOLVED"
ALTERNATE_CONTENT_FALLBACK = "ALTERNATE_CONTENT_FALLBACK"
SMARTART_NOT_EXPANDED = "SMARTART_NOT_EXPANDED"
UNKNOWN_NATIVE_TYPE = "UNKNOWN_NATIVE_TYPE"
PART_PARSE_FAILED = "PART_PARSE_FAILED"
MEDIA_DETECTED = "MEDIA_DETECTED"
EMBEDDED_OBJECT_SKIPPED = "EMBEDDED_OBJECT_SKIPPED"
IMAGE_PAYLOAD_SKIPPED = "IMAGE_PAYLOAD_SKIPPED"
BBOX_UNAVAILABLE = "BBOX_UNAVAILABLE"
RELATION_UNRESOLVED = "RELATION_UNRESOLVED"
OCR_OFF = "OCR_OFF"
GROUP_CHILD_COORD_PARTIAL = "GROUP_CHILD_COORD_PARTIAL"
STYLE_NOT_RESOLVED = "STYLE_NOT_RESOLVED"
NO_CORE_IMAGE = "NO_CORE_IMAGE"
WORKBOOK_NAMED_RANGES = "WORKBOOK_NAMED_RANGES"
# docx reader (Phase 3)
PAGE_BREAK_DETECTED = "PAGE_BREAK_DETECTED"
DRAWING_PARTIAL = "DRAWING_PARTIAL"
SECTION_PROPS = "SECTION_PROPS"

SEVERITY_INFO = "info"
SEVERITY_WARNING = "warning"
SEVERITY_ERROR = "error"


class IssueSink:
    """收集 issues，分配确定性 id，并把 page_index 同步到对应 page 的 issues[]。"""

    def __init__(self):
        self._issues: List[dict] = []
        self._seq = 0

    def add(self, code: str, message: str, severity: str = SEVERITY_WARNING,
            page_index: Optional[int] = None, element_id: Optional[str] = None,
            provenance: Optional[dict] = None) -> str:
        self._seq += 1
        iid = issue_id(self._seq)
        self._issues.append({
            "id": iid,
            "severity": severity,
            "code": code,
            "message": message,
            "page_index": page_index,
            "element_id": element_id,
            "provenance": provenance,
        })
        return iid

    def all(self) -> List[dict]:
        return self._issues
