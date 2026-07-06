"""VonishAgent Artifact Engine — shared, format-agnostic data contract.

Extracted from ``ppt_engine/schema.py`` (Phase 0 of the docx/xlsx unification
roadmap). Everything here is deliberately format-agnostic: no pptx/docx/xlsx
vocabulary, no pixel-vs-EMU assumptions baked in beyond "BBox is a rectangle
in *some* 2D unit the caller defines".

Contract for downstream engines (docx_engine / xlsx_engine):
  * Import these types instead of redefining them.
  * Subclass / extend where a format needs extra fields — e.g. docx will want
    a ``DocIssueType`` enum with its own members. Use :class:`IssueTypeBase`
    as a *reference member set* (the checks ppt_engine already proved useful)
    and either reuse it directly (if it fits) or define a format-specific
    ``str, Enum`` that borrows the same member names for the checks that
    genuinely transfer (bounds/contrast/overlap-style checks) and adds its
    own (e.g. ``FORMULA_HARDCODED`` for xlsx, ``HEADING_SKIP`` for docx).
  * ``ValidatorIssue`` / ``ValidationReport`` / ``PatchOperation`` /
    ``ElementPatch`` / ``ArtifactPreview`` / ``ArtifactVersion`` are used
    as-is; do not re-declare per format.

This module does NOT change ppt_engine's own ``schema.py`` in any way —
ppt_engine keeps its own copies of the equivalent types (see the design note
in ppt_engine/schema.py) until a later, explicitly-approved hardening pass
migrates it to import from here.
"""
from __future__ import annotations

from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

SCHEMA_VERSION = "1.0"


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------
class Severity(str, Enum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class FixStrategy(str, Enum):
    AUTO = "auto"
    AGENT = "agent"
    USER = "user"
    NONE = "none"


class IssueTypeBase(str, Enum):
    """Reference member set for validator issue types.

    This is the subset of ``ppt_engine.schema.IssueType`` that is genuinely
    format-agnostic in *meaning* (even though the concrete geometry/rule that
    produces it differs per renderer). A format module may:

      1. Use this enum directly when its checks map 1:1, or
      2. Define its own ``class DocxIssueType(str, Enum)`` / ``XlsxIssueType``
         with the SAME string values for the members it reuses (so
         ``ValidatorIssue.type`` stays a simple string-backed enum, and
         ``blocking_issue_types`` comparisons keep working across formats)
         plus additional members for format-specific checks.

    Do not delete or rename members here without checking ppt_engine's own
    ``IssueType`` — the two are intentionally kept value-compatible.
    """
    # geometry / layout
    OUT_OF_BOUNDS = "OUT_OF_BOUNDS"
    UNSAFE_MARGIN = "UNSAFE_MARGIN"
    ELEMENT_OVERLAP = "ELEMENT_OVERLAP"
    TEXT_OVERFLOW = "TEXT_OVERFLOW"
    OVERCROWDED_SLIDE = "OVERCROWDED_SLIDE"
    EMPTY_SLIDE = "EMPTY_SLIDE"
    # typography / color
    FONT_TOO_SMALL = "FONT_TOO_SMALL"
    FONT_CHAOS = "FONT_CHAOS"
    COLOR_OUT_OF_THEME = "COLOR_OUT_OF_THEME"
    LOW_CONTRAST = "LOW_CONTRAST"
    TITLE_TOO_LONG = "TITLE_TOO_LONG"
    # content / assets
    IMAGE_MISSING = "IMAGE_MISSING"
    MISSING_PREVIEW = "MISSING_PREVIEW"
    INCONSISTENT_STYLE = "INCONSISTENT_STYLE"


# ---------------------------------------------------------------------------
# Geometry (format-agnostic: unit is whatever the caller's canvas uses)
# ---------------------------------------------------------------------------
class BBox(BaseModel):
    """Bounding box in canvas units (px for ppt, may be null-semantics for docx)."""
    x: float
    y: float
    width: float
    height: float

    @property
    def x2(self) -> float:
        return self.x + self.width

    @property
    def y2(self) -> float:
        return self.y + self.height

    @property
    def area(self) -> float:
        return max(0.0, self.width) * max(0.0, self.height)

    def intersection_area(self, other: "BBox") -> float:
        ix = max(0.0, min(self.x2, other.x2) - max(self.x, other.x))
        iy = max(0.0, min(self.y2, other.y2) - max(self.y, other.y))
        return ix * iy

    def as_list(self) -> list[float]:
        return [round(self.x, 2), round(self.y, 2), round(self.width, 2), round(self.height, 2)]


class ElementBox(BaseModel):
    """Lightweight element metadata for a workbench overlay."""
    element_id: str
    role: str
    type: str
    bbox: list[float] = Field(default_factory=list)
    text: str = ""


class PageMeta(BaseModel):
    """Generic per-page/per-sheet/per-slide metadata for the workbench.

    ``page_index`` and ``page_id`` are the format-agnostic names for what
    ppt_engine calls slide_index/slide_id; docx will map this to
    section/page, xlsx to sheet.
    """
    page_id: str
    page_index: int
    layout_id: str = ""
    title: str = ""
    preview: str = ""
    elements: list[ElementBox] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Validator
# ---------------------------------------------------------------------------
class SuggestedFix(BaseModel):
    action: str
    parameters: dict[str, Any] = Field(default_factory=dict)


class ValidatorIssue(BaseModel):
    id: str = ""
    type: str
    severity: Severity = Severity.WARNING
    # generic page/slide/sheet addressing — engines populate whichever fields
    # make sense for their format and may ignore the rest.
    slide_id: str = ""
    slide_index: int = 0
    element_id: str = ""
    element_ids: list[str] = Field(default_factory=list)
    element_role: str = ""
    message: str = ""
    current_value: dict[str, Any] = Field(default_factory=dict)
    fixable: bool = False
    fix_strategy: FixStrategy = FixStrategy.NONE
    suggested_fix: Optional[SuggestedFix] = None
    auto_fixed: bool = False


class ValidationSummary(BaseModel):
    total_issues: int = 0
    error_count: int = 0
    warning_count: int = 0
    info_count: int = 0
    fixable_auto: int = 0
    fixable_agent: int = 0
    requires_user: int = 0
    auto_fixed: int = 0


class ValidationReport(BaseModel):
    validation_id: str = ""
    deck_id: str = ""
    timestamp: str = ""
    repair_rounds: int = 0
    delivery_grade: Literal[
        "perfect", "good", "acceptable", "degraded", "blocked"
    ] = "good"
    deliverable: bool = True
    summary: ValidationSummary = Field(default_factory=ValidationSummary)
    issues: list[ValidatorIssue] = Field(default_factory=list)
    blocking_issue_types: list[str] = Field(default_factory=list)

    def errors(self) -> list[ValidatorIssue]:
        return [i for i in self.issues if i.severity == Severity.ERROR]


# ---------------------------------------------------------------------------
# Element Patch protocol
# ---------------------------------------------------------------------------
class PatchOperation(BaseModel):
    """One patch op. ``op`` is intentionally a plain ``str`` (not a Literal)
    here so format modules can register their own op vocabularies (docx needs
    ``insert_paragraph_after`` / ``insert_paragraph_before``; xlsx needs
    ``set_cell`` / ``insert_row`` etc.) without editing this shared file.
    Validate the op name against a per-format allowed set in the dispatch
    layer (see ``patch_dispatch.py``).
    """
    op: str
    target: str
    value: Optional[str] = None
    changes: dict[str, Any] = Field(default_factory=dict)
    decoration: dict[str, Any] = Field(default_factory=dict)


class ElementPatch(BaseModel):
    protocol_version: str = SCHEMA_VERSION
    patch_id: str = ""
    deck_id: str = ""
    slide_id: str = ""
    slide_index: int = 0
    operations: list[PatchOperation] = Field(default_factory=list)
    patch_scope: Literal["element_only", "slide"] = "element_only"
    reasoning: str = ""


# ---------------------------------------------------------------------------
# Artifact output
# ---------------------------------------------------------------------------
class ArtifactPreview(BaseModel):
    slide_id: str = ""
    slide_index: int = 0
    path: str = ""               # workspace-relative image path
    width: int = 0
    height: int = 0
    title: str = ""


class ArtifactVersion(BaseModel):
    """One saved snapshot of an artifact's IR, for version history / rollback.

    Field names/semantics are intentionally identical to ppt_engine's
    ``DeckVersion`` so the on-disk ``index.json`` format stays compatible
    (see versions.py docstring for the compatibility contract).
    """
    version_id: str = ""
    index: int = 0
    label: str = ""
    kind: Literal["generate", "patch", "restore"] = "generate"
    created_at: str = ""
    slide_count: int = 0
    grade: str = ""
    slideir_path: str = ""        # workspace-relative snapshot path


__all__ = [
    "SCHEMA_VERSION",
    "Severity",
    "FixStrategy",
    "IssueTypeBase",
    "BBox",
    "ElementBox",
    "PageMeta",
    "SuggestedFix",
    "ValidatorIssue",
    "ValidationSummary",
    "ValidationReport",
    "PatchOperation",
    "ElementPatch",
    "ArtifactPreview",
    "ArtifactVersion",
]
