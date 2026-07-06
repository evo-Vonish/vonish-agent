"""Shared auto-repair loop control flow.

Extracted from ``ppt_engine/autorepair.py::repair_loop``. The control flow
(validate -> fix only AUTO issues -> re-validate, up to N rounds, stop early
if a round fixes nothing) is format-agnostic; the actual fix actions
(reduce_font_size, clamp_to_canvas, map_to_theme_color, ...) are entirely
format-specific and stay in each engine's own ``autorepair.py``.

Usage from a format module::

    from artifact_engine_shared.autorepair_base import repair_loop

    def apply_auto_fixes(doc_ir, report) -> int:
        fixed = 0
        for issue in report.issues:
            if issue.fix_strategy != FixStrategy.AUTO or not issue.suggested_fix:
                continue
            ... mutate doc_ir according to issue.suggested_fix.action ...
        return fixed

    report, rounds = repair_loop(
        validate=lambda: DocxValidator().validate(doc_ir),
        apply_fixes=lambda report: apply_auto_fixes(doc_ir, report),
    )

Only ``fix_strategy == AUTO`` issues are ever touched by design (this
mirrors ppt_engine exactly) — AGENT/USER issues are reported, never
silently "fixed". If blocking errors survive all rounds the final report
says so (``deliverable = False``); nothing here fakes success.
"""
from __future__ import annotations

from typing import Callable

from .schema_base import FixStrategy, ValidationReport


def repair_loop(
    *,
    validate: Callable[[], ValidationReport],
    apply_fixes: Callable[[ValidationReport], int],
    max_rounds: int = 3,
) -> tuple[ValidationReport, int]:
    """Validate + auto-fix until stable or ``max_rounds``. Mutates whatever
    IR ``validate``/``apply_fixes`` close over (they are caller-supplied
    closures so this function stays IR-type-agnostic).

    ``validate()`` must return a fresh :class:`ValidationReport` each call
    (re-validating current IR state). ``apply_fixes(report)`` mutates the IR
    in place for every issue with ``fix_strategy == FixStrategy.AUTO`` and
    returns the count of fixes actually applied.

    Returns ``(final_report, rounds_run)``. ``final_report.repair_rounds``
    and ``final_report.summary.auto_fixed`` are set to the cumulative
    values across all rounds (matching ppt_engine's behaviour).
    """
    report = validate()
    rounds = 0
    total_applied = 0
    while rounds < max_rounds:
        auto_issues = [i for i in report.issues if i.fix_strategy == FixStrategy.AUTO]
        if not auto_issues:
            break
        applied = apply_fixes(report)
        rounds += 1
        total_applied += applied
        report = validate()
        report.repair_rounds = rounds
        if applied == 0:
            break
    report.repair_rounds = rounds
    report.summary.auto_fixed = total_applied
    return report, rounds


__all__ = ["repair_loop"]
