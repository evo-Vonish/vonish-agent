"""VonishAgent XLSX Artifact Engine.

Phase 1 (this package's current scope): WorkbookPlan/SheetLayout IR ->
builder -> openpyxl renderer -> a .xlsx file agent/user can open. See memory
``xlsx-engine-design-spec.md`` and ``docx-xlsx-roadmap.md`` §2 Phase 1 for
the full multi-phase design (validator/autorepair/patch/versions land in
later phases and are not implemented yet).

Public surface for Phase 1:
    from xlsx_engine.schema import WorkbookPlan, SheetPlan, ColumnDef, ...
    from xlsx_engine.builder import build_workbook_plan, build_workbook_layout
    from xlsx_engine.engine import generate_workbook

Shared, format-agnostic types (BBox/PageMeta/ArtifactPreview/ValidatorIssue/
ValidationReport/PatchOperation/ArtifactVersion) come from
``artifact_engine_shared.schema_base`` — xlsx_engine imports them, never
redefines them.
"""
from __future__ import annotations

from .engine import WorkbookGenerationResult, generate_workbook
from .schema import ColumnDef, ColumnType, SheetLayout, SheetPlan, WorkbookLayout, WorkbookPlan

__all__ = [
    "generate_workbook",
    "WorkbookGenerationResult",
    "WorkbookPlan",
    "SheetPlan",
    "ColumnDef",
    "ColumnType",
    "SheetLayout",
    "WorkbookLayout",
]
