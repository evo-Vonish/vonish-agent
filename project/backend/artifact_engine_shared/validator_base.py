"""Shared validator report/grade skeleton.

Extracted from ``ppt_engine/validator.py::PptValidator._report``. This is the
*aggregation* logic only — counting issues by severity/fix-strategy, deciding
``deliverable``/``delivery_grade``, and collecting ``blocking_issue_types``.
The actual per-element rule checks (overflow, contrast, overlap, ...) are
format-specific and stay in each engine's own ``validator.py``; only the
"turn a flat issue list into a ValidationReport" step is shared.

Usage from a format module::

    from artifact_engine_shared.validator_base import BaseValidator

    class DocxValidator(BaseValidator):
        blocking_issue_types = {"HEADING_SKIP", "TABLE_ROW_MISMATCH", ...}

        def validate(self, doc_ir) -> ValidationReport:
            issues = []
            for page in doc_ir.pages:
                issues.extend(self._validate_page(page))
            return self._report(doc_ir_id=doc_ir.doc_id, issues=issues)

The grade thresholds (perfect/good/acceptable/blocked) are the same
tiering ppt_engine uses; format modules that need different thresholds can
override ``_grade`` or pass their own via the constructor.
"""
from __future__ import annotations

from typing import Iterable, Optional

from .schema_base import (
    FixStrategy,
    Severity,
    ValidationReport,
    ValidationSummary,
    ValidatorIssue,
)

# Default blocking set is intentionally empty — each format module MUST
# declare which issue types are delivery-blocking for it (ppt_engine blocks
# on TEXT_OVERFLOW/ELEMENT_OVERLAP/OUT_OF_BOUNDS/EMPTY_SLIDE; docx/xlsx will
# have their own set). Leaving this empty by default avoids silently
# treating an unrelated format's issue types as blocking.
DEFAULT_BLOCKING_ISSUE_TYPES: set[str] = set()


class BaseValidator:
    """Shared aggregation/grading logic. Subclass and add rule methods.

    Attributes a subclass should set (as class attrs or in ``__init__``):
      * ``blocking_issue_types``: set[str] of issue-type values that make a
        report non-deliverable when they appear as an unresolved ERROR.
      * ``warning_grade_threshold``: max warning_count still graded "good"
        (default 3, matches ppt_engine).
    """

    blocking_issue_types: set[str] = DEFAULT_BLOCKING_ISSUE_TYPES
    warning_grade_threshold: int = 3

    def __init__(self) -> None:
        self._counter = 0

    def _issue(self, **kw) -> ValidatorIssue:
        """Convenience constructor that auto-assigns a stable issue id."""
        self._counter += 1
        kw.setdefault("id", f"iss-{self._counter:03d}")
        return ValidatorIssue(**kw)

    def _grade(self, summary: ValidationSummary, unresolved_blocking: list[ValidatorIssue]) -> str:
        """Delivery grade tiering — identical thresholds to ppt_engine."""
        if summary.error_count == 0 and summary.warning_count == 0:
            return "perfect"
        if summary.error_count == 0 and summary.warning_count <= self.warning_grade_threshold:
            return "good"
        if not unresolved_blocking:
            return "acceptable"
        return "blocked"

    def _report(
        self,
        issues: list[ValidatorIssue],
        *,
        artifact_id: str = "",
        extra_blocking_types: Optional[Iterable[str]] = None,
    ) -> ValidationReport:
        """Aggregate a flat issue list into a :class:`ValidationReport`.

        ``artifact_id`` is written into ``ValidationReport.deck_id`` — the
        field name is kept for on-disk/manifest compatibility with
        ppt_engine's existing reports; format modules may treat it as a
        generic "artifact id" slot.
        """
        s = ValidationSummary(total_issues=len(issues))
        for i in issues:
            if i.severity == Severity.ERROR:
                s.error_count += 1
            elif i.severity == Severity.WARNING:
                s.warning_count += 1
            else:
                s.info_count += 1
            if i.auto_fixed:
                s.auto_fixed += 1
            if i.fixable and i.fix_strategy == FixStrategy.AUTO:
                s.fixable_auto += 1
            elif i.fix_strategy == FixStrategy.AGENT:
                s.fixable_agent += 1
            elif i.fix_strategy == FixStrategy.USER:
                s.requires_user += 1

        blocking_types = set(self.blocking_issue_types)
        if extra_blocking_types:
            blocking_types |= set(extra_blocking_types)

        unresolved_blocking = [
            i for i in issues
            if i.type in blocking_types and i.severity == Severity.ERROR
        ]
        deliverable = len(unresolved_blocking) == 0
        grade = self._grade(s, unresolved_blocking)

        return ValidationReport(
            deck_id=artifact_id,
            summary=s,
            issues=issues,
            deliverable=deliverable,
            delivery_grade=grade,
            blocking_issue_types=sorted({i.type for i in unresolved_blocking}),
        )


__all__ = ["BaseValidator", "DEFAULT_BLOCKING_ISSUE_TYPES"]
