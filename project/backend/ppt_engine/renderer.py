"""PptxRenderer — SlideIR -> native .pptx via python-pptx.

The renderer is *dumb on purpose*: it only translates the already-positioned
SlideIR into PowerPoint objects. No layout, no colour decisions, no font
choices happen here — those are fixed upstream by the theme + layout engine.
Every text box, shape and chart is a real, editable OOXML object (not an
image), which keeps the deliverable editable in PowerPoint / WPS.
"""
from __future__ import annotations

from io import BytesIO
from pathlib import Path

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Emu, Pt

from .font_registry import ThemeFontPlan
from .image_assets import fit_image_to_png_bytes, resolve_image_source
from .schema import (
    EMU_PER_PX,
    Align,
    ChartContent,
    ImageContent,
    SlideElement,
    SlideIR,
    ThemeTokens,
    VAlign,
)
from .text_metrics import TEXT_INSET_X, TEXT_INSET_Y

_ALIGN = {Align.LEFT: PP_ALIGN.LEFT, Align.CENTER: PP_ALIGN.CENTER,
          Align.RIGHT: PP_ALIGN.RIGHT, Align.JUSTIFY: PP_ALIGN.JUSTIFY}
_ANCHOR = {VAlign.TOP: MSO_ANCHOR.TOP, VAlign.MIDDLE: MSO_ANCHOR.MIDDLE,
           VAlign.BOTTOM: MSO_ANCHOR.BOTTOM}
_CHART_TYPE = {
    "column": XL_CHART_TYPE.COLUMN_CLUSTERED,
    "bar": XL_CHART_TYPE.BAR_CLUSTERED,
    "line": XL_CHART_TYPE.LINE_MARKERS,
    "pie": XL_CHART_TYPE.PIE,
    "area": XL_CHART_TYPE.AREA,
}


def _rgb(hex_color: str | None, fallback: str = "#000000") -> RGBColor:
    h = (hex_color or fallback).lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        h = fallback.lstrip("#")
    return RGBColor(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _emu(px: float) -> int:
    return int(round(px * EMU_PER_PX))


class PptxRenderer:
    """Render a list of SlideIR into a single .pptx file."""

    def render(self, slides: list[SlideIR], out_path: str | Path,
               tokens: ThemeTokens | None = None,
               workspace_root: str | Path | None = None,
               font_plan: ThemeFontPlan | None = None) -> str:
        self._font_plan = font_plan
        prs = Presentation()
        if slides:
            cv = slides[0].canvas
            prs.slide_width = Emu(_emu(cv.width))
            prs.slide_height = Emu(_emu(cv.height))
        blank = prs.slide_layouts[6]
        for ir in slides:
            slide = prs.slides.add_slide(blank)
            self._paint_background(slide, ir)
            for el in sorted(ir.elements, key=lambda e: e.z_index):
                self._render_element(slide, el, workspace_root)
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        prs.save(str(out))
        return str(out)

    # -- background --------------------------------------------------------
    def _paint_background(self, slide, ir: SlideIR) -> None:
        if ir.background.type == "gradient" and ir.background.color2:
            # python-pptx exposes no public gradient API. A full-bleed shape
            # is still editable in PowerPoint and carries a real a:gradFill.
            rect = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Emu(0), Emu(0),
                                          Emu(_emu(ir.canvas.width)), Emu(_emu(ir.canvas.height)))
            rect.line.fill.background()
            self._set_gradient_fill(rect, ir.background.color, ir.background.color2)
            return
        try:
            fill = slide.background.fill
            fill.solid()
            fill.fore_color.rgb = _rgb(ir.background.color)
        except Exception:
            # Fall back to a full-bleed rectangle if background fill is rejected.
            rect = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Emu(0), Emu(0),
                                          Emu(_emu(ir.canvas.width)), Emu(_emu(ir.canvas.height)))
            rect.fill.solid()
            rect.fill.fore_color.rgb = _rgb(ir.background.color)
            rect.line.fill.background()

    @staticmethod
    def _set_gradient_fill(shape, color1: str, color2: str) -> None:
        """Set a native DrawingML linear gradient on an editable shape."""
        sp_pr = shape._element.spPr
        fill_tags = {
            qn("a:noFill"), qn("a:solidFill"), qn("a:gradFill"), qn("a:blipFill"),
            qn("a:pattFill"), qn("a:grpFill"),
        }
        for child in list(sp_pr):
            if child.tag in fill_tags:
                sp_pr.remove(child)
        grad_fill = OxmlElement("a:gradFill")
        gs_lst = OxmlElement("a:gsLst")
        for pos, color in (("0", color1), ("100000", color2)):
            gs = OxmlElement("a:gs")
            gs.set("pos", pos)
            srgb = OxmlElement("a:srgbClr")
            srgb.set("val", _rgb_hex(color))
            gs.append(srgb)
            gs_lst.append(gs)
        lin = OxmlElement("a:lin")
        lin.set("ang", "5400000")  # 90 degrees
        lin.set("scaled", "1")
        grad_fill.extend((gs_lst, lin))
        sp_pr.insert(0, grad_fill)

    # -- elements ----------------------------------------------------------
    def _render_element(self, slide, el: SlideElement,
                        workspace_root: str | Path | None = None) -> None:
        t = el.type.value
        if t == "group":
            for child in sorted(el.children, key=lambda e: e.z_index):
                self._render_element(slide, child, workspace_root)
            return
        if t == "text":
            self._render_text(slide, el)
        elif t == "shape" or t == "line":
            self._render_shape(slide, el)
        elif t == "chart":
            self._render_chart(slide, el)
        elif t == "image":
            self._render_image(slide, el, workspace_root)

    def _render_image(self, slide, el: SlideElement,
                      workspace_root: str | Path | None = None) -> None:
        """Place a bitmap, fitted to the element bbox. Degrades gracefully.

        The image is pre-fitted (crop + cover/contain/fill + opacity) to PNG
        bytes that exactly match the bbox, then dropped in with ``add_picture``.
        A missing file, unreadable image, or any Pillow error falls back to a
        neutral placeholder rectangle so the rest of the deck still renders.
        """
        b = el.bbox
        ex, ey = Emu(_emu(b.x)), Emu(_emu(b.y))
        ew, eh = Emu(_emu(b.width)), Emu(_emu(b.height))
        img: ImageContent | None = el.image
        src = resolve_image_source(img, workspace_root)
        if src is not None and img is not None:
            png = fit_image_to_png_bytes(
                src, b.width, b.height,
                fit=img.fit, opacity=img.opacity, crop=img.crop)
            if png:
                try:
                    slide.shapes.add_picture(BytesIO(png), ex, ey, ew, eh)
                    return
                except Exception:
                    pass  # fall through to placeholder
        self._render_image_placeholder(slide, el)

    def _render_image_placeholder(self, slide, el: SlideElement) -> None:
        """Neutral placeholder when the image can't be loaded/placed."""
        b = el.bbox
        try:
            shape = slide.shapes.add_shape(
                MSO_SHAPE.RECTANGLE, Emu(_emu(b.x)), Emu(_emu(b.y)),
                Emu(_emu(b.width)), Emu(_emu(b.height)))
            shape.shadow.inherit = False
            shape.fill.solid()
            shape.fill.fore_color.rgb = _rgb("#E5E7EB")
            shape.line.color.rgb = _rgb("#9CA3AF")
            shape.line.width = Pt(1.0)
            tf = shape.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            p.alignment = PP_ALIGN.CENTER
            run = p.add_run()
            alt = (el.image.alt_text if el.image and el.image.alt_text else "image")
            run.text = f"[{alt}]"
            run.font.size = Pt(12)
            run.font.color.rgb = _rgb("#6B7280")
        except Exception:
            # Never let a placeholder failure abort the whole deck.
            pass

    def _render_shape(self, slide, el: SlideElement) -> None:
        b = el.bbox
        st = el.shape_style
        mso = MSO_SHAPE.ROUNDED_RECTANGLE
        if el.shape_type and el.shape_type.value in ("ellipse",):
            mso = MSO_SHAPE.OVAL
        elif el.shape_type and el.shape_type.value in ("rect", "line"):
            mso = MSO_SHAPE.RECTANGLE
        shape = slide.shapes.add_shape(mso, Emu(_emu(b.x)), Emu(_emu(b.y)),
                                       Emu(_emu(b.width)), Emu(_emu(b.height)))
        shape.shadow.inherit = False
        if st and st.radius and mso == MSO_SHAPE.ROUNDED_RECTANGLE:
            try:
                frac = max(0.0, min(0.5, st.radius / max(1.0, min(b.width, b.height))))
                shape.adjustments[0] = frac
            except Exception:
                pass
        if st and st.fill:
            shape.fill.solid()
            shape.fill.fore_color.rgb = _rgb(st.fill)
        else:
            shape.fill.background()
        if st and st.stroke and st.strokeWidth > 0:
            shape.line.color.rgb = _rgb(st.stroke)
            shape.line.width = Pt(st.strokeWidth)
        else:
            shape.line.fill.background()
        if el.text:
            self._fill_text_frame(shape.text_frame, el)

    def _render_text(self, slide, el: SlideElement) -> None:
        b = el.bbox
        box = slide.shapes.add_textbox(Emu(_emu(b.x)), Emu(_emu(b.y)),
                                       Emu(_emu(b.width)), Emu(_emu(b.height)))
        self._fill_text_frame(box.text_frame, el)

    def _fill_text_frame(self, tf, el: SlideElement) -> None:
        ts = el.text_style
        tf.word_wrap = True
        try:
            from pptx.enum.text import MSO_AUTO_SIZE
            tf.auto_size = MSO_AUTO_SIZE.NONE
        except Exception:
            pass
        tf.margin_left = Emu(_emu(TEXT_INSET_X))
        tf.margin_right = Emu(_emu(TEXT_INSET_X))
        tf.margin_top = Emu(_emu(TEXT_INSET_Y))
        tf.margin_bottom = Emu(_emu(TEXT_INSET_Y))
        if ts:
            tf.vertical_anchor = _ANCHOR.get(ts.valign, MSO_ANCHOR.TOP)
        paragraphs = (el.text or "").split("\n")
        for i, line in enumerate(paragraphs):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            if ts:
                p.alignment = _ALIGN.get(ts.align, PP_ALIGN.LEFT)
                try:
                    p.line_spacing = ts.lineHeight
                except Exception:
                    pass
            run = p.add_run()
            run.text = line
            if ts:
                run.font.size = Pt(ts.fontSize)
                run.font.name = ts.fontFamily
                self._apply_run_fonts(run, ts.role, ts.fontFamily)
                run.font.bold = ts.bold
                run.font.italic = ts.italic
                run.font.color.rgb = _rgb(ts.color)

    def _apply_run_fonts(self, run, role: str, fallback_family: str) -> None:
        """Write all three OOXML typeface slots instead of theme fallbacks."""
        if self._font_plan is not None:
            latin, east_asia, complex_script = self._font_plan.for_role(role)
            latin_name = latin.family
            ea_name = east_asia.family
            cs_name = complex_script.family
        else:
            # Direct renderer callers without a theme still get deterministic
            # slots; engine callers always supply a resolved plan.
            latin_name = ea_name = cs_name = fallback_family or "Arial"
        run.font.name = latin_name
        r_pr = run._r.get_or_add_rPr()
        for tag, family in (("latin", latin_name), ("ea", ea_name), ("cs", cs_name)):
            node = r_pr.find(qn(f"a:{tag}"))
            if node is None:
                node = OxmlElement(f"a:{tag}")
                r_pr.append(node)
            node.set("typeface", family)

    def _render_chart(self, slide, el: SlideElement) -> None:
        chart: ChartContent = el.chart or ChartContent()
        b = el.bbox
        data = CategoryChartData()
        cats = chart.categories or [f"#{i+1}" for i in range(
            max((len(s.values) for s in chart.series), default=0))]
        data.categories = cats
        if chart.series:
            for s in chart.series:
                vals = list(s.values) + [0] * (len(cats) - len(s.values))
                data.add_series(s.name or "series", vals[:len(cats)])
        else:
            data.add_series("series", [0] * len(cats))
        ctype = _CHART_TYPE.get(chart.type, XL_CHART_TYPE.COLUMN_CLUSTERED)
        try:
            gf = slide.shapes.add_chart(ctype, Emu(_emu(b.x)), Emu(_emu(b.y)),
                                        Emu(_emu(b.width)), Emu(_emu(b.height)), data)
            ch = gf.chart
            ch.has_title = False
            if len(chart.series) > 1:
                ch.has_legend = True
                ch.legend.position = XL_LEGEND_POSITION.BOTTOM
                ch.legend.include_in_layout = False
        except Exception:
            # Charts can fail on exotic inputs; never abort the whole deck.
            box = slide.shapes.add_textbox(Emu(_emu(b.x)), Emu(_emu(b.y)),
                                           Emu(_emu(b.width)), Emu(_emu(b.height)))
            box.text_frame.text = "[chart]"


def render_pptx(slides: list[SlideIR], out_path: str | Path,
                tokens: ThemeTokens | None = None,
                workspace_root: str | Path | None = None,
                font_plan: ThemeFontPlan | None = None) -> str:
    return PptxRenderer().render(slides, out_path, tokens, workspace_root, font_plan)


def _rgb_hex(hex_color: str | None, fallback: str = "#000000") -> str:
    """OOXML's srgbClr uses an uppercase six-character value without '#'."""
    value = (hex_color or fallback).lstrip("#")
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    if len(value) != 6:
        value = fallback.lstrip("#")
    return value.upper()
