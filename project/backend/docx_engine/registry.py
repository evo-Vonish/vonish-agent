"""Theme & Template registries — lookup surface for the engine and the API.

Structural mirror of ``ppt_engine/registry.py`` (design spec: "registry.py:
结构照搬"), adapted to docx's two registries: themes (this module) and
section templates (``templates.recipes.TEMPLATE_REGISTRY``, imported lazily
below to avoid a circular import since templates/engine.py needs schema
types that also live near themes).
"""
from __future__ import annotations

from typing import Any

from .schema import DocTheme
from .themes import BUILTIN_THEMES, DEFAULT_THEME_ID


class DocThemeRegistry:
    def __init__(self) -> None:
        self._themes: dict[str, DocTheme] = dict(BUILTIN_THEMES)

    def get(self, theme_id: str | None) -> DocTheme:
        if theme_id and theme_id in self._themes:
            return self._themes[theme_id]
        return self._themes[DEFAULT_THEME_ID]

    def has(self, theme_id: str) -> bool:
        return theme_id in self._themes

    def register(self, theme: DocTheme) -> None:
        self._themes[theme.theme_id] = theme

    def list_ids(self) -> list[str]:
        return list(self._themes.keys())

    def summaries(self) -> list[dict[str, Any]]:
        out = []
        for t in self._themes.values():
            mode = "letter" if t.theme_id == "letter-formal" else "document"
            out.append({
                "theme_id": t.theme_id,
                "name": t.name,
                "family": t.family,
                "mode": mode,
                "selection_note": (
                    "Rendering base only. Choose by document structure/audience, then design the "
                    "visual system yourself with bookends, figures, tables, diagrams, and captions."
                ),
                "table_variant": t.table.variant,
            })
        return out


class DocTemplateRegistry:
    """Section-template registry. Populated by ``templates/recipes.py``."""

    def __init__(self, templates: dict[str, Any] | None = None) -> None:
        self._templates: dict[str, Any] = dict(templates or {})

    def get(self, template_id: str | None, default_id: str = "report-section") -> Any:
        if template_id and template_id in self._templates:
            return self._templates[template_id]
        return self._templates.get(default_id) or next(iter(self._templates.values()), None)

    def has(self, template_id: str) -> bool:
        return template_id in self._templates

    def register(self, template_id: str, recipe: Any) -> None:
        self._templates[template_id] = recipe

    def list_ids(self) -> list[str]:
        return list(self._templates.keys())

    def summaries(self) -> list[dict[str, Any]]:
        out = []
        for tid, r in self._templates.items():
            out.append({
                "id": tid,
                "name": getattr(r, "name", tid),
                "description": getattr(r, "description", ""),
            })
        return out


_theme_registry: DocThemeRegistry | None = None
_template_registry: DocTemplateRegistry | None = None


def get_theme_registry() -> DocThemeRegistry:
    global _theme_registry
    if _theme_registry is None:
        _theme_registry = DocThemeRegistry()
    return _theme_registry


def get_template_registry() -> DocTemplateRegistry:
    global _template_registry
    if _template_registry is None:
        from .templates.recipes import BUILTIN_TEMPLATES
        _template_registry = DocTemplateRegistry(BUILTIN_TEMPLATES)
    return _template_registry
