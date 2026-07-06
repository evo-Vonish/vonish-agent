"""ArtifactIR 解析器（version 0.1.0）。

入口：
    from artifact_reader.parsers.pptx.reader import parse_pptx
    ir = parse_pptx("deck.pptx")

    from artifact_reader.parsers.xlsx.reader import parse_xlsx
    ir = parse_xlsx("workbook.xlsx")

    from artifact_reader.parsers.docx.reader import parse_docx
    ir = parse_docx("report.docx")
Agent 工具：
    from artifact_reader.agent_tools.tools import inspect, read_page, read_object, search_text
"""
from .parsers.docx.reader import parse_docx  # noqa: F401
from .parsers.pptx.reader import parse_pptx  # noqa: F401
from .parsers.xlsx.reader import parse_xlsx  # noqa: F401

__version__ = "0.1.0"
