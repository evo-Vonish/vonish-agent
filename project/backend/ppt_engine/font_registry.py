"""Installed-font resolution for editable PowerPoint output.

PowerPoint stores Latin, East Asian and complex-script typefaces separately.
Writing only ``run.font.name`` leaves CJK rendering to Office theme fallback,
which makes a deck look different across PowerPoint, WPS and LibreOffice.
This module resolves a theme's CSS-like stacks against fonts actually
available on the host before the renderer writes OOXML.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path


_FONT_SUFFIXES = {".ttf", ".ttc", ".otf", ".otc"}
_GENERIC_FAMILIES = {
    "serif", "sans-serif", "sans serif", "monospace", "system-ui",
    "cursive", "fantasy", "ui-sans-serif", "ui-serif", "ui-monospace",
}

_FALLBACKS = {
    "latin": ("Aptos", "Calibri", "Arial", "Helvetica", "DejaVu Sans", "Liberation Sans"),
    "east_asia": (
        "Microsoft YaHei", "Microsoft YaHei UI", "DengXian", "SimSun",
        "Noto Sans CJK SC", "Noto Sans SC", "Source Han Sans SC", "PingFang SC",
    ),
    "code": ("Cascadia Mono", "Consolas", "JetBrains Mono", "DejaVu Sans Mono", "Liberation Mono"),
}


class FontResolutionError(RuntimeError):
    """Raised only when no usable installed font exists for a required slot."""


def _font_dirs() -> list[Path]:
    configured = [Path(p) for p in os.environ.get("VONISH_FONT_DIRS", "").split(os.pathsep) if p]
    windows = os.environ.get("WINDIR", r"C:\\Windows")
    defaults = [
        Path(windows) / "Fonts",
        Path.home() / "AppData" / "Local" / "Microsoft" / "Windows" / "Fonts",
        Path.home() / ".fonts",
        Path.home() / ".local" / "share" / "fonts",
        Path("/usr/share/fonts"),
        Path("/usr/local/share/fonts"),
        Path("/Library/Fonts"),
        Path("/System/Library/Fonts"),
    ]
    seen: set[Path] = set()
    return [path for path in configured + defaults if path.exists() and not (path in seen or seen.add(path))]


def _css_stack(stack: str) -> list[str]:
    """Parse a compact CSS-style font stack without treating generic names as fonts."""
    values: list[str] = []
    for raw in (stack or "").split(","):
        value = raw.strip().strip("\"").strip("'").strip()
        if value and value.casefold() not in _GENERIC_FAMILIES:
            values.append(value)
    return values


@lru_cache(maxsize=1)
def installed_font_index() -> dict[str, str]:
    """Return ``normalized family -> font file`` for local system fonts.

    ``fontTools`` is intentionally used instead of guessing from filenames:
    collection files and localized Windows font names otherwise resolve badly.
    The result is cached for the backend process because scanning is expensive.
    """
    try:
        from fontTools.ttLib import TTFont
    except ImportError as exc:  # pragma: no cover - dependency is declared
        raise FontResolutionError("fontTools is required for PPT font resolution") from exc

    index: dict[str, str] = {}
    for directory in _font_dirs():
        try:
            candidates = directory.rglob("*")
        except OSError:
            continue
        for path in candidates:
            if not path.is_file() or path.suffix.casefold() not in _FONT_SUFFIXES:
                continue
            font = None
            try:
                font = TTFont(str(path), fontNumber=0, lazy=True)
                names = font["name"].names
                for record in names:
                    if record.nameID not in (1, 16):
                        continue
                    try:
                        family = record.toUnicode().strip()
                    except Exception:
                        continue
                    if family:
                        index.setdefault(family.casefold(), str(path))
            except Exception:
                continue
            finally:
                if font is not None:
                    try:
                        font.close()
                    except Exception:
                        pass
    return index


@dataclass(frozen=True)
class ResolvedFont:
    family: str
    path: str
    source: str = "theme"


@dataclass
class ThemeFontPlan:
    """Concrete, host-resolved typefaces used by the renderer."""

    heading_latin: ResolvedFont
    heading_east_asia: ResolvedFont
    body_latin: ResolvedFont
    body_east_asia: ResolvedFont
    code_latin: ResolvedFont
    code_east_asia: ResolvedFont
    rejected: dict[str, list[str]] = field(default_factory=dict)

    def for_role(self, role: str) -> tuple[ResolvedFont, ResolvedFont, ResolvedFont]:
        if role == "heading":
            return self.heading_latin, self.heading_east_asia, self.heading_latin
        if role == "code":
            return self.code_latin, self.code_east_asia, self.code_latin
        return self.body_latin, self.body_east_asia, self.body_latin

    def primary_for(self, role: str) -> str:
        """A meaningful editable family for the IR/workbench label."""
        return self.for_role(role)[1].family

    def to_manifest(self) -> dict[str, object]:
        return {
            "heading": {"latin": self.heading_latin.family, "east_asia": self.heading_east_asia.family},
            "body": {"latin": self.body_latin.family, "east_asia": self.body_east_asia.family},
            "code": {"latin": self.code_latin.family, "east_asia": self.code_east_asia.family},
            "rejected_theme_fonts": self.rejected,
        }


class FontRegistry:
    def __init__(self, index: dict[str, str] | None = None) -> None:
        self._index = index if index is not None else installed_font_index()

    def _resolve(self, stack: str, slot: str, rejected: dict[str, list[str]], key: str) -> ResolvedFont:
        requested = _css_stack(stack)
        candidates = requested + list(_FALLBACKS[slot])
        missing: list[str] = []
        for family in candidates:
            path = self._index.get(family.casefold())
            if path:
                rejected[key] = missing
                return ResolvedFont(family=family, path=path,
                                    source="theme" if family in requested else "fallback")
            if family in requested:
                missing.append(family)
        rejected[key] = missing
        wanted = ", ".join(requested) or "(empty stack)"
        raise FontResolutionError(
            f"No installed font can satisfy {key}. Requested: {wanted}. "
            f"Install a compatible font or configure VONISH_FONT_DIRS.")

    def resolve_theme(self, theme) -> ThemeFontPlan:
        fonts = theme.fonts
        rejected: dict[str, list[str]] = {}
        return ThemeFontPlan(
            heading_latin=self._resolve(fonts.headingEnglish, "latin", rejected, "heading_latin"),
            heading_east_asia=self._resolve(fonts.headingChinese, "east_asia", rejected, "heading_east_asia"),
            body_latin=self._resolve(fonts.bodyEnglish, "latin", rejected, "body_latin"),
            body_east_asia=self._resolve(fonts.bodyChinese, "east_asia", rejected, "body_east_asia"),
            code_latin=self._resolve(fonts.code, "code", rejected, "code_latin"),
            code_east_asia=self._resolve(fonts.code, "east_asia", rejected, "code_east_asia"),
            rejected=rejected,
        )


def resolve_theme_fonts(theme) -> ThemeFontPlan:
    return FontRegistry().resolve_theme(theme)


def bind_font_plan(slides, plan: ThemeFontPlan) -> None:
    """Persist resolved families into SlideIR so later patch/revert is stable."""
    for slide in slides:
        for element in slide.all_elements():
            if element.text_style is not None:
                element.text_style.fontFamily = plan.primary_for(element.text_style.role)
