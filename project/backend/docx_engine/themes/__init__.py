"""Built-in theme library for the DOCX engine.

Each theme is a complete, self-consistent design system: colour tokens,
CJK/Latin font stacks, page geometry, heading-level typography and table
style. The agent only ever references a theme by id — it never picks raw
colours/fonts/margins (same red line as ppt_engine).

Four themes per the design spec §"内置主题":
  * academic-report — serif headings, 1.5x line spacing, first-line indent
  * business-formal  — sans headings, deep-blue three-line table header
  * tech-memo        — monospace-heavy, compact line spacing, H1-H4
  * letter-formal    — no heading ladder, letterhead/signature roles, narrow
                        margins, right-aligned closing
"""
from __future__ import annotations

from ..schema import (
    DocTheme,
    DocThemeTokens,
    FontStack,
    HeaderFooterSpec,
    HeadingStyle,
    PageSetup,
    ParagraphStyle,
    TableStyleTokens,
)

_CN_SERIF = '"Noto Serif SC", "Source Han Serif SC", "SimSun"'
_CN_SANS = '"Noto Sans SC", "PingFang SC", "Microsoft YaHei"'
_EN_SERIF = '"Georgia", "Times New Roman"'
_EN_SANS = '"Calibri", "Arial", "Helvetica"'
_CODE = '"Consolas", "JetBrains Mono", "Courier New"'


def _theme(**kw) -> DocTheme:
    return DocTheme(**kw)


ACADEMIC_REPORT = _theme(
    theme_id="academic-report",
    name="学术报告 Academic Report",
    family="base",
    description="Serif headings, 1.5x line spacing, first-line indent — theses & academic reports.",
    tokens=DocThemeTokens(
        text="#1A202C", textMuted="#5A667A", heading="#1A365D", accent="#9B2C2C",
        tableHeaderBg="#1A365D", tableHeaderText="#FFFFFF", tableBorder="#4A5568",
        tableStripeBg="#F4F6FA", linkColor="#2C5282", codeBg="#F4F6FA", codeText="#1A202C",
        chart=["#1A365D", "#9B2C2C", "#2C5282", "#2F855A", "#6B46C1", "#B7791F"],
    ),
    fonts=FontStack(headingEast=_CN_SERIF, headingWest=_EN_SERIF,
                    bodyEast=_CN_SANS, bodyWest=_EN_SANS, code=_CODE),
    page=PageSetup(marginTopCm=2.8, marginBottomCm=2.8, marginLeftCm=3.0, marginRightCm=2.5),
    headings={
        1: HeadingStyle(level=1, fontSizePt=18, bold=True, color="#1A365D",
                        spaceBeforePt=18, spaceAfterPt=10, outlineLevel=0),
        2: HeadingStyle(level=2, fontSizePt=15, bold=True, color="#1A365D",
                        spaceBeforePt=14, spaceAfterPt=8, outlineLevel=1),
        3: HeadingStyle(level=3, fontSizePt=13, bold=True, color="#2C5282",
                        spaceBeforePt=12, spaceAfterPt=6, outlineLevel=2),
        4: HeadingStyle(level=4, fontSizePt=12, bold=True, color="#2C5282",
                        spaceBeforePt=10, spaceAfterPt=6, outlineLevel=3),
    },
    body=ParagraphStyle(fontSizePt=12, lineSpacing=1.5, firstLineIndentChars=2.0,
                        spaceBeforePt=0, spaceAfterPt=8, align="justify"),
    table=TableStyleTokens(variant="three_line", headerBg="#1A365D", borderColor="#1A202C",
                           borderWidthPt=1.0),
    header=HeaderFooterSpec(enabled=False),
    footer=HeaderFooterSpec(enabled=True, showPageNumber=True, alignment="center"),
)

BUSINESS_FORMAL = _theme(
    theme_id="business-formal",
    name="商业公文 Business Formal",
    family="base",
    description="Sans headings, deep-blue three-line table header — proposals & business reports.",
    tokens=DocThemeTokens(
        text="#1A2433", textMuted="#5B6B82", heading="#1E3A5F", accent="#C9A227",
        tableHeaderBg="#1E3A5F", tableHeaderText="#FFFFFF", tableBorder="#1E3A5F",
        tableStripeBg="#EEF2F8", linkColor="#4A6FA5", codeBg="#EEF2F8", codeText="#1A2433",
        chart=["#1E3A5F", "#C9A227", "#4A6FA5", "#2F855A", "#805AD5", "#DD6B20"],
    ),
    fonts=FontStack(headingEast=_CN_SANS, headingWest=_EN_SANS,
                    bodyEast=_CN_SANS, bodyWest=_EN_SANS, code=_CODE),
    page=PageSetup(marginTopCm=2.54, marginBottomCm=2.54, marginLeftCm=3.18, marginRightCm=3.18),
    headings={
        1: HeadingStyle(level=1, fontSizePt=17, bold=True, color="#1E3A5F",
                        spaceBeforePt=16, spaceAfterPt=8, outlineLevel=0),
        2: HeadingStyle(level=2, fontSizePt=14, bold=True, color="#1E3A5F",
                        spaceBeforePt=12, spaceAfterPt=6, outlineLevel=1),
        3: HeadingStyle(level=3, fontSizePt=12.5, bold=True, color="#4A6FA5",
                        spaceBeforePt=10, spaceAfterPt=6, outlineLevel=2),
        4: HeadingStyle(level=4, fontSizePt=12, bold=True, color="#4A6FA5",
                        spaceBeforePt=8, spaceAfterPt=4, outlineLevel=3),
    },
    body=ParagraphStyle(fontSizePt=11.5, lineSpacing=1.3, firstLineIndentChars=2.0,
                        spaceBeforePt=0, spaceAfterPt=8, align="left"),
    table=TableStyleTokens(variant="three_line", headerBg="#1E3A5F", borderColor="#1E3A5F",
                           borderWidthPt=1.0),
    header=HeaderFooterSpec(enabled=True, text="", showPageNumber=False, alignment="right"),
    footer=HeaderFooterSpec(enabled=True, showPageNumber=True, alignment="center"),
)

TECH_MEMO = _theme(
    theme_id="tech-memo",
    name="技术备忘 Tech Memo",
    family="base",
    description="Monospace-heavy, compact spacing, clear H1-H4 ladder — specs & technical memos.",
    tokens=DocThemeTokens(
        text="#1A202C", textMuted="#5A667A", heading="#0F172A", accent="#3B82F6",
        tableHeaderBg="#0F172A", tableHeaderText="#F1F5F9", tableBorder="#334155",
        tableStripeBg="#F1F5F9", linkColor="#3B82F6", codeBg="#0F172A", codeText="#E2E8F0",
        chart=["#3B82F6", "#22D3EE", "#A78BFA", "#F472B6", "#34D399", "#FBBF24"],
    ),
    fonts=FontStack(headingEast=_CN_SANS, headingWest=_EN_SANS,
                    bodyEast=_CN_SANS, bodyWest=_EN_SANS, code=_CODE),
    page=PageSetup(marginTopCm=2.2, marginBottomCm=2.2, marginLeftCm=2.5, marginRightCm=2.5),
    headings={
        1: HeadingStyle(level=1, fontSizePt=16, bold=True, color="#0F172A",
                        spaceBeforePt=14, spaceAfterPt=6, outlineLevel=0),
        2: HeadingStyle(level=2, fontSizePt=13.5, bold=True, color="#0F172A",
                        spaceBeforePt=10, spaceAfterPt=5, outlineLevel=1),
        3: HeadingStyle(level=3, fontSizePt=12, bold=True, color="#3B82F6",
                        spaceBeforePt=8, spaceAfterPt=4, outlineLevel=2),
        4: HeadingStyle(level=4, fontSizePt=11, bold=True, color="#3B82F6",
                        spaceBeforePt=6, spaceAfterPt=4, outlineLevel=3),
    },
    body=ParagraphStyle(fontSizePt=10.5, lineSpacing=1.15, firstLineIndentChars=0.0,
                        spaceBeforePt=0, spaceAfterPt=6, align="left"),
    table=TableStyleTokens(variant="three_line", headerBg="#0F172A", borderColor="#334155",
                           borderWidthPt=0.75),
    header=HeaderFooterSpec(enabled=False),
    footer=HeaderFooterSpec(enabled=True, showPageNumber=True, alignment="right"),
)

LETTER_FORMAL = _theme(
    theme_id="letter-formal",
    name="正式信函 Letter Formal",
    family="base",
    description="No heading ladder — letterhead/signature roles, narrow margins, right-aligned closing.",
    tokens=DocThemeTokens(
        text="#1A202C", textMuted="#5A667A", heading="#1A202C", accent="#2C5282",
        tableHeaderBg="#2C5282", tableHeaderText="#FFFFFF", tableBorder="#CBD5E0",
        tableStripeBg="#F4F6FA", linkColor="#2C5282", codeBg="#F4F6FA", codeText="#1A202C",
        chart=["#2C5282", "#9B2C2C", "#2F855A", "#6B46C1"],
    ),
    fonts=FontStack(headingEast=_CN_SERIF, headingWest=_EN_SERIF,
                    bodyEast=_CN_SANS, bodyWest=_EN_SANS, code=_CODE),
    page=PageSetup(marginTopCm=2.0, marginBottomCm=2.0, marginLeftCm=2.2, marginRightCm=2.2),
    headings={
        # letters don't use a heading ladder in the usual sense, but keep a
        # minimal H1 definition so a letter-body template can still emit a
        # subject line if the agent supplies one.
        1: HeadingStyle(level=1, fontSizePt=13, bold=True, color="#1A202C",
                        spaceBeforePt=6, spaceAfterPt=10, outlineLevel=0),
    },
    body=ParagraphStyle(fontSizePt=12, lineSpacing=1.4, firstLineIndentChars=0.0,
                        spaceBeforePt=0, spaceAfterPt=10, align="left"),
    table=TableStyleTokens(variant="three_line", headerBg="#2C5282", borderColor="#CBD5E0",
                           borderWidthPt=0.75),
    header=HeaderFooterSpec(enabled=False),
    footer=HeaderFooterSpec(enabled=False),
)

BUILTIN_THEMES: dict[str, DocTheme] = {
    t.theme_id: t for t in (ACADEMIC_REPORT, BUSINESS_FORMAL, TECH_MEMO, LETTER_FORMAL)
}
DEFAULT_THEME_ID = "academic-report"
