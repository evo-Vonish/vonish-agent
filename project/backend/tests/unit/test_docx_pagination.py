"""Unit tests for docx_engine pagination behaviour.

Regression tests for the "one table / one paragraph per page" defect: the
renderer used to call ``doc.add_section()`` (WD_SECTION.NEW_PAGE == a forced
page break) for EVERY DocIR section after the first, so agents emitting a
report as many small sections got a page break between each of them. The fix
groups DocIR sections by page-setup/header-footer signature: only a setup
CHANGE starts a new Word section; identical-setup sections flow continuously.
Intended breaks (cover page, static TOC) are now explicit PAGE_BREAK elements
emitted by the templates.

Run from ``F:/Projects/VonishAgent/project/backend``::

    .venv/Scripts/python.exe -m pytest tests/unit/test_docx_pagination.py -q
"""
from __future__ import annotations

import re
import zipfile

from docx_engine.engine import build_ir_only, generate_document
from docx_engine.registry import get_theme_registry
from docx_engine.renderer import render_docx
from docx_engine.schema import (
    DocElement,
    DocIR,
    ElementRole,
    ElementType,
    PageSetup,
    Section,
    TextRun,
)


def _document_xml(docx_path) -> str:
    with zipfile.ZipFile(str(docx_path)) as zf:
        return zf.read("word/document.xml").decode("utf-8")


def _count_sectpr(xml: str) -> int:
    # matches <w:sectPr> and <w:sectPr ...>; sectPrChange is never emitted here
    return len(re.findall(r"<w:sectPr[ >]", xml))


def _count_page_breaks(xml: str) -> int:
    return len(re.findall(r'<w:br [^>]*w:type="page"', xml))


def _body_section(idx: int, *, with_table: bool = False) -> dict:
    content: dict = {
        "heading": f"第{idx}章 分析",
        "paragraphs": [f"这是第{idx}章的正文段落，用于验证连续排版。"],
    }
    if with_table:
        content["table"] = {
            "rows": [["指标", "数值"], ["覆盖率", f"{90 + idx}%"]],
            "has_header_row": True,
        }
    return {"template_id": "report-section", "content": content}


class TestContinuousFlow:
    def test_same_setup_sections_share_one_word_section(self, tmp_path):
        """4 report-sections with identical page setup -> exactly one
        <w:sectPr> and zero forced page breaks: content flows continuously."""
        out = tmp_path / "flow.docx"
        result = generate_document(
            {
                "title": "连续排版测试",
                "theme_id": "academic-report",
                "sections": [_body_section(i, with_table=(i == 2)) for i in range(1, 5)],
            },
            out,
        )
        assert result.section_count == 4
        xml = _document_xml(out)
        assert _count_sectpr(xml) == 1, "same-setup sections must share one Word section"
        assert _count_page_breaks(xml) == 0, "body sections must not force page breaks"

    def test_distinct_page_setups_get_distinct_word_sections(self, tmp_path):
        """A landscape section between two portrait ones -> 3 Word sections
        (setup changes portrait->landscape->portrait)."""
        theme = get_theme_registry().get("academic-report")

        def _para_section(sid: str, orientation: str) -> Section:
            return Section(
                section_id=sid,
                page=PageSetup(orientation=orientation),
                elements=[DocElement(
                    element_id=f"{sid}.p-1", role=ElementRole.BODY,
                    type=ElementType.PARAGRAPH, text=sid,
                    runs=[TextRun(text=f"section {sid}")],
                )],
            )

        ir = DocIR(doc_id="mixed", theme_id=theme.theme_id, sections=[
            _para_section("a", "portrait"),
            _para_section("b", "landscape"),
            _para_section("c", "portrait"),
        ])
        out = tmp_path / "mixed.docx"
        render_docx(ir, theme, out)
        xml = _document_xml(out)
        assert _count_sectpr(xml) == 3


class TestExplicitCoverTocBreaks:
    def test_cover_ir_ends_with_page_break(self):
        ir = build_ir_only({
            "title": "报告",
            "theme_id": "academic-report",
            "sections": [
                {"template_id": "cover-page",
                 "content": {"title": "年度报告", "author": "研究组", "date": "2026-07"}},
                {"template_id": "toc-static",
                 "content": {"heading": "目录", "bullets": ["第一章", "第二章"]}},
                _body_section(1),
            ],
        })
        cover, toc, body = ir.sections
        assert cover.elements and cover.elements[-1].type == ElementType.PAGE_BREAK
        assert toc.elements and toc.elements[-1].type == ElementType.PAGE_BREAK
        assert all(el.type != ElementType.PAGE_BREAK for el in body.elements)

    def test_cover_and_toc_break_only_where_intended(self, tmp_path):
        """cover + toc + 3 body chapters -> one Word section, and exactly the
        two intended page breaks (after the cover, after the TOC)."""
        out = tmp_path / "report.docx"
        generate_document(
            {
                "title": "分章报告",
                "theme_id": "academic-report",
                "sections": [
                    {"template_id": "cover-page",
                     "content": {"title": "分章报告", "subtitle": "验证版"}},
                    {"template_id": "toc-static",
                     "content": {"heading": "目录", "bullets": ["第1章", "第2章", "第3章"]}},
                    _body_section(1),
                    _body_section(2, with_table=True),
                    _body_section(3),
                ],
            },
            out,
        )
        xml = _document_xml(out)
        assert _count_sectpr(xml) == 1
        assert _count_page_breaks(xml) == 2, (
            "exactly two explicit breaks expected: cover->toc and toc->body")

    def test_empty_cover_emits_no_stray_break(self):
        """A cover with no content must not emit a lone PAGE_BREAK (would
        render a blank page and trip the empty-section validator check)."""
        ir = build_ir_only({
            "title": "",
            "theme_id": "academic-report",
            "sections": [
                {"template_id": "cover-page", "content": {}},
                _body_section(1),
            ],
        })
        assert ir.sections[0].elements == []
