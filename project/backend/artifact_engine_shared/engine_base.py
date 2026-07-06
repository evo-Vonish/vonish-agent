"""Shared finalize-pipeline template method.

Extracted from the *orchestration skeleton* of
``ppt_engine/engine.py::_finalize_deck``: validate+repair -> render ->
preview -> collect meta -> persist manifest+snapshot, with every stage
appending to a shared ``log: list[str]``. The concrete render/preview/persist
work is entirely format-specific (python-pptx vs python-docx vs openpyxl,
PNG-vs-no-preview, .pptx-vs-.docx-vs-.xlsx sidecars) and is supplied by the
caller as small callables — this module only owns the *order of operations*
and the "never call something deliverable if the repair loop didn't clear
blocking errors" guarantee.

Usage from a format module::

    from artifact_engine_shared.engine_base import FinalizeCallbacks, run_finalize_pipeline

    result = run_finalize_pipeline(
        artifact_id=deck_id,
        log=[],
        callbacks=FinalizeCallbacks(
            repair=lambda log: repair_loop(slides, theme, max_rounds=3),
            render=lambda log: render_docx(doc_ir, out_path),
            preview=lambda log: render_previews(doc_ir, previews_dir),   # may be a no-op
            collect_meta=lambda log: build_pages_meta(doc_ir),
            persist=lambda report, previews, meta, log: write_manifest(...),
        ),
    )

This mirrors ppt_engine's six numbered steps 1:1 (see the inline comments),
so a format module can diff its own ``_finalize_*`` against this skeleton to
confirm it isn't skipping a stage.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Generic, Optional, TypeVar

from .schema_base import ArtifactPreview, ValidationReport

ReportT = TypeVar("ReportT", bound=ValidationReport)
PreviewT = TypeVar("PreviewT", bound=ArtifactPreview)
MetaT = TypeVar("MetaT")
ResultT = TypeVar("ResultT")

# Step 1: validate + auto-repair the IR in place, return (report, rounds).
RepairFn = Callable[[list[str]], tuple[ReportT, int]]
# Step 2: render the artifact file from the (repaired) IR.
RenderFn = Callable[[list[str]], None]
# Step 3: render preview image(s)/summary; return the list of previews
# produced (may be an empty list for formats with no visual preview, e.g.
# a docx engine before LibreOffice integration lands).
PreviewFn = Callable[[list[str]], list[PreviewT]]
# Step 4: build per-page/per-slide/per-sheet metadata for the workbench.
MetaFn = Callable[[list[PreviewT], list[str]], MetaT]
# Step 5: persist spec/IR/manifest sidecars + version snapshot; return the
# final engine-specific result object.
PersistFn = Callable[[ReportT, list[PreviewT], MetaT, list[str]], ResultT]


@dataclass
class FinalizeCallbacks(Generic[ReportT, PreviewT, MetaT, ResultT]):
    """The five format-specific stages ``run_finalize_pipeline`` orchestrates."""
    repair: RepairFn
    render: RenderFn
    preview: PreviewFn
    collect_meta: MetaFn
    persist: PersistFn
    # Optional: called after repair, before render, to veto delivery early
    # (e.g. a format that wants to bail out before spending time rendering
    # a report that's already known-blocked). Return True to continue.
    should_render: Optional[Callable[[ReportT], bool]] = None


def run_finalize_pipeline(
    *,
    log: list[str],
    callbacks: "FinalizeCallbacks[ReportT, PreviewT, MetaT, ResultT]",
) -> ResultT:
    """Run the shared validate+repair -> render -> preview -> meta -> persist
    pipeline. Returns whatever ``callbacks.persist`` returns (the format's own
    result/manifest type).

    Stage order (matches ppt_engine's ``_finalize_deck`` numbered comments):
      1. ``repair``       — validate + auto-repair loop (mutates IR in place)
      2. ``render``       — write the artifact file (.pptx/.docx/.xlsx)
      3. ``preview``      — produce preview image(s) (may be empty)
      4. ``collect_meta`` — per-page/slide/sheet metadata for the workbench
      5. ``persist``      — write manifest + version snapshot, build result

    Each stage receives the shared ``log`` list to append human-readable
    progress notes to (same convention as ppt_engine's ``generation_log``).
    A format module that needs extra stages (e.g. ppt_engine's optional L2
    visual-QA / L3 design-judge steps) should splice them in around calling
    this function rather than trying to shoehorn them into one of the five
    callbacks — those are advisory-only side quests that mutate the report
    the persist stage will see, so run them between ``repair`` and
    ``persist`` in the caller if needed. See ppt_engine/engine.py for a
    worked example of that pattern (steps 4b/5b there).
    """
    report, rounds = callbacks.repair(log)

    if callbacks.should_render is not None and not callbacks.should_render(report):
        previews: list[PreviewT] = []
        meta = callbacks.collect_meta(previews, log)
        return callbacks.persist(report, previews, meta, log)

    callbacks.render(log)
    previews = callbacks.preview(log)
    meta = callbacks.collect_meta(previews, log)
    return callbacks.persist(report, previews, meta, log)


__all__ = ["FinalizeCallbacks", "run_finalize_pipeline"]
