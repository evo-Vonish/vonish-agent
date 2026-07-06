"""ArtifactIR XLSX 解析器（Phase 3 读回环，version 0.1.0）。

入口：
    from artifact_reader.parsers.xlsx.reader import parse_xlsx
    ir = parse_xlsx("workbook.xlsx")

与 parsers/pptx 同构：page-first、零丢弃、借不到官方对象就走 opaque 兜底、不崩溃。
详见 reader.py 模块 docstring。
"""
from __future__ import annotations

from .reader import parse_xlsx  # noqa: F401
