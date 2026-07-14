"""Template algorithm: (template + theme + content) -> appended DocElements.

Mirrors ppt_engine's ``layouts/engine.py::LayoutBuilder`` philosophy but for a
*flowing* document: there is no spatial reasoning here (no x/y/w/h to solve
for) — ``TemplateBuilder`` only decides WHAT elements to append and in what
ORDER, never WHERE on a page. Word handles pagination/reflow entirely on its
own (design spec "核心立场").
"""
from __future__ import annotations

from ..schema import (
    ChartContent,
    CodeContentSpec,
    DiagramContent,
    DocContent,
    DocDesignSpec,
    DocElement,
    DocIR,
    DocSectionSpec,
    DocTheme,
    ElementRole,
    ElementType,
    HeaderFooterSpec,
    ImageContent,
    ListMeta,
    PageSetup,
    ParagraphStyle,
    PageDesign,
    Section,
    Spacer,
    TableCell,
    TableContent,
    TableContentSpec,
    TextRun,
)
from ..registry import get_template_registry, get_theme_registry


class TemplateBuilder:
    """Helper that appends DocElements to a section's flow."""

    def __init__(self, theme: DocTheme, section_id: str):
        self.theme = theme
        self.section_id = section_id
        self._n = 0
        self.elements: list[DocElement] = []

    def _id(self, role: str) -> str:
        self._n += 1
        return f"{self.section_id}.{role}-{self._n}"

    # -- primitives ----------------------------------------------------
    def heading(self, text: str, level: int = 1) -> DocElement | None:
        text = (text or "").strip()
        if not text:
            return None
        level = max(1, min(4, int(level or 1)))
        role = {1: ElementRole.H1, 2: ElementRole.H2,
                3: ElementRole.H3, 4: ElementRole.H4}[level]
        hstyle = self.theme.headings.get(level) or self.theme.headings.get(
            max(self.theme.headings) if self.theme.headings else 1)
        color = hstyle.color if hstyle else self.theme.tokens.heading
        style = ParagraphStyle(
            fontSizePt=hstyle.fontSizePt if hstyle else 16.0,
            fontFamilyEast=self.theme.fonts.heading_east_primary(),
            fontFamilyWest=self.theme.fonts.heading_west_primary(),
            lineSpacing=1.15, firstLineIndentChars=0.0,
            spaceBeforePt=hstyle.spaceBeforePt if hstyle else 12.0,
            spaceAfterPt=hstyle.spaceAfterPt if hstyle else 6.0,
            align="left",
        )
        el = DocElement(
            element_id=self._id(f"h{level}"), role=role, type=ElementType.HEADING,
            text=text, heading_level=level,
            runs=[TextRun(text=text, bold=hstyle.bold if hstyle else True, color=color)],
            style=style,
        )
        self.elements.append(el)
        return el

    def title(self, text: str, role: ElementRole = ElementRole.TITLE) -> DocElement | None:
        text = (text or "").strip()
        if not text:
            return None
        size = 26.0 if role == ElementRole.TITLE else 15.0
        style = ParagraphStyle(
            fontSizePt=size, fontFamilyEast=self.theme.fonts.heading_east_primary(),
            fontFamilyWest=self.theme.fonts.heading_west_primary(),
            lineSpacing=1.2, firstLineIndentChars=0.0,
            spaceBeforePt=6.0, spaceAfterPt=10.0, align="center",
        )
        el = DocElement(
            element_id=self._id(role.value), role=role, type=ElementType.PARAGRAPH,
            text=text,
            runs=[TextRun(text=text, bold=True, color=self.theme.tokens.heading)],
            style=style,
        )
        self.elements.append(el)
        return el

    def page_design(self, *, kind: str, variant: str = "editorial",
                    canvas: PageDesign | None = None) -> DocElement:
        safe_kind = kind if kind in ("cover", "closing", "chapter") else "cover"
        template_by_kind = {
            "cover": "cover-editorial",
            "chapter": "chapter-brief",
            "closing": "closing-impact",
        }
        if canvas is None:
            design = PageDesign(
                kind=safe_kind,
                variant=variant if variant in ("editorial", "dossier", "technical", "gallery") else "editorial",
                template_id=template_by_kind[safe_kind],
            )
        else:
            # The section template owns the page's semantic role. This avoids
            # a closing template accidentally inheriting a cover CanvasPage.
            design = canvas.model_copy(update={"kind": safe_kind})
            if not design.template_id or design.template_id == "cover-editorial":
                design.template_id = template_by_kind[safe_kind]
        el = DocElement(
            element_id=self._id("page-design"), role=ElementRole.FIGURE,
            type=ElementType.PAGE_DESIGN, page_design=design,
        )
        self.elements.append(el)
        return el

    def spacer(self, height_pt: float) -> DocElement:
        el = DocElement(
            element_id=self._id("spacer"), role=ElementRole.BODY,
            type=ElementType.SPACER, spacer=Spacer(heightPt=max(0.0, height_pt)),
        )
        self.elements.append(el)
        return el

    def paragraph(self, text: str, role: ElementRole = ElementRole.BODY,
                  align: str | None = None) -> DocElement | None:
        text = (text or "").strip()
        if not text:
            return None
        base = self.theme.body
        style = ParagraphStyle(
            fontSizePt=base.fontSizePt,
            fontFamilyEast=self.theme.fonts.body_east_primary(),
            fontFamilyWest=self.theme.fonts.body_west_primary(),
            lineSpacing=base.lineSpacing,
            firstLineIndentChars=base.firstLineIndentChars,
            spaceBeforePt=base.spaceBeforePt, spaceAfterPt=base.spaceAfterPt,
            align=align or base.align,
        )
        el = DocElement(
            element_id=self._id("p"), role=role, type=ElementType.PARAGRAPH,
            text=text, runs=[TextRun(text=text, color=self.theme.tokens.text)],
            style=style,
        )
        self.elements.append(el)
        return el

    def paragraphs(self, texts: list[str], role: ElementRole = ElementRole.BODY) -> None:
        for t in texts or []:
            self.paragraph(t, role=role)

    def list_items(self, items: list[str], *, ordered: bool = False, level: int = 0) -> None:
        role = ElementRole.NUMBERED if ordered else ElementRole.BULLET
        base = self.theme.body
        for t in items or []:
            t = (t or "").strip()
            if not t:
                continue
            style = ParagraphStyle(
                fontSizePt=base.fontSizePt,
                fontFamilyEast=self.theme.fonts.body_east_primary(),
                fontFamilyWest=self.theme.fonts.body_west_primary(),
                lineSpacing=base.lineSpacing, firstLineIndentChars=0.0,
                spaceBeforePt=0.0, spaceAfterPt=4.0, align="left",
            )
            el = DocElement(
                element_id=self._id("li"), role=role, type=ElementType.LIST_ITEM,
                text=t, runs=[TextRun(text=t, color=self.theme.tokens.text)],
                style=style, list_meta=ListMeta(ordered=ordered, level=level),
            )
            self.elements.append(el)

    def table(self, spec: TableContentSpec | None) -> DocElement | None:
        if spec is None or not spec.rows:
            return None
        rows: list[list[TableCell]] = []
        for raw_row in spec.rows:
            row: list[TableCell] = []
            for raw_cell in raw_row:
                if isinstance(raw_cell, TableCell):
                    row.append(raw_cell)
                elif isinstance(raw_cell, dict):
                    text = str(raw_cell.get("text", ""))
                    row.append(TableCell(
                        text=text, runs=[TextRun(text=text)],
                        colspan=int(raw_cell.get("colspan", 1) or 1),
                        rowspan=int(raw_cell.get("rowspan", 1) or 1),
                        align=raw_cell.get("align", "left"),
                    ))
                else:
                    text = str(raw_cell)
                    row.append(TableCell(text=text, runs=[TextRun(text=text)]))
            rows.append(row)
        table_content = TableContent(
            rows=rows, col_widths_pct=list(spec.col_widths_pct or []),
            has_header_row=spec.has_header_row, caption=spec.caption or "",
        )
        el = DocElement(
            element_id=self._id("tbl"), role=ElementRole.TABLE_BODY_ROW,
            type=ElementType.TABLE, table=table_content,
        )
        self.elements.append(el)
        if spec.caption:
            self.caption(spec.caption, role=ElementRole.TABLE_CAPTION)
        return el

    def image(self, image: ImageContent | None) -> DocElement | None:
        if image is None or not (image.path or image.asset_ref):
            return None
        el = DocElement(
            element_id=self._id("img"), role=ElementRole.FIGURE,
            type=ElementType.IMAGE, image=image,
        )
        self.elements.append(el)
        if image.caption:
            self.caption(image.caption, role=ElementRole.FIGURE_CAPTION)
        return el

    def chart(self, chart: ChartContent | None) -> DocElement | None:
        if chart is None or not chart.series:
            return None
        el = DocElement(
            element_id=self._id("chart"), role=ElementRole.CHART,
            type=ElementType.CHART, chart=chart,
        )
        self.elements.append(el)
        if chart.caption:
            self.caption(chart.caption, role=ElementRole.FIGURE_CAPTION)
        return el

    def diagram(self, diagram: DiagramContent | None) -> DocElement | None:
        if diagram is None or not diagram.nodes:
            return None
        el = DocElement(
            element_id=self._id("diagram"), role=ElementRole.FIGURE,
            type=ElementType.DIAGRAM, diagram=diagram,
        )
        self.elements.append(el)
        return el

    def caption(self, text: str, role: ElementRole = ElementRole.FIGURE_CAPTION) -> DocElement | None:
        text = (text or "").strip()
        if not text:
            return None
        style = ParagraphStyle(
            fontSizePt=max(9.0, self.theme.body.fontSizePt - 2),
            fontFamilyEast=self.theme.fonts.body_east_primary(),
            fontFamilyWest=self.theme.fonts.body_west_primary(),
            lineSpacing=1.1, firstLineIndentChars=0.0,
            spaceBeforePt=2.0, spaceAfterPt=10.0, align="center",
        )
        el = DocElement(
            element_id=self._id("cap"), role=role, type=ElementType.CAPTION,
            text=text, runs=[TextRun(text=text, italic=True, color=self.theme.tokens.textMuted)],
            style=style,
        )
        self.elements.append(el)
        return el

    def quote(self, text: str, author: str = "") -> DocElement | None:
        text = (text or "").strip()
        if not text:
            return None
        style = ParagraphStyle(
            fontSizePt=self.theme.body.fontSizePt, fontFamilyEast=self.theme.fonts.body_east_primary(),
            fontFamilyWest=self.theme.fonts.body_west_primary(), lineSpacing=1.3,
            firstLineIndentChars=0.0, spaceBeforePt=6.0, spaceAfterPt=6.0, align="left",
        )
        full = text + (f"  —— {author}" if author else "")
        el = DocElement(
            element_id=self._id("quote"), role=ElementRole.QUOTE, type=ElementType.QUOTE,
            text=full, runs=[TextRun(text=full, italic=True, color=self.theme.tokens.textMuted)],
            style=style,
        )
        self.elements.append(el)
        return el

    def code_block(self, code: CodeContentSpec | None) -> DocElement | None:
        if code is None or not (code.code or "").strip():
            return None
        style = ParagraphStyle(
            fontSizePt=10.0, fontFamilyEast=self.theme.fonts.code_primary(),
            fontFamilyWest=self.theme.fonts.code_primary(), lineSpacing=1.2,
            firstLineIndentChars=0.0, spaceBeforePt=6.0, spaceAfterPt=6.0, align="left",
        )
        el = DocElement(
            element_id=self._id("code"), role=ElementRole.CODE, type=ElementType.CODE_BLOCK,
            text=code.code,
            runs=[TextRun(text=code.code, fontFamily=self.theme.fonts.code_primary(),
                          color=self.theme.tokens.codeText)],
            style=style,
        )
        self.elements.append(el)
        if code.annotation:
            self.caption(code.annotation, role=ElementRole.FIGURE_CAPTION)
        return el

    def page_break(self) -> DocElement | None:
        """Explicit page break. Cover/TOC templates end with one so they keep
        their own page now that the renderer no longer forces a Word section
        break (= implicit page break) between same-setup DocIR sections."""
        if not self.elements:
            # never emit a break into an otherwise-empty section: it would
            # render as a stray blank page and trip the empty-section check.
            return None
        el = DocElement(
            element_id=self._id("pb"), role=ElementRole.META,
            type=ElementType.PAGE_BREAK,
        )
        self.elements.append(el)
        return el

    def signature_block(self, lines: list[str]) -> None:
        style = ParagraphStyle(
            fontSizePt=self.theme.body.fontSizePt,
            fontFamilyEast=self.theme.fonts.body_east_primary(),
            fontFamilyWest=self.theme.fonts.body_west_primary(),
            lineSpacing=1.3, firstLineIndentChars=0.0,
            spaceBeforePt=0.0, spaceAfterPt=2.0, align="right",
        )
        for t in lines or []:
            t = (t or "").strip()
            if not t:
                continue
            el = DocElement(
                element_id=self._id("sig"), role=ElementRole.SIGNATURE, type=ElementType.PARAGRAPH,
                text=t, runs=[TextRun(text=t, color=self.theme.tokens.text)], style=style,
            )
            self.elements.append(el)


# ---------------------------------------------------------------------------
# template dispatch: DocSectionSpec -> appended elements
# ---------------------------------------------------------------------------
def _apply_template(builder: TemplateBuilder, template_id: str, content: DocContent) -> None:
    if template_id == "cover-page":
        has_content = any((content.title, content.subtitle, content.meta, content.author, content.date,
                           content.caption, content.image, content.chart, content.diagram))
        if has_content:
            builder.page_design(kind="cover", variant=content.design_variant, canvas=content.canvas)
            builder.spacer(126.0)
        builder.image(content.image)
        builder.chart(content.chart)
        builder.diagram(content.diagram)
        if content.caption and (content.image or content.chart or content.diagram):
            builder.caption(content.caption)
        builder.title(content.title, role=ElementRole.TITLE)
        if content.subtitle:
            builder.title(content.subtitle, role=ElementRole.SUBTITLE)
        meta_bits = [b for b in (content.author, content.date, content.meta) if b]
        if meta_bits:
            builder.paragraph(" · ".join(meta_bits), role=ElementRole.META, align="center")
        # A cover conventionally owns its page; the break is explicit now that
        # the renderer no longer inserts an implicit one per DocIR section.
        builder.page_break()
    elif template_id == "toc-static":
        builder.heading(content.heading or "目录", level=1)
        builder.list_items(content.bullets, ordered=False)
        builder.page_break()
    elif template_id == "chapter-opener":
        has_content = any((content.heading, content.title, content.subtitle, content.meta))
        if has_content:
            builder.page_design(kind="chapter", variant=content.design_variant, canvas=content.canvas)
            builder.spacer(112.0)
        builder.title(content.title or content.heading, role=ElementRole.TITLE)
        if content.subtitle:
            builder.title(content.subtitle, role=ElementRole.SUBTITLE)
        if content.meta:
            builder.paragraph(content.meta, role=ElementRole.META, align="center")
        builder.page_break()
    elif template_id == "letter-header":
        if content.date:
            builder.paragraph(content.date, role=ElementRole.META, align="right")
        if content.meta:
            builder.paragraph(content.meta, role=ElementRole.LETTERHEAD, align="left")
    elif template_id == "letter-body":
        builder.paragraphs(content.paragraphs, role=ElementRole.BODY)
        builder.signature_block(content.signature_block)
    elif template_id == "quote-block":
        builder.quote(content.quote, content.quote_author)
    elif template_id == "code-block":
        builder.code_block(content.code)
    elif template_id == "three-line-table":
        if content.heading:
            builder.heading(content.heading, level=content.heading_level or 2)
        builder.table(content.table)
    elif template_id == "figure-with-caption":
        if content.heading:
            builder.heading(content.heading, level=content.heading_level or 2)
        builder.image(content.image)
        builder.chart(content.chart)
        builder.diagram(content.diagram)
        if content.caption and not (content.image or content.chart or content.diagram):
            builder.caption(content.caption)
    elif template_id == "closing-summary":
        has_content = any((content.heading, content.paragraphs, content.image, content.chart,
                           content.diagram, content.caption))
        if has_content:
            builder.page_design(kind="closing", variant=content.design_variant, canvas=content.canvas)
            builder.spacer(168.0)
        if content.heading:
            builder.heading(content.heading, level=content.heading_level or 1)
        builder.paragraphs(content.paragraphs, role=ElementRole.BODY)
        builder.image(content.image)
        builder.chart(content.chart)
        builder.diagram(content.diagram)
        if content.caption and (content.image or content.chart or content.diagram):
            builder.caption(content.caption)
    else:  # "report-section" and unknown/default fallback
        if content.heading:
            builder.heading(content.heading, level=content.heading_level or 1)
        builder.paragraphs(content.paragraphs, role=ElementRole.BODY)
        if content.bullets:
            builder.list_items(content.bullets, ordered=False)
        if content.numbered:
            builder.list_items(content.numbered, ordered=True)
        if content.table is not None:
            builder.table(content.table)
        if content.image is not None:
            builder.image(content.image)
        if content.chart is not None:
            builder.chart(content.chart)
        if content.diagram is not None:
            builder.diagram(content.diagram)
        if content.quote:
            builder.quote(content.quote, content.quote_author)
        if content.code is not None:
            builder.code_block(content.code)


def build_section(theme: DocTheme, section_id: str, spec: DocSectionSpec) -> Section:
    template_registry = get_template_registry()
    template_id = spec.template_id if template_registry.has(spec.template_id) else "report-section"
    builder = TemplateBuilder(theme, section_id)
    _apply_template(builder, template_id, spec.content)
    return Section(
        section_id=section_id, page=theme.page,
        header=theme.header if theme.header.enabled else None,
        footer=theme.footer if theme.footer.enabled else None,
        elements=builder.elements,
    )


def build_doc_ir(spec: DocDesignSpec) -> DocIR:
    """DocDesignSpec -> DocIR. The template layer: no geometry, only WHAT/ORDER."""
    theme_registry = get_theme_registry()
    theme = theme_registry.get(spec.theme_id)
    sections: list[Section] = []
    for i, sec_spec in enumerate(spec.sections):
        section_id = f"sec{i}"
        sections.append(build_section(theme, section_id, sec_spec))
    return DocIR(doc_id=spec.doc_id, theme_id=theme.theme_id, sections=sections)
