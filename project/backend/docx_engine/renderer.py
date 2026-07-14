"""DocIR -> .docx renderer (python-docx).

Three renderer-level difficulties called out by the design spec, all handled
in this module:

1. **Three-line table** — python-docx's ``table.style`` has no "three
   horizontal rules only" preset. We hand-write the OOXML
   ``<w:tblBorders>``/cell-level ``<w:tcBorders>`` to keep only: top border
   of the table, bottom border of the header row, bottom border of the
   table — and explicitly zero out every vertical/internal-horizontal border
   (see :func:`_apply_three_line_borders`).
2. **CJK/Latin font pairing** — python-docx's ``run.font.name`` only sets
   ``w:rFonts/@ascii`` (+ ``@hAnsi``). Word renders CJK characters using
   ``w:rFonts/@eastAsia`` instead, which python-docx never sets. Every run
   this renderer writes gets BOTH set explicitly (see :func:`_set_run_fonts`)
   so Chinese text does not fall back to Word's default eastAsia font (the
   single most common docx rendering bug per the design spec).
3. **First-line indent in characters** — DocIR's ``firstLineIndentChars`` is
   a character count, not a length; python-docx only accepts length units,
   so we convert ``indent_pt = chars * font_size_pt`` at render time (an
   approximation good enough for CJK where 1 em ~= 1 character width).

Image/chart placement reuses ``ppt_engine.image_assets`` (unit-agnostic
Pillow helpers) per the design spec's explicit reuse instruction — nothing
from ppt_engine's pptx-specific rendering is touched.
"""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Optional

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from ppt_engine.image_assets import fit_image_to_png_bytes, resolve_image_source

from . import chart_image
from .schema import (
    DocElement,
    DocIR,
    DocTheme,
    ElementRole,
    ElementType,
    ParagraphStyle,
    PageDesign,
    Section,
    TableContent,
    TextRun,
)
from .page_design import render_page_design_png

_ALIGN_MAP = {
    "left": WD_ALIGN_PARAGRAPH.LEFT,
    "center": WD_ALIGN_PARAGRAPH.CENTER,
    "right": WD_ALIGN_PARAGRAPH.RIGHT,
    "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
}

_HEADING_ROLES = {ElementRole.H1: 1, ElementRole.H2: 2, ElementRole.H3: 3, ElementRole.H4: 4}


# ---------------------------------------------------------------------------
# color helper
# ---------------------------------------------------------------------------
def _hex_to_rgbcolor(hex_str: str) -> Optional[RGBColor]:
    if not hex_str:
        return None
    h = hex_str.strip().lstrip("#")
    if len(h) != 6:
        return None
    try:
        return RGBColor(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# CJK/Latin font pairing (renderer difficulty #2)
# ---------------------------------------------------------------------------
def _set_run_fonts(run, *, east: str, west: str) -> None:
    """Set BOTH the Latin (ascii/hAnsi) and East Asian (eastAsia) font on a
    run so Word auto-selects by character script instead of defaulting the
    whole run to one font family. This is the fix for the historical "docx
    always uses the CJK font stack" bug called out in the design spec."""
    if west:
        run.font.name = west
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    if west:
        rfonts.set(qn("w:ascii"), west)
        rfonts.set(qn("w:hAnsi"), west)
    if east:
        rfonts.set(qn("w:eastAsia"), east)


def _apply_run_style(run, text_run: TextRun, style: Optional[ParagraphStyle], theme: DocTheme,
                     *, is_code: bool = False) -> None:
    run.bold = bool(text_run.bold)
    run.italic = bool(text_run.italic)
    run.underline = bool(text_run.underline)
    size_pt = style.fontSizePt if style else 12.0
    run.font.size = Pt(size_pt)
    color = _hex_to_rgbcolor(text_run.color) or _hex_to_rgbcolor(theme.tokens.text)
    if color:
        run.font.color.rgb = color

    if is_code:
        code_font = theme.fonts.code_primary()
        _set_run_fonts(run, east=code_font, west=code_font)
        return

    east = (style.fontFamilyEast if style else "") or theme.fonts.body_east_primary()
    west = (style.fontFamilyWest if style else "") or theme.fonts.body_west_primary()
    if text_run.fontFamily:
        east = text_run.fontFamily
        west = text_run.fontFamily
    if text_run.fontFamilyEast:
        east = text_run.fontFamilyEast
    if text_run.fontFamilyWest:
        west = text_run.fontFamilyWest
    _set_run_fonts(run, east=east, west=west)


def _apply_paragraph_style(paragraph, style: Optional[ParagraphStyle]) -> None:
    if style is None:
        return
    pf = paragraph.paragraph_format
    pf.alignment = _ALIGN_MAP.get(style.align, WD_ALIGN_PARAGRAPH.LEFT)
    pf.space_before = Pt(style.spaceBeforePt)
    pf.space_after = Pt(style.spaceAfterPt)
    if style.lineSpacing:
        pf.line_spacing = style.lineSpacing
    if style.firstLineIndentChars and style.firstLineIndentChars > 0:
        # Character-count -> length conversion (renderer difficulty #3):
        # approximate 1 character width as 1 em (== the font's point size).
        indent_pt = style.firstLineIndentChars * style.fontSizePt
        pf.first_line_indent = Pt(indent_pt)


def _write_runs(paragraph, runs: list[TextRun], style: Optional[ParagraphStyle], theme: DocTheme,
                *, is_code: bool = False) -> None:
    if not runs:
        return
    for tr in runs:
        run = paragraph.add_run(tr.text)
        _apply_run_style(run, tr, style, theme, is_code=is_code)


# ---------------------------------------------------------------------------
# Three-line table (renderer difficulty #1)
# ---------------------------------------------------------------------------
def _set_cell_borders(cell, *, top=None, bottom=None, left=None, right=None,
                      insideH=None, insideV=None) -> None:
    """Write ``<w:tcBorders>`` on a single cell's ``<w:tcPr>``.

    Each of top/bottom/left/right/insideH/insideV is either ``None`` (leave
    untouched) or a dict ``{"val": "single"|"nil", "sz": int, "color": "hex"}``.
    ``val="nil"`` fully removes that border (used to strip verticals/internal
    horizontals for the three-line look).
    """
    tc_pr = cell._tc.get_or_add_tcPr()
    borders = tc_pr.find(qn("w:tcBorders"))
    if borders is None:
        borders = OxmlElement("w:tcBorders")
        tc_pr.append(borders)
    for tag, spec in (("top", top), ("bottom", bottom), ("left", left),
                      ("right", right), ("insideH", insideH), ("insideV", insideV)):
        if spec is None:
            continue
        el = borders.find(qn(f"w:{tag}"))
        if el is None:
            el = OxmlElement(f"w:{tag}")
            borders.append(el)
        el.set(qn("w:val"), spec.get("val", "single"))
        el.set(qn("w:sz"), str(spec.get("sz", 4)))
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), spec.get("color", "000000"))


def _apply_three_line_borders(table, *, n_rows: int, n_cols: int, has_header: bool,
                              border_color: str, border_width_pt: float) -> None:
    """Zero out ALL table/cell borders, then draw exactly three horizontal
    rules: table top, header-row bottom (if any), table bottom.

    python-docx has no "three-line table" style, so this hand-writes OOXML
    per the design spec's explicit direction. Approach: first strip borders
    at the table level (``<w:tblBorders>`` all "nil" + insideH/insideV nil),
    then re-apply the three wanted horizontal rules at the CELL level (more
    reliable across Word/WPS than relying on tblBorders inheritance for the
    partial pattern needed here).
    """
    sz = max(2, int(round(border_width_pt * 8)))  # OOXML sz is eighths-of-a-point
    color_hex = border_color.strip().lstrip("#") or "000000"
    nil = {"val": "nil", "sz": 0, "color": "auto"}
    rule = {"val": "single", "sz": sz, "color": color_hex}

    # 1) table-level: nil everything (removes the default single-line grid)
    tbl_pr = table._tbl.tblPr
    tbl_borders = tbl_pr.find(qn("w:tblBorders"))
    if tbl_borders is None:
        tbl_borders = OxmlElement("w:tblBorders")
        tbl_pr.append(tbl_borders)
    for tag in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = tbl_borders.find(qn(f"w:{tag}"))
        if el is None:
            el = OxmlElement(f"w:{tag}")
            tbl_borders.append(el)
        el.set(qn("w:val"), "nil")
        el.set(qn("w:sz"), "0")
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), "auto")

    header_row_idx = 0 if has_header else -1
    last_row_idx = n_rows - 1

    for r in range(n_rows):
        for c in range(n_cols):
            cell = table.cell(r, c)
            top = rule if r == 0 else nil
            bottom = nil
            if has_header and r == header_row_idx:
                bottom = rule
            if r == last_row_idx:
                bottom = rule
            _set_cell_borders(cell, top=top, bottom=bottom, left=nil, right=nil,
                              insideH=nil, insideV=nil)


# ---------------------------------------------------------------------------
# element renderers
# ---------------------------------------------------------------------------
def _render_heading(doc, el: DocElement, theme: DocTheme) -> None:
    level = _HEADING_ROLES.get(el.role, el.heading_level or 1)
    p = doc.add_paragraph()
    _apply_paragraph_style(p, el.style)
    hstyle = theme.headings.get(level)
    if hstyle is not None:
        p.paragraph_format.keep_with_next = hstyle.keepWithNext
    _write_runs(p, el.runs, el.style, theme)
    # tag the paragraph with Word's builtin Heading style too, so the
    # generated doc has a real outline/navigation pane, in addition to our
    # own direct-formatted run styling (belt & suspenders — direct
    # formatting is what actually controls the visible font/size/color).
    try:
        p.style = doc.styles[f"Heading {level}"]
    except KeyError:
        pass


def _render_paragraph(doc, el: DocElement, theme: DocTheme, *, is_code: bool = False) -> None:
    p = doc.add_paragraph()
    _apply_paragraph_style(p, el.style)
    _write_runs(p, el.runs, el.style, theme, is_code=is_code)


def _render_list_item(doc, el: DocElement, theme: DocTheme) -> None:
    ordered = bool(el.list_meta and el.list_meta.ordered)
    style_name = "List Number" if ordered else "List Bullet"
    try:
        p = doc.add_paragraph(style=style_name)
    except KeyError:
        p = doc.add_paragraph()
    _apply_paragraph_style(p, el.style)
    # list bullet/number styles already carry their own indent; blank the
    # first-line indent so we don't double-indent on top of the list style.
    p.paragraph_format.first_line_indent = None
    _write_runs(p, el.runs, el.style, theme)


def _usable_width_cm(section: Section) -> float:
    page = section.page
    # A4 width 21.0cm / Letter 21.59cm; landscape swaps handled loosely for Phase 1.
    page_w = 21.59 if page.pageSize == "Letter" else 21.0
    if page.orientation == "landscape":
        page_w = 27.94 if page.pageSize == "Letter" else 29.7
    return max(1.0, page_w - page.marginLeftCm - page.marginRightCm)


def _render_table(doc, el: DocElement, theme: DocTheme, section: Section) -> None:
    table_content: TableContent = el.table
    if table_content is None or not table_content.rows:
        return
    n_rows = len(table_content.rows)
    n_cols = max((len(r) for r in table_content.rows), default=0)
    if n_cols == 0:
        return
    table = doc.add_table(rows=n_rows, cols=n_cols)
    table.autofit = True

    usable_cm = _usable_width_cm(section)
    widths_pct = table_content.col_widths_pct
    if widths_pct and len(widths_pct) == n_cols:
        total = sum(widths_pct) or 100.0
        for c, pct in enumerate(widths_pct):
            width_cm = usable_cm * (pct / total)
            for r in range(n_rows):
                table.cell(r, c).width = Cm(width_cm)

    for r, row in enumerate(table_content.rows):
        for c, cell_spec in enumerate(row):
            if c >= n_cols:
                continue
            cell = table.cell(r, c)
            cell.text = ""  # clear default empty paragraph's placeholder run
            p = cell.paragraphs[0]
            is_header = table_content.has_header_row and r == 0
            align = cell_spec.align or ("center" if is_header else "left")
            p.alignment = _ALIGN_MAP.get(align, WD_ALIGN_PARAGRAPH.LEFT)
            runs = cell_spec.runs or [TextRun(text=cell_spec.text)]
            for tr in runs:
                run = p.add_run(tr.text)
                run.bold = bool(tr.bold) or is_header
                run.font.size = Pt(theme.body.fontSizePt - 0.5)
                color_hex = tr.color or (theme.tokens.tableHeaderText if is_header else theme.tokens.text)
                color = _hex_to_rgbcolor(color_hex)
                if color:
                    run.font.color.rgb = color
                _set_run_fonts(run, east=theme.fonts.body_east_primary(),
                               west=theme.fonts.body_west_primary())
            if is_header:
                shading = OxmlElement("w:shd")
                shading.set(qn("w:val"), "clear")
                shading.set(qn("w:color"), "auto")
                shading.set(qn("w:fill"), theme.tokens.tableHeaderBg.lstrip("#"))
                cell._tc.get_or_add_tcPr().append(shading)

    _apply_three_line_borders(
        table, n_rows=n_rows, n_cols=n_cols, has_header=table_content.has_header_row,
        border_color=theme.table.borderColor or theme.tokens.tableBorder,
        border_width_pt=theme.table.borderWidthPt,
    )


def _render_caption(doc, el: DocElement, theme: DocTheme) -> None:
    p = doc.add_paragraph()
    _apply_paragraph_style(p, el.style)
    _write_runs(p, el.runs, el.style, theme)


def _render_quote(doc, el: DocElement, theme: DocTheme) -> None:
    p = doc.add_paragraph()
    _apply_paragraph_style(p, el.style)
    p.paragraph_format.left_indent = Cm(1.0)
    _write_runs(p, el.runs, el.style, theme)


def _add_image_bytes(doc, section: Section, png_bytes: bytes, width_pct: float) -> None:
    usable_cm = _usable_width_cm(section)
    width_cm = usable_cm * max(1.0, min(100.0, width_pct)) / 100.0
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run()
    run.add_picture(BytesIO(png_bytes), width=Cm(width_cm))


def _anchor_picture_behind_page(run) -> None:
    """Convert python-docx's inline drawing into a page-anchored backdrop.

    ``python-docx`` exposes no floating-image API.  Word/WPS both understand
    this DrawingML anchor subset, which keeps the visual layer behind editable
    paragraphs without consuming layout height in the document flow.
    """
    drawing = run._r.find(qn("w:drawing"))
    if drawing is None:
        return
    inline = drawing.find(qn("wp:inline"))
    if inline is None:
        return
    anchor = OxmlElement("wp:anchor")
    for attr, value in {
        "distT": "0", "distB": "0", "distL": "0", "distR": "0",
        "simplePos": "0", "relativeHeight": "0", "behindDoc": "1",
        "locked": "1", "layoutInCell": "1", "allowOverlap": "1",
    }.items():
        anchor.set(attr, value)
    simple_pos = OxmlElement("wp:simplePos")
    simple_pos.set("x", "0")
    simple_pos.set("y", "0")
    anchor.append(simple_pos)
    pos_h = OxmlElement("wp:positionH")
    pos_h.set("relativeFrom", "page")
    align_h = OxmlElement("wp:align")
    align_h.text = "left"
    pos_h.append(align_h)
    anchor.append(pos_h)
    pos_v = OxmlElement("wp:positionV")
    pos_v.set("relativeFrom", "page")
    align_v = OxmlElement("wp:align")
    align_v.text = "top"
    pos_v.append(align_v)
    anchor.append(pos_v)
    anchor.append(OxmlElement("wp:wrapNone"))
    for child in list(inline):
        anchor.append(child)
    drawing.remove(inline)
    drawing.append(anchor)


def _render_page_design(doc, el: DocElement, theme: DocTheme, section: Section,
                        workspace_root: Optional[str]) -> None:
    design: PageDesign | None = el.page_design
    if design is None:
        return
    png_bytes = render_page_design_png(
        design=design,
        theme=theme,
        page=section.page,
        workspace_root=workspace_root,
    )
    page_width_cm = 21.59 if section.page.pageSize == "Letter" else 21.0
    if section.page.orientation == "landscape":
        page_width_cm = 27.94 if section.page.pageSize == "Letter" else 29.7
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    run = p.add_run()
    run.add_picture(BytesIO(png_bytes), width=Cm(page_width_cm))
    _anchor_picture_behind_page(run)


def _render_spacer(doc, el: DocElement) -> None:
    height = el.spacer.heightPt if el.spacer is not None else 0.0
    if height <= 0:
        return
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(height)


def _render_image(doc, el: DocElement, theme: DocTheme, section: Section,
                  workspace_root: Optional[str], log: list[str]) -> None:
    image = el.image
    if image is None:
        return
    src = resolve_image_source(image, workspace_root=workspace_root)
    if src is None:
        p = doc.add_paragraph(f"[图片缺失: {image.resolved_ref() or '未提供来源'}]")
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        log.append(f"image_missing element_id={el.element_id}")
        return
    # Rough px box for fit_image_to_png_bytes: derive an aspect-preserving
    # target purely from the requested width — height is a generous upper
    # bound so `contain`/`cover` fitting never has to letterbox needlessly.
    usable_cm = _usable_width_cm(section)
    width_cm = usable_cm * max(1.0, min(100.0, image.width_pct)) / 100.0
    box_w_px = width_cm * 96 / 2.54
    box_h_px = box_w_px  # square-ish working box; contain/cover preserves AR
    png_bytes = fit_image_to_png_bytes(
        src, box_w_px, box_h_px, fit=image.fit, opacity=image.opacity, crop=image.crop)
    if png_bytes is None:
        p = doc.add_paragraph(f"[图片渲染失败: {src.name}]")
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        log.append(f"image_render_failed element_id={el.element_id} src={src}")
        return
    _add_image_bytes(doc, section, png_bytes, image.width_pct)


def _render_chart(doc, el: DocElement, theme: DocTheme, section: Section, log: list[str]) -> None:
    chart = el.chart
    if chart is None:
        return
    usable_cm = _usable_width_cm(section)
    width_cm = usable_cm * max(1.0, min(100.0, chart.width_pct)) / 100.0
    width_in = width_cm / 2.54
    height_in = width_in * 0.6
    png_bytes = chart_image.render_chart_png(chart, theme, width_in=width_in, height_in=height_in)
    if png_bytes is None:
        p = doc.add_paragraph(f"[图表: {chart.caption or chart.type}]")
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        log.append(f"chart_render_failed element_id={el.element_id}")
        return
    _add_image_bytes(doc, section, png_bytes, chart.width_pct)


def _render_diagram(doc, el: DocElement, theme: DocTheme, section: Section, log: list[str]) -> None:
    diagram = el.diagram
    if diagram is None:
        return
    from . import diagram_image

    usable_cm = _usable_width_cm(section)
    width_cm = usable_cm * max(1.0, min(100.0, diagram.width_pct)) / 100.0
    width_in = width_cm / 2.54
    height_in = width_in * 0.5
    png_bytes = diagram_image.render_diagram_png(diagram, theme, width_in=width_in, height_in=height_in)
    if png_bytes is None:
        p = doc.add_paragraph(f"[示意图: {len(diagram.nodes)} 节点]")
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        log.append(f"diagram_render_failed element_id={el.element_id}")
        return
    _add_image_bytes(doc, section, png_bytes, diagram.width_pct)


def _render_code_block(doc, el: DocElement, theme: DocTheme) -> None:
    p = doc.add_paragraph()
    _apply_paragraph_style(p, el.style)
    shading = OxmlElement("w:shd")
    shading.set(qn("w:val"), "clear")
    shading.set(qn("w:color"), "auto")
    shading.set(qn("w:fill"), theme.tokens.codeBg.lstrip("#"))
    p._p.get_or_add_pPr().append(shading)
    _write_runs(p, el.runs, el.style, theme, is_code=True)


def _render_element(doc, el: DocElement, theme: DocTheme, section: Section,
                    workspace_root: Optional[str], log: list[str]) -> None:
    if el.type == ElementType.PAGE_DESIGN:
        _render_page_design(doc, el, theme, section, workspace_root)
    elif el.type == ElementType.SPACER:
        _render_spacer(doc, el)
    elif el.type == ElementType.HEADING:
        _render_heading(doc, el, theme)
    elif el.type == ElementType.TABLE:
        _render_table(doc, el, theme, section)
    elif el.type == ElementType.CAPTION:
        _render_caption(doc, el, theme)
    elif el.type == ElementType.QUOTE:
        _render_quote(doc, el, theme)
    elif el.type == ElementType.IMAGE:
        _render_image(doc, el, theme, section, workspace_root, log)
    elif el.type == ElementType.CHART:
        _render_chart(doc, el, theme, section, log)
    elif el.type == ElementType.DIAGRAM:
        _render_diagram(doc, el, theme, section, log)
    elif el.type == ElementType.CODE_BLOCK:
        _render_code_block(doc, el, theme)
    elif el.type == ElementType.LIST_ITEM:
        _render_list_item(doc, el, theme)
    elif el.type == ElementType.PAGE_BREAK:
        doc.add_page_break()
    else:  # PARAGRAPH and any unhandled type fall back to a plain paragraph
        _render_paragraph(doc, el, theme)


def _apply_page_setup(doc, section: Section) -> None:
    docx_section = doc.sections[-1] if doc.sections else doc.add_section()
    page = section.page
    docx_section.top_margin = Cm(page.marginTopCm)
    docx_section.bottom_margin = Cm(page.marginBottomCm)
    docx_section.left_margin = Cm(page.marginLeftCm)
    docx_section.right_margin = Cm(page.marginRightCm)
    from docx.enum.section import WD_ORIENT
    from docx.shared import Mm

    if page.pageSize == "Letter":
        w, h = Mm(215.9), Mm(279.4)
    else:
        w, h = Mm(210), Mm(297)
    if page.orientation == "landscape":
        w, h = h, w
        docx_section.orientation = WD_ORIENT.LANDSCAPE
    docx_section.page_width = w
    docx_section.page_height = h


def _apply_header_footer(doc, section: Section, theme: DocTheme) -> None:
    docx_section = doc.sections[-1]
    if section.header and section.header.enabled:
        docx_section.header.is_linked_to_previous = False
        hp = docx_section.header.paragraphs[0]
        hp.text = section.header.text or ""
        hp.alignment = _ALIGN_MAP.get(section.header.alignment, WD_ALIGN_PARAGRAPH.CENTER)
    if section.footer and section.footer.enabled:
        docx_section.footer.is_linked_to_previous = False
        fp = docx_section.footer.paragraphs[0]
        fp.alignment = _ALIGN_MAP.get(section.footer.alignment, WD_ALIGN_PARAGRAPH.CENTER)
        if section.footer.showPageNumber:
            _add_page_number_field(fp)
        elif section.footer.text:
            fp.text = section.footer.text


def _add_page_number_field(paragraph) -> None:
    """Insert Word's PAGE field. This is the one dynamic field the design
    spec explicitly allows ("PAGE域是安全域例外") because Word/WPS render it
    automatically without a manual "update fields" step."""
    run = paragraph.add_run()
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = "PAGE"
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    run._r.append(fld_begin)
    run._r.append(instr)
    run._r.append(fld_end)


def _section_signature(section: Section) -> tuple:
    """Everything ``_apply_page_setup`` + ``_apply_header_footer`` actually
    consume, flattened into a hashable tuple. Two DocIR sections with equal
    signatures can share one Word section (identical page geometry AND
    identical header/footer output), so no ``w:sectPr`` boundary — and thus
    no implicit page break — is needed between them."""
    page = section.page

    def _hf(spec) -> Optional[tuple]:
        if spec is None or not spec.enabled:
            return None
        return (spec.text, bool(spec.showPageNumber), spec.alignment)

    return (
        page.pageSize, page.orientation,
        page.marginTopCm, page.marginBottomCm,
        page.marginLeftCm, page.marginRightCm,
        _hf(section.header), _hf(section.footer),
    )


def render_docx(ir: DocIR, theme: DocTheme, out_path: str | Path,
                workspace_root: Optional[str] = None) -> list[str]:
    """Render ``ir`` to a .docx file at ``out_path``. Returns a generation log
    (list of human-readable strings) describing any degraded elements
    (missing images, failed chart renders, etc.) — never raises for those,
    only for truly fatal errors (e.g. cannot create the output file)."""
    doc = Document()
    log: list[str] = []

    active_sig: Optional[tuple] = None
    for i, section in enumerate(ir.sections):
        sig = _section_signature(section)
        if i == 0:
            _apply_page_setup(doc, section)
            _apply_header_footer(doc, section, theme)
            active_sig = sig
        elif sig != active_sig:
            # Only page setup / header-footer DIFFERENCES need an independent
            # Word section (renderer difficulty #4 in the design spec).
            # python-docx add_section() defaults to WD_SECTION.NEW_PAGE, i.e.
            # a forced page break — starting one per DocIR section used to
            # paginate every logical section onto its own page. Sections with
            # identical setup now flow continuously; intended breaks (cover /
            # TOC) are explicit PAGE_BREAK elements emitted by the templates.
            doc.add_section()
            _apply_page_setup(doc, section)
            _apply_header_footer(doc, section, theme)
            active_sig = sig
        for el in section.elements:
            _render_element(doc, el, theme, section, workspace_root, log)

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_path))
    return log
