"""Built-in theme library for the XLSX engine.

Migrated from
``project/skill/Agent文档精美/improved-skills/xlsx/design_tokens.yaml``
(6 palettes: minimal/finance/ocean/sunset/forest/berry) — same colour
values, now a typed pydantic registry instead of a loose YAML file that no
tool actually read.

Each theme is a self-contained visual token set: header fill/text, alternate
row fill, border colour, chart series colours, and layout defaults (start
cell, row heights). Themes are a *collection* layer only — colour/font
choice here never blocks delivery (see xlsx-engine-design-spec.md: "visual
tokens are secondary, a finishing layer that never blocks").
"""
from __future__ import annotations

from pydantic import BaseModel, Field

__all__ = [
    "XlsxColorTokens",
    "XlsxTheme",
    "BUILTIN_THEMES",
    "DEFAULT_THEME_ID",
    "get_theme",
]


class XlsxColorTokens(BaseModel):
    bg_white: str = "FFFFFF"
    bg_light: str = "F5F5F5"
    header_bg: str = "333333"
    header_text: str = "FFFFFF"
    alt_row: str = "F9F9F9"
    border: str = "D0D0D0"
    text_dark: str = "000000"
    accent: str = "0066CC"
    series: list[str] = Field(default_factory=list)   # chart series colours, in order
    # Optional semantic extensions (kept per xlsx-engine-design-spec.md;
    # not consumed by Phase 1 renderer, reserved for later phases).
    positive: str = "28A745"
    negative: str = "FF0000"


class XlsxTheme(BaseModel):
    theme_id: str
    name: str = ""
    description: str = ""
    tokens: XlsxColorTokens = Field(default_factory=XlsxColorTokens)
    font_body: str = "Calibri"
    font_size_body: int = 11
    font_size_header: int = 11
    font_size_title: int = 22
    start_cell: str = "B2"
    header_row_height: float = 28
    data_row_height: float = 20
    title_row_height: float = 45


def _theme(**kw) -> XlsxTheme:
    return XlsxTheme(**kw)


MINIMAL = _theme(
    theme_id="minimal",
    name="极简 Minimal",
    description="Neutral grey header, subtle alt rows — default, non-financial.",
    tokens=XlsxColorTokens(
        bg_white="FFFFFF", bg_light="F5F5F5", header_bg="333333", header_text="FFFFFF",
        alt_row="F9F9F9", border="D0D0D0", text_dark="000000", accent="0066CC",
        series=["0066CC", "4A90D9", "E6F0FA", "333333", "D0D0D0"],
    ),
)

FINANCE = _theme(
    theme_id="finance",
    name="金融 Finance",
    description="Deep navy header, warm accent — financial models & reports.",
    tokens=XlsxColorTokens(
        bg_white="FFFFFF", bg_light="ECF0F1", header_bg="122B49", header_text="FFFFFF",
        alt_row="ECF0F1", border="D0D0D0", text_dark="122B49", accent="274C77",
        series=["122B49", "274C77", "3B6796", "D9E2F3"],
        positive="28A745", negative="FF0000",
    ),
)

OCEAN = _theme(
    theme_id="ocean",
    name="海洋 Ocean",
    description="Deep teal to pale cyan gradient series — clean data reports.",
    tokens=XlsxColorTokens(
        bg_white="FFFFFF", bg_light="EDF6F9", header_bg="0E4A6B", header_text="FFFFFF",
        alt_row="EDF6F9", border="CAF0F8", text_dark="0E4A6B", accent="3A7CA5",
        series=["0E4A6B", "3A7CA5", "5BC0BE", "90E0EF", "CAF0F8"],
    ),
)

SUNSET = _theme(
    theme_id="sunset",
    name="日落 Sunset",
    description="Warm red-orange-amber series — energetic dashboards.",
    tokens=XlsxColorTokens(
        bg_white="FFFFFF", bg_light="FFF5EB", header_bg="C75146", header_text="FFFFFF",
        alt_row="FFF5EB", border="F5DCC8", text_dark="C75146", accent="E8890C",
        series=["C75146", "E8890C", "F4A261", "E9C46A", "F5DCC8"],
    ),
)

FOREST = _theme(
    theme_id="forest",
    name="森林 Forest",
    description="Deep to pale green series — sustainability / growth reports.",
    tokens=XlsxColorTokens(
        bg_white="FFFFFF", bg_light="E8F5E9", header_bg="2D6A4F", header_text="FFFFFF",
        alt_row="E8F5E9", border="B7E4C7", text_dark="2D6A4F", accent="40916C",
        series=["2D6A4F", "40916C", "52B788", "74C69D", "B7E4C7"],
    ),
)

BERRY = _theme(
    theme_id="berry",
    name="莓果 Berry",
    description="Magenta-plum series — creative / marketing reports.",
    tokens=XlsxColorTokens(
        bg_white="FFFFFF", bg_light="FCF0F6", header_bg="7B2D58", header_text="FFFFFF",
        alt_row="FCF0F6", border="F2D8EA", text_dark="7B2D58", accent="A8578D",
        series=["7B2D58", "A8578D", "D4A5C3", "E8C4DA", "F2D8EA"],
    ),
)

BUILTIN_THEMES: dict[str, XlsxTheme] = {
    t.theme_id: t for t in [MINIMAL, FINANCE, OCEAN, SUNSET, FOREST, BERRY]
}
DEFAULT_THEME_ID = "minimal"


def get_theme(theme_id: str | None) -> XlsxTheme:
    if theme_id and theme_id in BUILTIN_THEMES:
        return BUILTIN_THEMES[theme_id]
    return BUILTIN_THEMES[DEFAULT_THEME_ID]
