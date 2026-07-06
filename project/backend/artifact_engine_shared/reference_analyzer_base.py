"""Shared reference-artifact analyzer interface.

Extracted from the *interface shape* of ``ppt_engine/reference_analyzer.py``
(``RuleReferenceDeckAnalyzer``) and ``ppt_engine/interfaces.py``
(``ReferenceDeckAnalyzer`` ABC). Given a user-supplied reference file
(.pptx / .docx / .xlsx), a concrete analyzer extracts a deterministic style
profile (palette, fonts, layout hints, ...) and uses it to suggest / clone a
built-in theme — all rule-based, no LLM/OCR/network, and fully defensive
(never raises out to the caller).

This module only declares the interface shape; the profile *data model*
(``ReferenceDeckProfile`` for ppt) and all extraction logic are
format-specific (different container formats, different "what is a palette
colour" semantics) and stay in each engine's own
``reference_analyzer.py``. docx_engine / xlsx_engine should subclass
:class:`ReferenceArtifactAnalyzer` for their own reference-file analyzer
rather than re-declaring the method shapes.
"""
from __future__ import annotations

import abc
from typing import Any, Generic, TypeVar

ProfileT = TypeVar("ProfileT")
ThemeT = TypeVar("ThemeT")


class ReferenceArtifactAnalyzer(abc.ABC, Generic[ProfileT, ThemeT]):
    """Format-agnostic reference-file analyzer contract.

    ``ProfileT`` is the format's own style-profile pydantic model (e.g.
    ``ReferenceDeckProfile`` for ppt, a future ``ReferenceDocProfile`` for
    docx, ``ReferenceWorkbookProfile`` for xlsx). ``ThemeT`` is the format's
    own ``Theme`` model.

    All four methods must be defensive: a malformed/missing input file
    should produce a minimal profile (with ``notes`` explaining what failed)
    rather than raising.
    """

    @abc.abstractmethod
    def analyze(self, source_path: str) -> dict[str, Any]:
        """Return the extracted profile as a plain dict. Never raises."""
        raise NotImplementedError

    @abc.abstractmethod
    def build_profile(self, source_path: str) -> ProfileT:
        """Open ``source_path`` and extract a format-specific profile model."""
        raise NotImplementedError

    @abc.abstractmethod
    def suggest_theme(self, profile: ProfileT) -> str:
        """Nearest built-in theme id for the extracted profile."""
        raise NotImplementedError

    @abc.abstractmethod
    def profile_to_theme(self, profile: ProfileT, base_theme_id: str = "") -> ThemeT:
        """Clone a built-in theme and overlay the extracted style, returning a
        new theme instance the engine's ``generate_*`` can render with."""
        raise NotImplementedError


__all__ = ["ReferenceArtifactAnalyzer"]
