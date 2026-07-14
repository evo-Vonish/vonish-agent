"""Advisory design review for generated DOCX artifacts.

This deliberately reviews persisted DocSpec/DocIR metadata rather than
claiming to visually understand a Word document without an Office renderer.
When LibreOffice previews are available, the review reports that signal too.
It never changes the document or its delivery validation result.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from .schema import DocDesignSpec, DocIR, ElementType


class DocumentReviewFinding(BaseModel):
    severity: Literal["info", "warning", "error"] = "info"
    category: str
    message: str
    suggested_action: str = ""
    patch_hint: dict[str, Any] = Field(default_factory=dict)


class DocumentDesignReview(BaseModel):
    document_path: str
    mode: Literal["heuristic"] = "heuristic"
    score: float
    scores: dict[str, float]
    findings: list[DocumentReviewFinding] = Field(default_factory=list)
    visual_qa_available: bool = False
    visual_qa_reason: str = ""
    generated_page_count: int = 0


_CANVAS_TEMPLATES = {"cover-page", "chapter-opener", "closing-summary"}


def _resolve_document(workspace_root: Path, document_path: str) -> Path:
    candidate = (workspace_root / document_path).resolve()
    try:
        candidate.relative_to(workspace_root)
    except ValueError as exc:
        raise ValueError("document_path must stay inside the current workspace") from exc
    if candidate.suffix.lower() != ".docx" or not candidate.is_file():
        raise FileNotFoundError(f"Document not found: {document_path}")
    return candidate


def _read_json(path: Path, label: str) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"{label} sidecar not found; review only works on generated documents")
    return json.loads(path.read_text(encoding="utf-8"))


def review_document(workspace_dir: str | Path, document_path: str) -> DocumentDesignReview:
    """Assess a generated document's visual design contract without mutation."""
    root = Path(workspace_dir).resolve()
    docx_path = _resolve_document(root, document_path)
    spec = DocDesignSpec.model_validate(_read_json(docx_path.with_suffix(".docspec.json"), "DocSpec"))
    doc_ir = DocIR.model_validate(_read_json(docx_path.with_suffix(".docir.json"), "DocIR"))
    manifest = _read_json(docx_path.with_suffix(".manifest.json"), "Manifest")

    findings: list[DocumentReviewFinding] = []
    templates = [section.template_id for section in spec.sections]
    canvas_sections = [
        (index, section) for index, section in enumerate(spec.sections)
        if section.template_id in _CANVAS_TEMPLATES
    ]
    has_cover = bool(templates and templates[0] == "cover-page")
    has_closing = bool(templates and templates[-1] == "closing-summary")
    bookend_score = 5.0
    if not has_cover:
        bookend_score -= 2.0
        findings.append(DocumentReviewFinding(
            severity="warning", category="bookends",
            message="The first section is not a CanvasPage cover.",
            suggested_action="Regenerate with cover-page as the first section.",
        ))
    if not has_closing:
        bookend_score -= 2.0
        findings.append(DocumentReviewFinding(
            severity="warning", category="bookends",
            message="The final section is not a CanvasPage closing summary.",
            suggested_action="Regenerate with closing-summary as the last section.",
        ))

    canvas_score = 5.0
    for index, section in canvas_sections:
        canvas = section.content.canvas
        if canvas is None:
            canvas_score -= 0.6
            findings.append(DocumentReviewFinding(
                severity="info", category="canvas",
                message=f"sec{index} uses the default CanvasPage treatment.",
                suggested_action="Use patch_document to tune the page's visual tokens if the default does not fit the subject.",
                patch_hint={"op": "set_canvas_style", "target": f"sec{index}",
                            "changes": {"gradient_strength": 0.65, "line_weight_pt": 1.0}},
            ))
        elif not canvas.background_image_path and canvas.template_id == "cover-editorial":
            canvas_score -= 0.3
            findings.append(DocumentReviewFinding(
                severity="info", category="canvas",
                message=f"sec{index} has a designed cover treatment but no image backdrop.",
                suggested_action="Consider a relevant photo or generated illustration when it clarifies the document.",
            ))

    visual_elements = sum(
        1 for section in doc_ir.sections for element in section.elements
        if element.type in (ElementType.IMAGE, ElementType.CHART, ElementType.DIAGRAM, ElementType.TABLE)
    )
    visual_score = 5.0
    non_bookend_sections = [section for section in spec.sections if section.template_id not in _CANVAS_TEMPLATES]
    if len(non_bookend_sections) >= 4 and visual_elements == 0:
        visual_score = 2.0
        findings.append(DocumentReviewFinding(
            severity="warning", category="visual_support",
            message="A multi-section document has no figures, charts, diagrams, or tables.",
            suggested_action="Regenerate selected evidence-heavy sections using figure-with-caption, three-line-table, chart, or diagram content.",
        ))
    elif visual_elements <= 1 and len(non_bookend_sections) >= 6:
        visual_score = 3.5
        findings.append(DocumentReviewFinding(
            severity="info", category="visual_support",
            message="Visual support is sparse for the document length.",
            suggested_action="Add visuals where they improve evidence, comparisons, or process explanation.",
        ))

    visual_qa = manifest.get("visual_qa") or {}
    preview_available = bool(visual_qa.get("available"))
    rendering_score = 5.0 if preview_available else 3.0
    if not preview_available:
        findings.append(DocumentReviewFinding(
            severity="info", category="rendering",
            message="Office-rendered page preview QA was not available for this document.",
            suggested_action="Install LibreOffice on the worker to enable true DOCX-to-PDF page rendering checks.",
        ))
    elif any(page.get("blank") for page in visual_qa.get("pages", [])):
        rendering_score = 1.0
        findings.append(DocumentReviewFinding(
            severity="error", category="rendering",
            message="At least one Office-rendered page is blank.",
            suggested_action="Fix or regenerate the affected document sections before delivery.",
        ))

    scores = {
        "bookends": max(1.0, round(bookend_score, 1)),
        "canvas": max(1.0, round(canvas_score, 1)),
        "visual_support": visual_score,
        "rendering": rendering_score,
    }
    review = DocumentDesignReview(
        document_path=str(document_path).replace("\\", "/"),
        score=round(sum(scores.values()) / len(scores), 1),
        scores=scores,
        findings=findings,
        visual_qa_available=preview_available,
        visual_qa_reason=str(visual_qa.get("reason") or ""),
        generated_page_count=len(visual_qa.get("pages") or []),
    )
    manifest["design_review"] = review.model_dump()
    docx_path.with_suffix(".manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return review
