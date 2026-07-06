"""DOCX auto-repair — AUTO-only, mechanical, unambiguous fixes.

Wraps ``artifact_engine_shared.autorepair_base.repair_loop`` (validate ->
apply AUTO fixes -> re-validate, <=3 rounds — same control flow ppt_engine
and xlsx_engine use). Unlike xlsx_engine (which mutates the already-saved
.xlsx file in place), this module mutates the **in-memory ``DocIR``**
directly, mirroring ppt_engine's approach: docx rendering is a one-shot
"IR -> python-docx Document -> save", so repair happens on the IR *before*
the (re-)render, not on the OOXML file after the fact.

Per the design spec's Autorepair 规则清单, only mechanical/unambiguous fixes
live here:
  * ``add_first_line_indent``     — set ``firstLineIndentChars`` on a CJK
                                     body paragraph that's missing one.
  * ``pad_table_rows``            — pad short rows with empty cells so every
                                     row in a table has the same column count
                                     (never truncates a long row — truncating
                                     could silently drop real data, which is
                                     not "mechanical and unambiguous").
  * ``map_font_to_theme_role``    — clear a rogue ``TextRun.fontFamily`` so
                                     the renderer falls back to the theme's
                                     heading/body/code font role.
  * ``fix_contrast``              — snap a low-contrast run colour to the
                                     theme's ``tokens.text``/``tokens.heading``
                                     (whichever the element role implies).
  * ``insert_figure_caption``     — insert a placeholder "图 N" CAPTION
                                     element right after an uncaptioned
                                     figure/chart/diagram. This is the one
                                     new precedent the design spec calls out
                                     explicitly: docx autorepair, unlike
                                     ppt_engine's, is allowed to INSERT a new
                                     element (ppt_engine's layout is
                                     deterministically generated once and
                                     autorepair never adds shapes to it).

Structural ERROR issues (PLACEHOLDER_LEFTOVER / HEADING_LEVEL_SKIP /
EMPTY_SECTION / EMPTY_HEADING_TEXT / TABLE_EMPTY) are ``fix_strategy=AGENT``
in the validator and are never touched here — guessing a fix for missing
content or a broken heading ladder would silently paper over a real defect
the agent (or user) needs to see and address themselves.
"""
from __future__ import annotations

from typing import Optional

from artifact_engine_shared.autorepair_base import repair_loop
from artifact_engine_shared.colors import contrast_ratio
from artifact_engine_shared.schema_base import FixStrategy, ValidationReport

from .schema import (
    DocElement,
    DocIR,
    DocTheme,
    ElementRole,
    ElementType,
    ParagraphStyle,
    Section,
    TableCell,
    TextRun,
)
from .validator import DocxValidator

__all__ = ["apply_auto_fixes", "docx_repair_loop"]


def apply_auto_fixes(doc_ir: DocIR, report: ValidationReport, theme: DocTheme) -> int:
    """Mutate ``doc_ir`` in place, resolving every ``fix_strategy == AUTO``
    issue in ``report``. Returns the count actually applied."""
    auto_issues = [i for i in report.issues if i.fix_strategy == FixStrategy.AUTO]
    if not auto_issues:
        return 0

    elements_by_id: dict[str, DocElement] = {}
    section_by_id: dict[str, Section] = {}
    for section in doc_ir.sections:
        section_by_id[section.section_id] = section
        for el in section.elements:
            elements_by_id[el.element_id] = el

    fixed = 0
    # insert_figure_caption mutates each section's element list (inserts a
    # new CAPTION element) — collect insertions per section and apply them
    # after the main scan so earlier-issue indices don't shift mid-loop.
    pending_captions: dict[str, list[tuple[int, DocElement]]] = {}

    for issue in auto_issues:
        action = issue.suggested_fix.action if issue.suggested_fix else ""
        params = issue.suggested_fix.parameters if issue.suggested_fix else {}
        element_id = params.get("element_id", "")

        try:
            if action == "add_first_line_indent":
                el = elements_by_id.get(element_id)
                if el is not None and _fix_first_line_indent(el):
                    issue.auto_fixed = True
                    fixed += 1

            elif action == "pad_table_rows":
                el = elements_by_id.get(element_id)
                if el is not None and _fix_pad_table_rows(el):
                    issue.auto_fixed = True
                    fixed += 1

            elif action == "map_font_to_theme_role":
                section_id = params.get("section_id", "")
                section = section_by_id.get(section_id)
                if section is not None and _fix_font_chaos(section, theme):
                    issue.auto_fixed = True
                    fixed += 1

            elif action == "fix_contrast":
                el = elements_by_id.get(element_id)
                if el is not None and _fix_contrast(el, theme):
                    issue.auto_fixed = True
                    fixed += 1

            elif action == "insert_figure_caption":
                section_id = issue.slide_id
                section = section_by_id.get(section_id)
                el = elements_by_id.get(element_id)
                index = params.get("index")
                if section is not None and el is not None and isinstance(index, int):
                    cap = _make_caption_placeholder(section, el)
                    pending_captions.setdefault(section_id, []).append((index, cap))
                    issue.auto_fixed = True
                    fixed += 1
        except Exception:
            continue

    # Apply queued caption insertions, highest index first per section so
    # earlier indices in the same section stay valid as we insert.
    for section_id, inserts in pending_captions.items():
        section = section_by_id.get(section_id)
        if section is None:
            continue
        for index, cap in sorted(inserts, key=lambda t: t[0], reverse=True):
            insert_at = min(index + 1, len(section.elements))
            section.elements.insert(insert_at, cap)

    return fixed


# ---------------------------------------------------------------------------
# individual fix actions
# ---------------------------------------------------------------------------
def _fix_first_line_indent(el: DocElement) -> bool:
    if el.style is None:
        el.style = ParagraphStyle()
    if el.style.firstLineIndentChars and el.style.firstLineIndentChars > 0:
        return False
    el.style.firstLineIndentChars = 2.0
    return True


def _fix_pad_table_rows(el: DocElement) -> bool:
    if el.table is None or not el.table.rows:
        return False
    max_cols = max(len(row) for row in el.table.rows)
    changed = False
    for row in el.table.rows:
        while len(row) < max_cols:
            row.append(TableCell(text=""))
            changed = True
    return changed


def _fix_font_chaos(section: Section, theme: DocTheme) -> bool:
    allowed = {
        theme.fonts.heading_east_primary(), theme.fonts.heading_west_primary(),
        theme.fonts.body_east_primary(), theme.fonts.body_west_primary(),
        theme.fonts.code_primary(),
    }
    allowed = {f for f in allowed if f}
    changed = False
    for el in section.elements:
        for run in el.runs:
            fam = (run.fontFamily or "").strip()
            if fam and fam not in allowed:
                # Clearing lets the renderer fall back to the theme's
                # heading/body/code role for this run's element type (see
                # renderer.py::_apply_run_style — an empty fontFamily always
                # resolves to the theme stack).
                run.fontFamily = ""
                changed = True
    return changed


def _fix_contrast(el: DocElement, theme: DocTheme) -> bool:
    target = theme.tokens.heading if el.type == ElementType.HEADING else theme.tokens.text
    changed = False
    for run in el.runs:
        color = run.color or theme.tokens.text
        if contrast_ratio(color, "#FFFFFF") < 4.5:
            run.color = target
            changed = True
    return changed


_caption_counters: dict[str, int] = {}


def _make_caption_placeholder(section: Section, target_el: DocElement) -> DocElement:
    """Build a placeholder '图 N' CAPTION element to insert right after an
    uncaptioned figure/chart/diagram. Numbering counts figures already
    present in this section (own count, not a global document counter —
    matches the design spec's "N is computed at generation time, not a
    live Word field" static-numbering stance)."""
    n = 1
    for el in section.elements:
        if el.type in (ElementType.IMAGE, ElementType.CHART, ElementType.DIAGRAM):
            n += 1
            if el.element_id == target_el.element_id:
                break
    text = f"图 {n}"
    return DocElement(
        element_id=f"{target_el.element_id}.autocap",
        role=ElementRole.FIGURE_CAPTION,
        type=ElementType.CAPTION,
        text=text,
        runs=[TextRun(text=text, italic=True, color=theme_muted_or_default())],
        style=ParagraphStyle(
            fontSizePt=10.0, lineSpacing=1.1, firstLineIndentChars=0.0,
            spaceBeforePt=2.0, spaceAfterPt=10.0, align="center",
        ),
    )


def theme_muted_or_default() -> str:
    # Kept as a tiny helper (rather than threading theme through
    # _make_caption_placeholder) so the caption placeholder stays legible
    # even if called without full theme context; renderer-level colour
    # correctness for captions is already handled by the normal render path
    # for agent-authored captions — this only covers the AUTO-inserted stub.
    return "#5A667A"


def docx_repair_loop(
    doc_ir: DocIR,
    theme: DocTheme,
    *,
    max_rounds: int = 3,
) -> tuple[ValidationReport, int]:
    """Validate + auto-fix ``doc_ir`` in place, up to ``max_rounds`` times.
    Thin wrapper around the shared ``repair_loop`` control flow — mirrors
    ppt_engine's in-memory-IR repair shape (as opposed to xlsx_engine's
    file-reopen shape; see this module's docstring)."""

    def _validate() -> ValidationReport:
        return DocxValidator().validate(doc_ir, theme=theme)

    def _apply(report: ValidationReport) -> int:
        return apply_auto_fixes(doc_ir, report, theme)

    return repair_loop(validate=_validate, apply_fixes=_apply, max_rounds=max_rounds)
