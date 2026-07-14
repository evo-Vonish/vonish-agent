"""Regression tests for editable DOCX pages with visual backdrops."""
from __future__ import annotations

import zipfile
from io import BytesIO

from PIL import Image

from docx_engine.engine import build_ir_only, generate_document
from docx_engine.page_design import render_page_design_png
from docx_engine.registry import get_theme_registry
from docx_engine.renderer import render_docx
from docx_engine.schema import DocElement, DocIR, ElementRole, ElementType, PageDesign, PageSetup, Section, TextRun


def test_cover_and_closing_get_visual_page_layers():
    ir = build_ir_only({
        "title": "视觉化文档",
        "theme_id": "business-formal",
        "sections": [
            {"template_id": "cover-page", "content": {"title": "视觉化文档"}},
            {"template_id": "report-section", "content": {"heading": "正文", "paragraphs": ["内容"]}},
            {"template_id": "closing-summary", "content": {"heading": "结语", "paragraphs": ["完成"]}},
        ],
    })
    assert ir.sections[0].elements[0].type == ElementType.PAGE_DESIGN
    assert ir.sections[0].elements[1].type == ElementType.SPACER
    assert ir.sections[-1].elements[0].type == ElementType.PAGE_DESIGN


def test_chapter_opener_uses_a_design_layer_and_owns_its_page():
    ir = build_ir_only({
        "title": "章节扉页",
        "sections": [{
            "template_id": "chapter-opener",
            "content": {"heading": "第一章", "subtitle": "问题定义", "design_variant": "gallery"},
        }],
    })
    elements = ir.sections[0].elements
    assert elements[0].type == ElementType.PAGE_DESIGN
    assert elements[-1].type == ElementType.PAGE_BREAK


def test_designed_bookends_render_as_anchored_images(tmp_path):
    out = tmp_path / "designed.docx"
    generate_document({
        "title": "视觉化文档",
        "theme_id": "academic-report",
        "sections": [
            {"template_id": "cover-page", "content": {"title": "视觉化文档", "design_variant": "technical"}},
            {"template_id": "report-section", "content": {"heading": "正文", "paragraphs": ["内容"]}},
            {"template_id": "closing-summary", "content": {"heading": "结语", "paragraphs": ["完成"]}},
        ],
    }, out)
    with zipfile.ZipFile(out) as archive:
        xml = archive.read("word/document.xml").decode("utf-8")
        media = [name for name in archive.namelist() if name.startswith("word/media/")]
    assert "wp:anchor" in xml
    assert len(media) >= 2


def test_direct_font_writes_both_cjk_and_latin_slots(tmp_path):
    out = tmp_path / "fonts.docx"
    ir = DocIR(sections=[Section(
        section_id="font-test",
        elements=[DocElement(
            element_id="font-test.text", role=ElementRole.BODY,
            type=ElementType.PARAGRAPH,
            runs=[TextRun(text="中文 English", fontFamily="Noto Serif SC")],
        )],
    )])
    render_docx(ir, get_theme_registry().get("academic-report"), out)
    with zipfile.ZipFile(out) as archive:
        xml = archive.read("word/document.xml").decode("utf-8")
    assert 'w:eastAsia="Noto Serif SC"' in xml
    assert 'w:ascii="Noto Serif SC"' in xml


def test_all_canvas_templates_render_full_page_backgrounds():
    theme = get_theme_registry().get("academic-report")
    expected = {
        "cover-editorial": "cover",
        "chapter-brief": "chapter",
        "closing-impact": "closing",
    }
    for template_id, kind in expected.items():
        png = render_page_design_png(
            design=PageDesign(kind=kind, template_id=template_id),
            theme=theme,
            page=PageSetup(),
        )
        with Image.open(BytesIO(png)) as image:
            assert image.size == (1240, 1754)
            assert image.getbbox() is not None
