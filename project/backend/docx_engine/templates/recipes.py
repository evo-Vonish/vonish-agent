"""Built-in section templates.

A template is a *contract*: it declares which ``DocContent`` fields a
section reads and in what order they get appended to the element flow. Like
ppt_engine's layout recipes, this module never carries geometry — the actual
"append to flow" logic lives in ``templates/engine.py::TemplateBuilder``.

Per design spec §"内置模板": cover-page / toc-static / report-section /
three-line-table / figure-with-caption / letter-header / letter-body /
quote-block / code-block / closing-summary.
"""
from __future__ import annotations

from pydantic import BaseModel, Field


class SectionTemplate(BaseModel):
    id: str
    name: str
    category: str = "content"
    description: str = ""
    content_fields: list[str] = Field(default_factory=list)


BUILTIN_TEMPLATES: dict[str, SectionTemplate] = {
    "cover-page": SectionTemplate(
        id="cover-page", name="封面 Cover Page", category="cover",
        description="Designed opening page: visual page layer + editable title/subtitle/meta, with optional hero visual.",
        content_fields=["design_variant", "image", "chart", "diagram", "title", "subtitle", "author", "date", "meta", "caption"],
    ),
    "toc-static": SectionTemplate(
        id="toc-static", name="静态目录 Static TOC", category="toc",
        description="Static outline-style table of contents (no auto page numbers).",
        content_fields=["heading", "bullets"],
    ),
    "chapter-opener": SectionTemplate(
        id="chapter-opener", name="章节扉页 Chapter Opener", category="chapter",
        description="Designed chapter transition: visual page layer + editable chapter title/subtitle/meta.",
        content_fields=["design_variant", "title", "heading", "subtitle", "meta"],
    ),
    "report-section": SectionTemplate(
        id="report-section", name="报告正文 Report Section", category="content",
        description="Heading (any level) + paragraphs + optional bullets/numbered list.",
        content_fields=["heading", "heading_level", "paragraphs", "bullets", "numbered"],
    ),
    "three-line-table": SectionTemplate(
        id="three-line-table", name="三线表 Three-line Table", category="data",
        description="Optional heading + a three-line-bordered table with caption.",
        content_fields=["heading", "table", "caption"],
    ),
    "figure-with-caption": SectionTemplate(
        id="figure-with-caption", name="配图 Figure with Caption", category="data",
        description="Inline image (or matplotlib chart/diagram) + auto-numbered caption.",
        content_fields=["heading", "image", "chart", "diagram", "caption"],
    ),
    "letter-header": SectionTemplate(
        id="letter-header", name="信头 Letter Header", category="letter",
        description="Letterhead block: recipient/date meta, no heading ladder.",
        content_fields=["meta", "date"],
    ),
    "letter-body": SectionTemplate(
        id="letter-body", name="信件正文 Letter Body", category="letter",
        description="Paragraphs + signature block, right-aligned closing.",
        content_fields=["paragraphs", "signature_block"],
    ),
    "quote-block": SectionTemplate(
        id="quote-block", name="引用 Quote Block", category="content",
        description="Indented quote paragraph + attribution line.",
        content_fields=["quote", "quote_author"],
    ),
    "code-block": SectionTemplate(
        id="code-block", name="代码块 Code Block", category="content",
        description="Monospace code block with optional annotation.",
        content_fields=["code"],
    ),
    "closing-summary": SectionTemplate(
        id="closing-summary", name="结语 Closing Summary", category="closing",
        description="Designed closing page: visual page layer + editable synthesis and optional final visual.",
        content_fields=["design_variant", "heading", "paragraphs", "image", "chart", "diagram", "caption"],
    ),
}
