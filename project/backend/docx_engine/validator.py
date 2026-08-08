"""DocxValidator — deterministic quality gate over a rendered DocIR.

Quality axis for docx is **structure + layout convention, NOT absolute
geometry** (see design spec "核心立场" + roadmap Phase 2 risk note: "docx
没有 ppt_engine 式的『文字溢出检测』对应物(Word自动重排)"). This module
deliberately has NO analogue of ppt_engine's TEXT_OVERFLOW/OUT_OF_BOUNDS/
ELEMENT_OVERLAP checks — Word reflows content on its own, and the engine
never predicts pagination, so "does this element fit in a box" is not a
question docx_engine can or should answer.

Two rule families, mirroring the design spec's Validator 规则清单 table:

  * Structure (ERROR-severity, mostly ``FixStrategy.AGENT`` — a human/agent
    decision, not a mechanical fix): leftover placeholder text, heading
    level skips, ragged table rows, empty sections.
  * Layout/Typography (WARNING-severity, mostly ``FixStrategy.AUTO`` —
    mechanically fixable by autorepair.py): missing first-line indent on
    CJK body paragraphs, font-family chaos, heading/body contrast, missing
    figure captions, density (too-dense / too-sparse sections).

Validation runs against the **in-memory DocIR** (not a re-opened .docx),
unlike xlsx_engine's validator which re-opens the rendered file. This
mirrors ppt_engine's validator (which also validates ``SlideIR`` directly)
rather than xlsx's file-reopen approach, because docx rendering is a
one-shot "IR -> python-docx Document -> save" with no post-render mutation
path analogous to openpyxl's "open workbook, edit cells, re-save" — the
autorepair loop here mutates DocIR in place and re-renders, matching how
ppt_engine's ``repair_loop`` mutates ``SlideIR`` in place (see autorepair.py
docstring in this package for the render-after-repair contract).
"""
from __future__ import annotations

import re
from typing import Optional

from artifact_engine_shared.colors import contrast_ratio
from artifact_engine_shared.schema_base import (
    FixStrategy,
    Severity,
    SuggestedFix,
    ValidationReport,
    ValidatorIssue,
)
from artifact_engine_shared.validator_base import BaseValidator

from .schema import (
    DocElement,
    DocIR,
    DocTheme,
    ElementRole,
    ElementType,
    Section,
)

__all__ = ["DocxIssueType", "DocxValidator", "validate_document"]


# ---------------------------------------------------------------------------
# Issue type vocabulary (docx-specific; string-compatible with the shared
# IssueTypeBase convention documented in schema_base.py)
# ---------------------------------------------------------------------------
class DocxIssueType:
    # -- structure (ERROR) --
    PLACEHOLDER_LEFTOVER = "PLACEHOLDER_LEFTOVER"
    HEADING_LEVEL_SKIP = "HEADING_LEVEL_SKIP"
    TABLE_ROW_INCONSISTENT = "TABLE_ROW_INCONSISTENT"
    EMPTY_SECTION = "EMPTY_SECTION"
    EMPTY_HEADING_TEXT = "EMPTY_HEADING_TEXT"
    TABLE_EMPTY = "TABLE_EMPTY"
    # -- layout / typography (WARNING) --
    MISSING_FIRST_LINE_INDENT = "MISSING_FIRST_LINE_INDENT"
    FONT_CHAOS = "FONT_CHAOS"
    LOW_CONTRAST = "LOW_CONTRAST"
    IMAGE_MISSING_CAPTION = "IMAGE_MISSING_CAPTION"
    CONTENT_TOO_DENSE = "CONTENT_TOO_DENSE"
    CONTENT_TOO_SPARSE = "CONTENT_TOO_SPARSE"
    MISSING_COVER_BOOKEND = "MISSING_COVER_BOOKEND"
    MISSING_CLOSING_BOOKEND = "MISSING_CLOSING_BOOKEND"
    BOOKEND_TOO_PLAIN = "BOOKEND_TOO_PLAIN"
    LONG_DOCUMENT_NO_VISUAL_SUPPORT = "LONG_DOCUMENT_NO_VISUAL_SUPPORT"
    TOO_MANY_PLAIN_SECTIONS = "TOO_MANY_PLAIN_SECTIONS"
    RENDERED_PAGE_BLANK = "RENDERED_PAGE_BLANK"


# Placeholder leftovers the agent sometimes forgets to fill in. Matched
# case-insensitively; the bracket/brace forms are anchored loosely since
# agents vary punctuation ("[TODO]" / "【待填】" / "{{xxx}}").
_PLACEHOLDER_PATTERNS = [
    re.compile(r"\bTODO\b", re.IGNORECASE),
    re.compile(r"\bLOREM\s+IPSUM\b", re.IGNORECASE),
    re.compile(r"\{\{.*?\}\}"),
    re.compile(r"[\[【]\s*(待填|待补充|占位|placeholder|TBD|FIXME)\s*[\]】]", re.IGNORECASE),
    re.compile(r"待填写|待补充内容"),
]

# CJK code-point ranges used to decide "this paragraph is Chinese body text"
# for the first-line-indent check (design spec: 首行缩进 is a CJK-body
# convention, never enforced on Latin/English paragraphs).
_CJK_RE = re.compile(
    r"[一-鿿㐀-䶿豈-﫿]"
)

_DENSE_CHAR_THRESHOLD = 600   # a single paragraph beyond this is "too dense"
_SPARSE_ELEMENT_FLOOR = 1     # a non-empty section with <= this many elements is "too sparse"
_LONG_DOC_SECTION_FLOOR = 5
_LONG_DOC_CHAR_FLOOR = 2500
_PLAIN_SECTION_RATIO = 0.75
_CLOSING_TERMS = (
    "结语", "总结", "建议", "下一步", "后续", "收束", "结论",
    "closing", "conclusion", "recommendation", "next step", "summary",
)


def _is_cjk_text(text: str) -> bool:
    if not text:
        return False
    cjk = len(_CJK_RE.findall(text))
    return cjk >= max(4, len(text) // 4)


def _visible_text(el: DocElement) -> str:
    return (el.text or "").strip()


class DocxValidator(BaseValidator):
    """Deterministic quality gate for an in-memory ``DocIR``.

    ``blocking_issue_types`` = the structure-class ERROR set from the design
    spec. Layout/typography issues (font/contrast/indent/caption/density)
    never block delivery, matching the design spec's explicit "not absolute
    geometry" stance — those are auto-repaired where mechanical, and
    reported as WARNING otherwise.
    """

    blocking_issue_types: set[str] = {
        DocxIssueType.PLACEHOLDER_LEFTOVER,
        DocxIssueType.HEADING_LEVEL_SKIP,
        DocxIssueType.TABLE_ROW_INCONSISTENT,
        DocxIssueType.EMPTY_SECTION,
        DocxIssueType.EMPTY_HEADING_TEXT,
        DocxIssueType.TABLE_EMPTY,
        # A deliverable without designed bookends is not presentation-ready.
        DocxIssueType.MISSING_COVER_BOOKEND,
        DocxIssueType.MISSING_CLOSING_BOOKEND,
        DocxIssueType.BOOKEND_TOO_PLAIN,
    }

    def __init__(self) -> None:
        super().__init__()

    # -- public ----------------------------------------------------------
    def validate(self, doc_ir: DocIR, theme: Optional[DocTheme] = None) -> ValidationReport:
        issues: list[ValidatorIssue] = []

        for section in doc_ir.sections:
            issues += self._check_placeholder_leftovers(section)
            issues += self._check_heading_level_skip(section)
            issues += self._check_table_rows(section)
            issues += self._check_empty_section(section)
            issues += self._check_first_line_indent(section)
            issues += self._check_font_chaos(section, theme)
            issues += self._check_contrast(section, theme)
            issues += self._check_image_captions(section)
            issues += self._check_density(section)
        issues += self._check_bookends(doc_ir, theme)
        issues += self._check_document_visual_mix(doc_ir)

        return self._report(issues, artifact_id=doc_ir.doc_id)

    # -- structure: ① placeholder leftovers ------------------------------
    def _check_placeholder_leftovers(self, section: Section) -> list[ValidatorIssue]:
        out: list[ValidatorIssue] = []
        for el in section.elements:
            for target_text in self._texts_of(el):
                for pat in _PLACEHOLDER_PATTERNS:
                    m = pat.search(target_text)
                    if m:
                        out.append(self._issue(
                            type=DocxIssueType.PLACEHOLDER_LEFTOVER, severity=Severity.ERROR,
                            slide_id=section.section_id, element_id=el.element_id,
                            element_role=el.role.value,
                            message=(f"{el.element_id} ({el.role.value}) still contains "
                                     f"placeholder text: '{m.group(0)}'"),
                            current_value={"section": section.section_id, "element_id": el.element_id,
                                           "matched": m.group(0), "text": target_text[:120]},
                            fixable=False, fix_strategy=FixStrategy.AGENT,
                            suggested_fix=SuggestedFix(action="fill_placeholder_content",
                                                        parameters={"element_id": el.element_id})))
                        break  # one hit per element is enough signal
        return out

    def _texts_of(self, el: DocElement) -> list[str]:
        texts = [_visible_text(el)]
        if el.table is not None:
            for row in el.table.rows:
                for cell in row:
                    texts.append((cell.text or "").strip())
        for child in el.children:
            texts.extend(self._texts_of(child))
        return [t for t in texts if t]

    # -- structure: ② heading level skip ---------------------------------
    def _check_heading_level_skip(self, section: Section) -> list[ValidatorIssue]:
        out: list[ValidatorIssue] = []
        last_level = 0
        for el in section.elements:
            if el.type != ElementType.HEADING:
                continue
            level = el.heading_level or 0
            text = _visible_text(el)
            if not text:
                out.append(self._issue(
                    type=DocxIssueType.EMPTY_HEADING_TEXT, severity=Severity.ERROR,
                    slide_id=section.section_id, element_id=el.element_id,
                    element_role=el.role.value,
                    message=f"{el.element_id} is a heading (level {level}) with empty text",
                    current_value={"section": section.section_id, "element_id": el.element_id, "level": level},
                    fixable=False, fix_strategy=FixStrategy.AGENT,
                    suggested_fix=SuggestedFix(action="fill_heading_text",
                                                parameters={"element_id": el.element_id})))
            if last_level > 0 and level > last_level + 1:
                out.append(self._issue(
                    type=DocxIssueType.HEADING_LEVEL_SKIP, severity=Severity.ERROR,
                    slide_id=section.section_id, element_id=el.element_id,
                    element_role=el.role.value,
                    message=(f"{el.element_id} jumps from heading level {last_level} straight "
                             f"to level {level} — skips intermediate level(s)"),
                    current_value={"section": section.section_id, "element_id": el.element_id,
                                   "from_level": last_level, "to_level": level},
                    fixable=False, fix_strategy=FixStrategy.AGENT,
                    suggested_fix=SuggestedFix(action="fix_heading_ladder",
                                                parameters={"element_id": el.element_id})))
            if level > 0:
                last_level = level
        return out

    # -- structure: ③ table row/col consistency + empty table ------------
    def _check_table_rows(self, section: Section) -> list[ValidatorIssue]:
        out: list[ValidatorIssue] = []
        for el in section.elements:
            if el.type != ElementType.TABLE or el.table is None:
                continue
            rows = el.table.rows
            if not rows or (el.table.has_header_row and len(rows) <= 1) or \
                    all(not any((c.text or "").strip() for c in row) for row in rows):
                out.append(self._issue(
                    type=DocxIssueType.TABLE_EMPTY, severity=Severity.ERROR,
                    slide_id=section.section_id, element_id=el.element_id,
                    message=f"{el.element_id} has no data rows (only a header row, or is fully empty)",
                    current_value={"section": section.section_id, "element_id": el.element_id,
                                   "row_count": len(rows)},
                    fixable=False, fix_strategy=FixStrategy.AGENT,
                    suggested_fix=SuggestedFix(action="populate_table",
                                                parameters={"element_id": el.element_id})))
                continue
            col_counts = {len(row) for row in rows}
            if len(col_counts) > 1:
                out.append(self._issue(
                    type=DocxIssueType.TABLE_ROW_INCONSISTENT, severity=Severity.ERROR,
                    slide_id=section.section_id, element_id=el.element_id,
                    message=(f"{el.element_id} has inconsistent column counts across rows: "
                             f"{sorted(col_counts)}"),
                    current_value={"section": section.section_id, "element_id": el.element_id,
                                   "col_counts": sorted(col_counts)},
                    fixable=True, fix_strategy=FixStrategy.AUTO,
                    suggested_fix=SuggestedFix(action="pad_table_rows",
                                                parameters={"element_id": el.element_id})))
        return out

    # -- structure: ④ empty section ---------------------------------------
    def _check_empty_section(self, section: Section) -> list[ValidatorIssue]:
        meaningful = [el for el in section.elements if self._is_meaningful(el)]
        if meaningful:
            return []
        return [self._issue(
            type=DocxIssueType.EMPTY_SECTION, severity=Severity.ERROR,
            slide_id=section.section_id,
            message=f"Section '{section.section_id}' has no meaningful content",
            current_value={"section": section.section_id, "element_count": len(section.elements)},
            fixable=False, fix_strategy=FixStrategy.AGENT,
            suggested_fix=SuggestedFix(action="populate_section",
                                        parameters={"section_id": section.section_id})),
        ]

    def _is_meaningful(self, el: DocElement) -> bool:
        if el.type == ElementType.PAGE_BREAK:
            return False
        if el.type == ElementType.PAGE_DESIGN and el.page_design is not None:
            return True
        if _visible_text(el):
            return True
        if el.table is not None and el.table.rows:
            return True
        if el.image is not None and (el.image.path or el.image.asset_ref):
            return True
        if el.chart is not None and el.chart.series:
            return True
        if el.diagram is not None and el.diagram.nodes:
            return True
        return False

    # -- layout: ⑤ first-line indent on CJK body paragraphs ---------------
    def _check_first_line_indent(self, section: Section) -> list[ValidatorIssue]:
        out: list[ValidatorIssue] = []
        for el in section.elements:
            if el.type != ElementType.PARAGRAPH or el.role != ElementRole.BODY:
                continue
            text = _visible_text(el)
            if not _is_cjk_text(text):
                continue
            indent = el.style.firstLineIndentChars if el.style else 0.0
            if not indent or indent <= 0:
                out.append(self._issue(
                    type=DocxIssueType.MISSING_FIRST_LINE_INDENT, severity=Severity.WARNING,
                    slide_id=section.section_id, element_id=el.element_id,
                    element_role=el.role.value,
                    message=f"{el.element_id} is a Chinese body paragraph with no first-line indent",
                    current_value={"section": section.section_id, "element_id": el.element_id},
                    fixable=True, fix_strategy=FixStrategy.AUTO,
                    suggested_fix=SuggestedFix(action="add_first_line_indent",
                                                parameters={"element_id": el.element_id})))
        return out

    # -- layout: ⑥ font chaos (>N distinct families used in one section) --
    def _check_font_chaos(self, section: Section, theme: Optional[DocTheme]) -> list[ValidatorIssue]:
        if theme is None:
            return []
        allowed = {
            theme.fonts.heading_east_primary(), theme.fonts.heading_west_primary(),
            theme.fonts.body_east_primary(), theme.fonts.body_west_primary(),
            theme.fonts.code_primary(),
        }
        allowed = {f for f in allowed if f}
        offenders: dict[str, list[str]] = {}
        for el in section.elements:
            for run in el.runs:
                fam = (run.fontFamily or "").strip()
                if fam and fam not in allowed:
                    offenders.setdefault(fam, []).append(el.element_id)
        if not offenders:
            return []
        # Any font family used outside the theme's declared heading/body/code
        # roles is flagged — the design spec's ">3 fontFamily" framing is
        # really about "did the theme's font contract get bypassed at all";
        # since templates never author raw fontFamily values themselves
        # (only patch_document / hand-edited specs could introduce one),
        # a single rogue family is already a signal worth surfacing.
        sample_elements = sorted({eid for ids in offenders.values() for eid in ids})[:5]
        return [self._issue(
            type=DocxIssueType.FONT_CHAOS, severity=Severity.WARNING,
            slide_id=section.section_id, element_ids=sample_elements,
            message=(f"Section '{section.section_id}' uses font families outside the theme's "
                     f"declared roles: {sorted(offenders.keys())}"),
            current_value={"section": section.section_id, "rogue_fonts": sorted(offenders.keys())},
            fixable=True, fix_strategy=FixStrategy.AUTO,
            suggested_fix=SuggestedFix(action="map_font_to_theme_role",
                                        parameters={"section_id": section.section_id})),
        ]

    # -- layout: ⑦ heading/body colour contrast (reuses shared colours.py) --
    def _check_contrast(self, section: Section, theme: Optional[DocTheme]) -> list[ValidatorIssue]:
        if theme is None:
            return []
        out: list[ValidatorIssue] = []
        # docx is always printed on a white page — contrast is always
        # measured against white, never a themed background (unlike ppt
        # slides which can have coloured backgrounds).
        bg = "#FFFFFF"
        for el in section.elements:
            if el.type not in (ElementType.HEADING, ElementType.PARAGRAPH):
                continue
            for run in el.runs:
                color = run.color or theme.tokens.text
                if not color:
                    continue
                ratio = contrast_ratio(color, bg)
                if ratio < 4.5:
                    out.append(self._issue(
                        type=DocxIssueType.LOW_CONTRAST, severity=Severity.WARNING,
                        slide_id=section.section_id, element_id=el.element_id,
                        element_role=el.role.value,
                        message=(f"{el.element_id} text colour {color} has contrast ratio "
                                 f"{ratio:.2f}:1 against white (WCAG AA needs >= 4.5:1)"),
                        current_value={"section": section.section_id, "element_id": el.element_id,
                                       "color": color, "contrast_ratio": round(ratio, 2)},
                        fixable=True, fix_strategy=FixStrategy.AUTO,
                        suggested_fix=SuggestedFix(action="fix_contrast",
                                                    parameters={"element_id": el.element_id})))
                    break  # one flag per element
        return out

    # -- layout: ⑧ figure without caption ---------------------------------
    def _check_image_captions(self, section: Section) -> list[ValidatorIssue]:
        out: list[ValidatorIssue] = []
        elements = section.elements
        for idx, el in enumerate(elements):
            if el.type not in (ElementType.IMAGE, ElementType.CHART, ElementType.DIAGRAM):
                continue
            has_caption = False
            if el.type == ElementType.IMAGE and el.image and el.image.caption:
                has_caption = True
            elif el.type == ElementType.CHART and el.chart and el.chart.caption:
                has_caption = True
            if not has_caption:
                nxt = elements[idx + 1] if idx + 1 < len(elements) else None
                if nxt is not None and nxt.type == ElementType.CAPTION:
                    has_caption = True
            if not has_caption:
                out.append(self._issue(
                    type=DocxIssueType.IMAGE_MISSING_CAPTION, severity=Severity.WARNING,
                    slide_id=section.section_id, element_id=el.element_id,
                    element_role=el.role.value,
                    message=f"{el.element_id} ({el.type.value}) has no caption",
                    current_value={"section": section.section_id, "element_id": el.element_id,
                                   "type": el.type.value},
                    fixable=True, fix_strategy=FixStrategy.AUTO,
                    suggested_fix=SuggestedFix(action="insert_figure_caption",
                                                parameters={"element_id": el.element_id,
                                                             "index": idx})))
        return out

    # -- layout: ⑨ density (too-dense paragraph / too-sparse section) -----
    def _check_density(self, section: Section) -> list[ValidatorIssue]:
        out: list[ValidatorIssue] = []
        meaningful = [el for el in section.elements if self._is_meaningful(el)]
        if meaningful and len(meaningful) <= _SPARSE_ELEMENT_FLOOR:
            out.append(self._issue(
                type=DocxIssueType.CONTENT_TOO_SPARSE, severity=Severity.WARNING,
                slide_id=section.section_id,
                message=(f"Section '{section.section_id}' has only {len(meaningful)} "
                         f"content element(s) — looks unusually sparse"),
                current_value={"section": section.section_id, "element_count": len(meaningful)},
                fixable=False, fix_strategy=FixStrategy.AGENT,
                suggested_fix=SuggestedFix(action="expand_section_content",
                                            parameters={"section_id": section.section_id})))
        for el in section.elements:
            if el.type != ElementType.PARAGRAPH:
                continue
            text = _visible_text(el)
            if len(text) > _DENSE_CHAR_THRESHOLD:
                out.append(self._issue(
                    type=DocxIssueType.CONTENT_TOO_DENSE, severity=Severity.WARNING,
                    slide_id=section.section_id, element_id=el.element_id,
                    element_role=el.role.value,
                    message=(f"{el.element_id} is a single paragraph of {len(text)} characters "
                             f"— consider splitting for readability"),
                    current_value={"section": section.section_id, "element_id": el.element_id,
                                   "char_count": len(text)},
                    fixable=False, fix_strategy=FixStrategy.AGENT,
                    suggested_fix=SuggestedFix(action="split_dense_paragraph",
                                                parameters={"element_id": el.element_id})))
        return out

    # -- layout: ⑩ document-level bookends -------------------------------
    def _check_bookends(self, doc_ir: DocIR, theme: Optional[DocTheme]) -> list[ValidatorIssue]:
        if theme is not None and theme.theme_id == "letter-formal":
            return []
        sections = doc_ir.sections
        if not sections:
            return []
        out: list[ValidatorIssue] = []
        first = sections[0]
        last = sections[-1]
        if not self._section_has_role(first, ElementRole.TITLE):
            out.append(self._issue(
                type=DocxIssueType.MISSING_COVER_BOOKEND, severity=Severity.ERROR,
                slide_id=first.section_id,
                message="Non-letter document does not start with a cover-style title section",
                current_value={"section": first.section_id},
                fixable=False, fix_strategy=FixStrategy.AGENT,
                suggested_fix=SuggestedFix(action="add_designed_cover_page",
                                            parameters={"position": "start"})))
        elif self._bookend_is_plain(first, is_cover=True):
            out.append(self._issue(
                type=DocxIssueType.BOOKEND_TOO_PLAIN, severity=Severity.ERROR,
                slide_id=first.section_id,
                message="Cover bookend is mostly plain title/meta text; add a subtitle, hero image, chart, or diagram for a polished document",
                current_value={"section": first.section_id, "bookend": "cover"},
                fixable=False, fix_strategy=FixStrategy.AGENT,
                suggested_fix=SuggestedFix(action="redesign_cover_bookend",
                                            parameters={"section_id": first.section_id})))

        closing_text = " ".join(self._section_texts(last)).lower()
        if len(sections) > 1 and not any(term in closing_text for term in _CLOSING_TERMS):
            out.append(self._issue(
                type=DocxIssueType.MISSING_CLOSING_BOOKEND, severity=Severity.ERROR,
                slide_id=last.section_id,
                message="Non-letter document does not end with a clear closing/conclusion/recommendation section",
                current_value={"section": last.section_id, "text_sample": closing_text[:160]},
                fixable=False, fix_strategy=FixStrategy.AGENT,
                suggested_fix=SuggestedFix(action="add_closing_summary",
                                            parameters={"position": "end"})))
        elif len(sections) > 1 and self._bookend_is_plain(last, is_cover=False):
            out.append(self._issue(
                type=DocxIssueType.BOOKEND_TOO_PLAIN, severity=Severity.ERROR,
                slide_id=last.section_id,
                message="Closing bookend is too sparse; add synthesis, next steps, or a final supporting visual",
                current_value={"section": last.section_id, "bookend": "closing"},
                fixable=False, fix_strategy=FixStrategy.AGENT,
                suggested_fix=SuggestedFix(action="redesign_closing_bookend",
                                            parameters={"section_id": last.section_id})))
        return out

    def _section_has_role(self, section: Section, role: ElementRole) -> bool:
        return any(el.role == role for el in section.elements)

    def _section_has_visual(self, section: Section) -> bool:
        return any(el.type in (ElementType.IMAGE, ElementType.CHART, ElementType.DIAGRAM, ElementType.PAGE_DESIGN)
                   for el in section.elements)

    def _section_has_table(self, section: Section) -> bool:
        return any(el.type == ElementType.TABLE for el in section.elements)

    def _section_texts(self, section: Section) -> list[str]:
        out: list[str] = []
        for el in section.elements:
            out.extend(self._texts_of(el))
        return out

    def _bookend_is_plain(self, section: Section, *, is_cover: bool) -> bool:
        if self._section_has_visual(section):
            return False
        meaningful = [el for el in section.elements if self._is_meaningful(el)]
        if is_cover:
            has_subtitle = any(el.role == ElementRole.SUBTITLE for el in meaningful)
            return not has_subtitle or len(meaningful) <= 2
        body_paragraphs = [el for el in meaningful
                           if el.type == ElementType.PARAGRAPH and el.role == ElementRole.BODY]
        return len(body_paragraphs) <= 1

    # -- layout: ⑪ document-level visual/data mix ------------------------
    def _check_document_visual_mix(self, doc_ir: DocIR) -> list[ValidatorIssue]:
        sections = doc_ir.sections
        if not sections:
            return []
        out: list[ValidatorIssue] = []
        char_count = sum(len(t) for section in sections for t in self._section_texts(section))
        visual_sections = sum(1 for section in sections if self._section_has_visual(section))
        table_sections = sum(1 for section in sections if self._section_has_table(section))
        support_sections = visual_sections + table_sections

        if (len(sections) >= _LONG_DOC_SECTION_FLOOR or char_count >= _LONG_DOC_CHAR_FLOOR) and support_sections == 0:
            out.append(self._issue(
                type=DocxIssueType.LONG_DOCUMENT_NO_VISUAL_SUPPORT, severity=Severity.WARNING,
                slide_id=sections[0].section_id,
                message="Long/polished document has no tables, charts, diagrams, or images; add visual evidence where useful",
                current_value={"section_count": len(sections), "char_count": char_count},
                fixable=False, fix_strategy=FixStrategy.AGENT,
                suggested_fix=SuggestedFix(action="add_visual_or_data_sections",
                                            parameters={"minimum": 1})))

        plain_sections = [
            section for section in sections
            if not self._section_has_visual(section)
            and not self._section_has_table(section)
            and all(el.type in (
                ElementType.HEADING, ElementType.PARAGRAPH, ElementType.LIST_ITEM,
                ElementType.PAGE_BREAK,
            ) for el in section.elements)
        ]
        if len(sections) >= 4 and len(plain_sections) / max(1, len(sections)) >= _PLAIN_SECTION_RATIO:
            out.append(self._issue(
                type=DocxIssueType.TOO_MANY_PLAIN_SECTIONS, severity=Severity.WARNING,
                slide_id=plain_sections[0].section_id if plain_sections else sections[0].section_id,
                message="Most sections are plain narrative blocks; vary the document with tables, figures, quote blocks, code blocks, diagrams, or designed bookends",
                current_value={
                    "section_count": len(sections),
                    "plain_section_count": len(plain_sections),
                    "plain_ratio": round(len(plain_sections) / max(1, len(sections)), 2),
                },
                fixable=False, fix_strategy=FixStrategy.AGENT,
                suggested_fix=SuggestedFix(action="vary_section_templates",
                                            parameters={"plain_section_ratio_target": 0.6})))
        return out


def validate_document(doc_ir: DocIR, theme: Optional[DocTheme] = None) -> ValidationReport:
    return DocxValidator().validate(doc_ir, theme=theme)
