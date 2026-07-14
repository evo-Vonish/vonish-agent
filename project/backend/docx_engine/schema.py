"""VonishAgent DOCX Artifact Engine — core data contract (Phase 1).

Every stage of the generation pipeline binds to these types::

    DocDesignSpec  (agent picks theme + per-section template + content; never
                    fonts/margins/pixel values)
      -> DocIR     (deterministic, flowing document intermediate
                     representation: sections -> elements. NO absolute x/y —
                     docx is a reflowing document, not a canvas.)
      -> .docx     (python-docx renderer reads DocIR, docx_engine/renderer.py)

Geometry contract (see docx-engine-design-spec.md "核心立场"):
  * Top-level unit is the **Section** (not "page" — Word paginates on its
    own; the engine never predicts page breaks).
  * Within a section, elements are a **flow** (ordered list), not a grid.
  * The only controllable geometry is paragraph spacing/indent, table column
    width *ratios*, and page margins — never absolute pixel/EMU coordinates.
  * Font sizes are points (pt); page geometry is centimeters (cm), matching
    python-docx's native ``Pt``/``Cm`` helpers.

Base types (``Severity``/``FixStrategy``/``ValidatorIssue``/``ValidationReport``/
``PatchOperation``/``ArtifactPreview``/``ArtifactVersion``/``BBox``/``ElementBox``/
``PageMeta``) are imported from ``artifact_engine_shared.schema_base`` and reused
as-is — do not redeclare them here (see design spec "模块清单与复用对照").

``ChartContent``/``ChartSeries`` field names are deliberately aligned with
``ppt_engine.schema.ChartContent`` (same ``type``/``categories``/``series``
vocabulary) so the agent's mental model transfers between engines, even
though the docx renderer draws them with matplotlib into a PNG rather than a
native pptx chart object (see design spec §1 "扩容增补").
"""
from __future__ import annotations

from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

# Re-exported so callers can do `from docx_engine.schema import ValidatorIssue`
# without also importing artifact_engine_shared directly.
from artifact_engine_shared.schema_base import (  # noqa: F401
    ArtifactPreview,
    ArtifactVersion,
    BBox,
    ElementBox,
    FixStrategy,
    PageMeta,
    PatchOperation,
    Severity,
    SuggestedFix,
    ValidationReport,
    ValidationSummary,
    ValidatorIssue,
)

SCHEMA_VERSION = "1.0"


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------
class ElementType(str, Enum):
    PARAGRAPH = "paragraph"
    HEADING = "heading"
    TABLE = "table"
    IMAGE = "image"
    CHART = "chart"
    DIAGRAM = "diagram"
    LIST_ITEM = "list_item"
    QUOTE = "quote"
    CODE_BLOCK = "code_block"
    PAGE_BREAK = "page_break"
    SECTION_BREAK = "section_break"
    TOC_STATIC = "toc_static"
    HEADER = "header"
    FOOTER = "footer"
    CAPTION = "caption"
    PAGE_DESIGN = "page_design"
    SPACER = "spacer"


class ElementRole(str, Enum):
    TITLE = "title"
    SUBTITLE = "subtitle"
    H1 = "h1"
    H2 = "h2"
    H3 = "h3"
    H4 = "h4"
    BODY = "body"
    LEAD = "lead"
    BULLET = "bullet"
    NUMBERED = "numbered"
    TABLE_HEADER_ROW = "table_header_row"
    TABLE_BODY_ROW = "table_body_row"
    FIGURE = "figure"
    FIGURE_CAPTION = "figure_caption"
    TABLE_CAPTION = "table_caption"
    CHART = "chart"
    QUOTE = "quote"
    CODE = "code"
    FOOTER_TEXT = "footer_text"
    HEADER_TEXT = "header_text"
    META = "meta"
    SIGNATURE = "signature"
    LETTERHEAD = "letterhead"


# ---------------------------------------------------------------------------
# Theme
# ---------------------------------------------------------------------------
class FontStack(BaseModel):
    """CJK / Latin font stacks kept independently — this is the field that
    fixes the "docx always uses the CJK font, even for Latin text" bug the
    spec calls out. ``renderer.py`` sets ``w:rFonts/@ascii`` from the west
    stack and ``w:rFonts/@eastAsia`` from the east stack on *every* run.
    """
    headingEast: str = '"Noto Serif SC", "Source Han Serif SC", "SimSun"'
    headingWest: str = '"Georgia", "Times New Roman"'
    bodyEast: str = '"Noto Sans SC", "PingFang SC", "Microsoft YaHei"'
    bodyWest: str = '"Calibri", "Arial", "Helvetica"'
    code: str = '"Consolas", "JetBrains Mono", "Courier New"'
    fallback: list[str] = Field(default_factory=lambda: ["sans-serif"])

    def heading_east_primary(self) -> str:
        return _first_family(self.headingEast) or "SimSun"

    def heading_west_primary(self) -> str:
        return _first_family(self.headingWest) or "Georgia"

    def body_east_primary(self) -> str:
        return _first_family(self.bodyEast) or "Microsoft YaHei"

    def body_west_primary(self) -> str:
        return _first_family(self.bodyWest) or "Calibri"

    def code_primary(self) -> str:
        return _first_family(self.code) or "Consolas"


class DocThemeTokens(BaseModel):
    text: str = "#1A202C"
    textMuted: str = "#5A667A"
    heading: str = "#1A365D"
    accent: str = "#9B2C2C"
    tableHeaderBg: str = "#1A365D"
    tableHeaderText: str = "#FFFFFF"
    tableBorder: str = "#CBD5E0"
    tableStripeBg: str = "#F4F6FA"
    linkColor: str = "#2C5282"
    codeBg: str = "#F4F6FA"
    codeText: str = "#1A202C"
    # extra colour ramp for chart series (matplotlib picks from this list so
    # chart colours stay in-theme instead of matplotlib's default palette).
    chart: list[str] = Field(default_factory=list)

    def palette(self) -> list[str]:
        base = [
            self.text, self.textMuted, self.heading, self.accent,
            self.tableHeaderBg, self.tableHeaderText, self.tableBorder,
            self.tableStripeBg, self.linkColor, self.codeBg, self.codeText,
        ]
        return [c.lower() for c in (base + list(self.chart)) if c]


class HeadingStyle(BaseModel):
    level: int
    fontSizePt: float
    bold: bool = True
    color: str = ""
    spaceBeforePt: float = 12.0
    spaceAfterPt: float = 6.0
    keepWithNext: bool = True
    outlineLevel: int = 0


class ParagraphStyle(BaseModel):
    fontSizePt: float = 12.0
    fontFamilyEast: str = ""
    fontFamilyWest: str = ""
    lineSpacing: float = 1.5
    firstLineIndentChars: float = 2.0     # character count, NOT a length unit
    spaceBeforePt: float = 0.0
    spaceAfterPt: float = 8.0
    align: Literal["left", "center", "right", "justify"] = "left"


class PageSetup(BaseModel):
    marginTopCm: float = 2.54
    marginBottomCm: float = 2.54
    marginLeftCm: float = 3.18
    marginRightCm: float = 3.18
    pageSize: Literal["A4", "Letter"] = "A4"
    orientation: Literal["portrait", "landscape"] = "portrait"


class HeaderFooterSpec(BaseModel):
    enabled: bool = False
    text: str = ""
    showPageNumber: bool = False
    alignment: Literal["left", "center", "right"] = "center"


class TableStyleTokens(BaseModel):
    variant: Literal["three_line", "grid", "borderless", "striped"] = "three_line"
    headerBg: str = ""
    borderColor: str = ""
    borderWidthPt: float = 0.75


class DocTheme(BaseModel):
    theme_id: str
    name: str
    family: Literal["base", "industry", "brand"] = "base"
    description: str = ""
    tokens: DocThemeTokens
    fonts: FontStack = Field(default_factory=FontStack)
    page: PageSetup = Field(default_factory=PageSetup)
    headings: dict[int, HeadingStyle] = Field(default_factory=dict)
    body: ParagraphStyle = Field(default_factory=ParagraphStyle)
    table: TableStyleTokens = Field(default_factory=TableStyleTokens)
    header: HeaderFooterSpec = Field(default_factory=HeaderFooterSpec)
    footer: HeaderFooterSpec = Field(default_factory=HeaderFooterSpec)


# ---------------------------------------------------------------------------
# Agent-facing content model (DocDesignSpec) — the only thing the agent authors
# ---------------------------------------------------------------------------
class TableCellSpec(BaseModel):
    text: str = ""
    colspan: int = 1
    rowspan: int = 1
    align: Literal["left", "center", "right"] = "left"


class TableContentSpec(BaseModel):
    rows: list[list[Any]] = Field(default_factory=list)   # str or TableCellSpec-ish dict
    col_widths_pct: list[float] = Field(default_factory=list)
    has_header_row: bool = True
    caption: str = ""


class ImageCrop(BaseModel):
    """Fractions of the source image (0..1), applied before fit."""
    left: float = 0.0
    top: float = 0.0
    right: float = 1.0
    bottom: float = 1.0


class ImageContent(BaseModel):
    """Field-compatible with ``ppt_engine.schema.ImageContent`` (path/asset_ref/
    fit/opacity/crop/alt_text) plus docx-specific layout fields."""
    path: str = ""
    asset_ref: str = ""
    fit: Literal["cover", "contain", "fill"] = "contain"
    opacity: float = 1.0
    crop: Optional[ImageCrop] = None
    alt_text: str = ""
    # --- docx-specific ---
    width_pct: float = 100.0          # relative to the section's usable width
    wrap: Literal["inline"] = "inline"
    caption: str = ""
    caption_numbering: bool = True

    def resolved_ref(self) -> str:
        return self.path or self.asset_ref


class ChartSeries(BaseModel):
    name: str = ""
    values: list[float] = Field(default_factory=list)


class ChartContent(BaseModel):
    """Aligned with ppt_engine.schema.ChartContent's type/categories/series
    vocabulary; docx always renders via matplotlib -> PNG (see design spec
    §1 "扩容增补" — no native chartML in Phase 1 or beyond)."""
    type: Literal["bar", "column", "line", "pie", "area"] = "column"
    categories: list[str] = Field(default_factory=list)
    series: list[ChartSeries] = Field(default_factory=list)
    insight: str = ""
    caption: str = ""
    width_pct: float = 100.0
    render_backend: Literal["image"] = "image"


class DiagramNode(BaseModel):
    node_id: str = ""
    text: str = ""
    shape: Literal["box", "rounded_box", "ellipse"] = "rounded_box"
    col: int = 0
    row: int = 0


class DiagramEdge(BaseModel):
    from_node: str = ""
    to_node: str = ""
    style: Literal["arrow", "line", "dashed_arrow"] = "arrow"
    label: str = ""


class DiagramContent(BaseModel):
    layout: Literal["flow_horizontal", "flow_vertical"] = "flow_horizontal"
    nodes: list[DiagramNode] = Field(default_factory=list)
    edges: list[DiagramEdge] = Field(default_factory=list)
    width_pct: float = 100.0


class CodeContentSpec(BaseModel):
    language: str = "text"
    code: str = ""
    annotation: str = ""


class DocContent(BaseModel):
    """Loose content bag — each section template reads the fields it needs."""
    title: str = ""
    subtitle: str = ""
    meta: str = ""
    author: str = ""
    date: str = ""
    heading: str = ""
    heading_level: int = 1
    paragraphs: list[str] = Field(default_factory=list)
    bullets: list[str] = Field(default_factory=list)
    numbered: list[str] = Field(default_factory=list)
    table: Optional[TableContentSpec] = None
    image: Optional[ImageContent] = None
    chart: Optional[ChartContent] = None
    diagram: Optional[DiagramContent] = None
    caption: str = ""
    quote: str = ""
    quote_author: str = ""
    code: Optional[CodeContentSpec] = None
    signature_block: list[str] = Field(default_factory=list)
    # Legacy semantic shorthand. New document specs should prefer ``canvas``.
    design_variant: Literal["editorial", "dossier", "technical", "gallery"] = "editorial"
    # CanvasPage is declared below with the rendered IR types. A forward
    # reference lets the agent specify it in the authoring-level content bag.
    canvas: Optional["PageDesign"] = None


class DocSectionSpec(BaseModel):
    template_id: str
    content: DocContent = Field(default_factory=DocContent)


class DocDesignSpec(BaseModel):
    spec_version: str = SCHEMA_VERSION
    doc_id: str = ""
    title: str = ""
    theme_id: str = "academic-report"
    sections: list[DocSectionSpec] = Field(default_factory=list)
    created_at: str = ""
    agent_version: str = "vonish-docx-engine-1.0"


# ---------------------------------------------------------------------------
# DocIR — deterministic, produced by templates/engine.py
# ---------------------------------------------------------------------------
class TextRun(BaseModel):
    text: str = ""
    bold: bool = False
    italic: bool = False
    underline: bool = False
    color: str = ""
    # ``fontFamily`` remains a compatibility shortcut.  New callers can set
    # script-specific fonts so a Chinese title never silently falls back when
    # a Latin face is requested for its neighbouring English text.
    fontFamily: str = ""
    fontFamilyEast: str = ""
    fontFamilyWest: str = ""


class TableCell(BaseModel):
    text: str = ""
    runs: list[TextRun] = Field(default_factory=list)
    colspan: int = 1
    rowspan: int = 1
    align: Literal["left", "center", "right"] = "left"


class TableContent(BaseModel):
    rows: list[list[TableCell]] = Field(default_factory=list)
    col_widths_pct: list[float] = Field(default_factory=list)
    has_header_row: bool = True
    caption: str = ""


class ListMeta(BaseModel):
    ordered: bool = False
    level: int = 0


class PageDesign(BaseModel):
    """A semantic CanvasPage placed behind normal, editable Word text.

    The design is deliberately token-based. It gives the model a real page
    composition surface without exposing brittle absolute Word coordinates.
    ``element_id`` on the owning DocElement is the stable patch target.
    """
    kind: Literal["cover", "closing", "chapter"] = "cover"
    variant: Literal["editorial", "dossier", "technical", "gallery"] = "editorial"
    template_id: Literal["cover-editorial", "chapter-brief", "closing-impact"] = "cover-editorial"
    background_image_path: str = ""
    background_fit: Literal["cover", "contain"] = "cover"
    gradient_strength: float = Field(default=0.14, ge=0.0, le=1.0)
    overlay_opacity: float = Field(default=0.44, ge=0.0, le=1.0)
    accent_opacity: float = Field(default=0.72, ge=0.0, le=1.0)
    line_weight_pt: float = Field(default=1.3, ge=0.25, le=8.0)
    border_weight_pt: float = Field(default=0.8, ge=0.0, le=8.0)


class Spacer(BaseModel):
    heightPt: float = 0.0


class DocElement(BaseModel):
    element_id: str
    role: ElementRole
    type: ElementType
    text: str = ""
    runs: list[TextRun] = Field(default_factory=list)
    style: Optional[ParagraphStyle] = None
    heading_level: Optional[int] = None
    table: Optional[TableContent] = None
    image: Optional[ImageContent] = None
    chart: Optional[ChartContent] = None
    diagram: Optional[DiagramContent] = None
    list_meta: Optional[ListMeta] = None
    page_design: Optional[PageDesign] = None
    spacer: Optional[Spacer] = None
    children: list["DocElement"] = Field(default_factory=list)
    source_references: list[str] = Field(default_factory=list)

    def flatten(self) -> list["DocElement"]:
        out = [self]
        for child in self.children:
            out.extend(child.flatten())
        return out


class Section(BaseModel):
    section_id: str
    page: PageSetup = Field(default_factory=PageSetup)
    header: Optional[HeaderFooterSpec] = None
    footer: Optional[HeaderFooterSpec] = None
    elements: list[DocElement] = Field(default_factory=list)


class DocIR(BaseModel):
    doc_ir_version: str = SCHEMA_VERSION
    doc_id: str = ""
    theme_id: str = ""
    sections: list[Section] = Field(default_factory=list)
    notes: str = ""

    def all_elements(self) -> list[DocElement]:
        """Flatten every element across every section (sections->elements->children)."""
        out: list[DocElement] = []
        for sec in self.sections:
            for el in sec.elements:
                out.extend(el.flatten())
        return out


# ---------------------------------------------------------------------------
# Engine result (Phase 1: no validation report yet, field kept for forward-
# compat with Phase 2 without breaking callers).
# ---------------------------------------------------------------------------
class DocResult(BaseModel):
    artifact_id: str = ""
    doc_id: str = ""
    title: str = ""
    theme_id: str = ""
    docx_path: str = ""
    doc_spec_path: str = ""
    doc_ir_path: str = ""
    manifest_path: str = ""
    previews: list[ArtifactPreview] = Field(default_factory=list)
    pages_meta: list[PageMeta] = Field(default_factory=list)
    # Renderer availability / per-page findings. A missing local Office
    # renderer is recorded explicitly rather than misreported as a pass.
    visual_qa: dict[str, Any] = Field(default_factory=dict)
    # Advisory DocSpec/DocIR design review persisted into the manifest after
    # generation. It never changes ``validation.deliverable``.
    design_review: dict[str, Any] = Field(default_factory=dict)
    # Linear snapshots taken by generate_document / patch_document /
    # revert_document. Kept as serializable dicts to avoid coupling the
    # document result to the PPT-specific ArtifactVersion model.
    versions: list[dict[str, Any]] = Field(default_factory=list)
    section_count: int = 0
    element_count: int = 0
    generation_log: list[str] = Field(default_factory=list)
    created_at: str = ""
    # Phase 2: populated when generate_document(run_quality_gate=True) (the
    # default). None means the quality gate was explicitly skipped — callers
    # must not treat a None validation as "passed", only as "not checked".
    validation: Optional[ValidationReport] = None
    repair_rounds: int = 0


DocContent.model_rebuild()
DocElement.model_rebuild()


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _first_family(stack: str) -> str:
    """First concrete font family name from a CSS-style font stack string."""
    if not stack:
        return ""
    first = stack.split(",")[0].strip()
    return first.strip('"').strip("'").strip()
