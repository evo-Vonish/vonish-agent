"""ArtifactIR PPTX 解析器 MVP（version 0.1.0）。

入口：
    from artifact_reader.parsers.pptx.reader import parse_pptx
    ir = parse_pptx("deck.pptx")
Agent 工具：
    from artifact_reader.agent_tools.tools import inspect, read_page, read_object, search_text
"""
from .parsers.pptx.reader import parse_pptx  # noqa: F401

__version__ = "0.1.0"
