"""VonishAgent Artifact Engine — shared, format-agnostic foundation layer.

Phase 0 of the docx/xlsx unification roadmap (see memory:
docx-xlsx-roadmap.md §1). This package holds everything the design-blueprint
review flagged as "zero-risk to share" across ppt_engine / docx_engine /
xlsx_engine: base schema types, colour math, the version store, and the
validate/repair/patch/reference-analyzer/finalize orchestration
*skeletons* (control flow only — all format-specific rule/render logic stays
in each engine's own package).

Modules:
  * ``schema_base``            — BBox / Severity / IssueTypeBase / FixStrategy /
                                  ValidatorIssue / ValidationSummary /
                                  ValidationReport / PatchOperation /
                                  ElementPatch / ArtifactPreview /
                                  ArtifactVersion / ElementBox / PageMeta
  * ``colors``                 — rgb / relative_luminance / contrast_ratio /
                                  color_distance / nearest_theme_color /
                                  dedupe_palette / luma / is_valid_hex
  * ``versions``                — list_versions / snapshot_version /
                                  load_version_items (index.json compatible
                                  with ppt_engine's existing DeckVersion store)
  * ``validator_base``          — BaseValidator (_report/_grade aggregation)
  * ``autorepair_base``         — repair_loop control flow
  * ``patch_dispatch``          — PatchDispatcher (op-name -> handler table
                                  + apply loop)
  * ``reference_analyzer_base`` — ReferenceArtifactAnalyzer interface
  * ``engine_base``             — FinalizeCallbacks + run_finalize_pipeline
                                  template method

IMPORTANT — this package does not change ppt_engine's behaviour. ppt_engine
keeps its own schema.py/validator.py/autorepair.py/versions.py/patch.py/
engine.py/reference_analyzer.py implementations; see each module's docstring
here for the specific relationship (some are drop-in-compatible copies with
generalised names, others are pure control-flow skeletons ppt_engine does not
yet use). docx_engine and xlsx_engine (Phase 1+) should import directly from
here rather than duplicating any of the above.
"""
