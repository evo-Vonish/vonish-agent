"""CanvasPage persistence and targeted patch regression tests."""
from __future__ import annotations

import json

from agent.tool_registry import ToolRegistry, register_default_tools
from docx_engine.engine import generate_document
from docx_engine.patch import apply_document_patch
from docx_engine.review import review_document
from docx_engine.restore import restore_document_version


def _document_spec() -> dict:
    return {
        "title": "CanvasPage 回归测试",
        "theme_id": "academic-report",
        "sections": [
            {
                "template_id": "cover-page",
                "content": {
                    "title": "CanvasPage 回归测试",
                    "subtitle": "可编辑文档视觉页",
                    "canvas": {
                        "template_id": "cover-editorial",
                        "gradient_strength": 0.72,
                        "line_weight_pt": 1.2,
                    },
                },
            },
            {
                "template_id": "report-section",
                "content": {"heading": "正文", "paragraphs": ["这段正文在设计页修改后必须保持不变。"]},
            },
            {
                "template_id": "closing-summary",
                "content": {"heading": "结语", "paragraphs": ["下一步继续推进。"]},
            },
        ],
    }


def test_canvas_spec_persists_and_patch_preserves_body(tmp_path):
    output = tmp_path / "outputs" / "canvas.docx"
    result = generate_document(_document_spec(), output, workspace_root=tmp_path)

    spec_path = output.with_suffix(".docspec.json")
    manifest_path = output.with_suffix(".manifest.json")
    assert spec_path.is_file()
    assert manifest_path.is_file()
    assert result.docx_path == "outputs/canvas.docx"
    assert "available" in result.visual_qa
    assert 1.0 <= result.design_review["score"] <= 5.0
    assert [version["version_id"] for version in result.versions] == ["v000"]

    before = json.loads(spec_path.read_text(encoding="utf-8"))
    body_before = before["sections"][1]["content"]["paragraphs"]
    patched = apply_document_patch(
        tmp_path,
        "outputs/canvas.docx",
        [{
            "op": "set_canvas_style",
            "target": "sec0",
            "changes": {"line_weight_pt": 0.5, "gradient_strength": 0.35},
        }],
    )

    after = json.loads(spec_path.read_text(encoding="utf-8"))
    canvas = after["sections"][0]["content"]["canvas"]
    assert patched.doc_id == result.doc_id
    assert after["sections"][1]["content"]["paragraphs"] == body_before
    assert canvas["line_weight_pt"] == 0.5
    assert canvas["gradient_strength"] == 0.35
    assert [version["version_id"] for version in patched.versions] == ["v000", "v001"]

    restored = restore_document_version(tmp_path, "outputs/canvas.docx", "v000")
    restored_spec = json.loads(spec_path.read_text(encoding="utf-8"))
    restored_canvas = restored_spec["sections"][0]["content"]["canvas"]
    assert restored_canvas["line_weight_pt"] == 1.2
    assert restored_canvas["gradient_strength"] == 0.72
    assert [version["version_id"] for version in restored.versions] == ["v000", "v001", "v002"]


def test_patch_document_is_registered_for_the_agent():
    from agent.mode_registry import MODES
    from agent.tool_executor import ToolExecutor

    register_default_tools()
    assert ToolRegistry().get("patch_document") is not None
    assert ToolRegistry().get("review_document") is not None
    assert ToolRegistry().get("revert_document") is not None
    assert "patch_document" in MODES["doc"].tools
    assert "review_document" in MODES["doc"].tools
    assert "revert_document" in MODES["doc"].tools
    assert ToolExecutor()._get_default_handler("patch_document") is not None
    assert ToolExecutor()._get_default_handler("review_document") is not None
    assert ToolExecutor()._get_default_handler("revert_document") is not None


def test_document_review_reads_sidecars_and_updates_manifest(tmp_path):
    output = tmp_path / "outputs" / "review.docx"
    generate_document(_document_spec(), output, workspace_root=tmp_path)

    review = review_document(tmp_path, "outputs/review.docx")
    manifest = json.loads(output.with_suffix(".manifest.json").read_text(encoding="utf-8"))

    assert 1.0 <= review.score <= 5.0
    assert review.mode == "heuristic"
    assert manifest["design_review"]["score"] == review.score
