"""Pure colour math shared by every artifact engine (ppt/docx/xlsx).

Extracted from ``ppt_engine/validator.py`` (colour utilities) and
``ppt_engine/reference_analyzer.py`` (``_dedupe_palette``). All functions are
pure — no I/O, no pydantic, no format-specific imports — so they are safe for
any renderer/validator to import without pulling in python-pptx/docx/openpyxl.

ppt_engine keeps its own copies of ``_rgb``/``_rel_luminance``/etc. in
``validator.py`` for this Phase-0 step (see the wiring note in that module);
this module is the canonical home for docx_engine / xlsx_engine going
forward, and is what ppt_engine will import from once the (separately
approved) full migration happens.
"""
from __future__ import annotations

# How close two hex colours must be (Euclidean RGB distance) to be treated as
# "the same" colour when de-duping an extracted palette.
DEFAULT_DEDUPE_DISTANCE = 24.0
DEFAULT_MAX_PALETTE = 8


def rgb(hex_color: str) -> tuple[int, int, int]:
    """Parse ``#RGB``/``#RRGGBB`` (case-insensitive, with or without '#') to
    an (r, g, b) int tuple. Falls back to black on anything malformed."""
    h = (hex_color or "#000000").lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        return (0, 0, 0)
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except ValueError:
        return (0, 0, 0)


def relative_luminance(hex_color: str) -> float:
    """WCAG relative luminance of a hex colour, in [0, 1]."""
    def chan(c: int) -> float:
        s = c / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4
    r, g, b = rgb(hex_color)
    return 0.2126 * chan(r) + 0.7152 * chan(g) + 0.0722 * chan(b)


def contrast_ratio(fg: str, bg: str) -> float:
    """WCAG contrast ratio between two hex colours, in [1, 21]."""
    l1, l2 = relative_luminance(fg), relative_luminance(bg)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def color_distance(a: str, b: str) -> float:
    """Euclidean RGB distance between two hex colours (0 = identical)."""
    ra, ga, ba = rgb(a)
    rb, gb, bb = rgb(b)
    return ((ra - rb) ** 2 + (ga - gb) ** 2 + (ba - bb) ** 2) ** 0.5


def nearest_theme_color(color: str, palette: list[str]) -> str:
    """Nearest colour in ``palette`` to ``color`` (returns ``color`` unchanged
    if the palette is empty)."""
    if not palette:
        return color
    return min(palette, key=lambda c: color_distance(color, c))


def dedupe_palette(
    ranked: list[str],
    *,
    max_colors: int = DEFAULT_MAX_PALETTE,
    dedupe_distance: float = DEFAULT_DEDUPE_DISTANCE,
) -> list[str]:
    """Keep colours in the given (frequency) order, dropping near-duplicates.

    ``ranked`` should already be ordered by descending priority (e.g. usage
    frequency); the first occurrence of each visually-distinct colour wins.
    """
    kept: list[str] = []
    for color in ranked:
        if any(color_distance(color, k) <= dedupe_distance for k in kept):
            continue
        kept.append(color)
        if len(kept) >= max_colors:
            break
    return kept


def luma(hex_color: str) -> float:
    """Simple perceptual luma (0-255 scale, NOT the WCAG relative luminance).

    Used for "is this colour light or dark" bucketing (e.g. background
    selection), where a cheap 0-255 comparison threshold is more convenient
    than the 0-1 WCAG scale from :func:`relative_luminance`.
    """
    r, g, b = rgb(hex_color)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def is_valid_hex(value: str) -> bool:
    """True if ``value`` is a well-formed ``#RRGGBB`` string."""
    if not isinstance(value, str) or len(value) != 7 or value[0] != "#":
        return False
    try:
        int(value[1:], 16)
        return True
    except ValueError:
        return False


__all__ = [
    "DEFAULT_DEDUPE_DISTANCE",
    "DEFAULT_MAX_PALETTE",
    "rgb",
    "relative_luminance",
    "contrast_ratio",
    "color_distance",
    "nearest_theme_color",
    "dedupe_palette",
    "luma",
    "is_valid_hex",
]
