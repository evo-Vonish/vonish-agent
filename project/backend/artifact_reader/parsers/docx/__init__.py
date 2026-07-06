"""ArtifactIR DOCX 解析器（Phase 3 读回环，version 0.1.0）。

入口::

    from artifact_reader.parsers.docx.reader import parse_docx
    ir = parse_docx("report.docx")

与 parsers/pptx / parsers/xlsx 同构：page-first、零丢弃、借不到官方对象就走 opaque
兜底、绝不崩溃。docx 没有渲染前的固定分页，故按 Word **SECTION**（sectPr 边界）切分
为逻辑 page（单 section → 单 page）；element 携带文档序 z_index，bbox 为 null（流式
文档无绝对坐标）。详见 reader.py 模块 docstring。
"""
from __future__ import annotations

from .reader import parse_docx  # noqa: F401
