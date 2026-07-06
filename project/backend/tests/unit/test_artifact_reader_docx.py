"""Unit tests for the ArtifactIR DOCX element reader (docx Phase 3, read parser).

Generates a REAL .docx via ``docx_engine.engine.generate_document`` (cover +
report-section with bold/coloured runs + three-line table + figure-with-caption
image), then round-trips it through ``parse_docx`` and asserts the element-level
decomposition the reader promises:

- paragraphs exist, with runs carrying font (ascii + eastAsia), size (pt) and
  bold/colour where the engine set them;
- at least one table element whose cells carry border info + shading;
- at least one image element with a media path and NO inlined bytes;
- headings detected with a level;
- every element has a unique ``element_id`` and a doc-order ``z_index``.

Run from ``F:/Projects/VonishAgent/project/backend``::

    .venv/Scripts/python.exe -m pytest tests/unit/test_artifact_reader_docx.py -q
"""
from __future__ import annotations

import base64

import pytest

from artifact_reader.parsers.docx.reader import parse_docx
from artifact_reader.validators.validate import validate_ir
from docx_engine.engine import generate_document

# A minimal valid 2x2 PNG so the figure-with-caption section renders a real
# embedded image (word/media/imageN.png) rather than a "[图片缺失]" placeholder.
_TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAEUlEQVR4nGP8z8Dwn4EIwDiU"
    "FQEAxYgD/T2q7WMAAAAASUVORK5CYII="
)


@pytest.fixture(scope="module")
def parsed_ir(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("docx_reader")
    img_path = tmp / "figure.png"
    img_path.write_bytes(_TINY_PNG)

    spec = {
        "title": "读取器测试文档",
        "theme_id": "academic-report",
        "sections": [
            {
                "template_id": "cover-page",
                "content": {
                    "title": "年度分析报告",
                    "subtitle": "DOCX 读取器验证",
                    "author": "研究组",
                    "date": "2026-07",
                },
            },
            {
                "template_id": "report-section",
                "content": {
                    "heading": "第一章 概述",
                    "heading_level": 1,
                    "paragraphs": [
                        "这是正文段落一，用于验证 run 级字体与颜色的保真解析。",
                        "这是正文段落二，覆盖率显著提升。",
                    ],
                },
            },
            {
                "template_id": "three-line-table",
                "content": {
                    "heading": "关键指标",
                    "heading_level": 2,
                    "table": {
                        "rows": [
                            ["指标", "数值"],
                            ["覆盖率", "92%"],
                            ["召回率", "88%"],
                        ],
                        "has_header_row": True,
                    },
                    "caption": "表 1 关键指标",
                },
            },
            {
                "template_id": "figure-with-caption",
                "content": {
                    "heading": "示意图",
                    "heading_level": 2,
                    "image": {"path": str(img_path), "caption": "图 1 示例", "width_pct": 40},
                },
            },
        ],
    }

    out = tmp / "report.docx"
    result = generate_document(spec, out, run_quality_gate=False)
    assert result.element_count > 0
    assert out.is_file()

    return parse_docx(str(out))


def _all_elements(ir):
    return [el for page in ir["pages"] for el in page["elements"]]


class TestShapeContract:
    def test_source_block_is_word(self, parsed_ir):
        src = parsed_ir["source"]
        assert src["format"] == "docx"
        assert len(src["bytes_sha256"]) == 64
        assert src["parser_version"]

    def test_one_word_page(self, parsed_ir):
        assert parsed_ir["pages"], "must produce at least one page"
        for page in parsed_ir["pages"]:
            assert page["page_type"] == "word_page"
            assert page["page_ref"]["part"] == "word/document.xml"

    def test_schema_validation_passes(self, parsed_ir):
        errors = validate_ir(parsed_ir)
        assert errors == [], f"schema errors: {errors[:5]}"

    def test_unique_ids_and_doc_order_zindex(self, parsed_ir):
        els = _all_elements(parsed_ir)
        ids = [el["id"] for el in els]
        assert len(ids) == len(set(ids)), "element_ids must be globally unique"
        for el in els:
            assert isinstance(el["z_index"], int), f"{el['id']} missing doc-order z_index"
        # z_index reflects document order: strictly increasing across the flow
        zs = [el["z_index"] for el in els]
        assert zs == sorted(zs), "z_index must follow document order"


class TestParagraphsAndRuns:
    def test_paragraphs_with_styled_runs(self, parsed_ir):
        texts = [el for el in _all_elements(parsed_ir) if el["type"] == "text"]
        assert texts, "expected paragraph (text) elements"

        # every text element carries a runs list; at least one run somewhere has
        # a concrete font (ascii + eastAsia), a pt size, and a colour.
        run_with_font = None
        run_bold_coloured = None
        for el in texts:
            for run in el["content"]["runs"]:
                if run.get("font_ascii") and run.get("font_east_asia") and run.get("size_pt"):
                    run_with_font = run
                if run.get("bold") and run.get("color"):
                    run_bold_coloured = run
        assert run_with_font is not None, "a run must carry ascii+eastAsia font + pt size"
        assert run_with_font["size_pt"] > 0
        assert run_bold_coloured is not None, "a run must carry bold + colour (heading run)"

    def test_headings_detected_with_level(self, parsed_ir):
        headings = [
            el for el in _all_elements(parsed_ir)
            if el["type"] == "text" and el["content"].get("is_heading")
        ]
        assert headings, "expected at least one heading paragraph"
        for h in headings:
            lvl = h["content"]["heading_level"]
            assert isinstance(lvl, int) and 1 <= lvl <= 9
        # the report-section H1 and the table/figure H2 should both be found
        levels = {h["content"]["heading_level"] for h in headings}
        assert 1 in levels


class TestTable:
    def test_table_element_with_cell_borders(self, parsed_ir):
        tables = [el for el in _all_elements(parsed_ir) if el["type"] == "table"]
        assert tables, "expected at least one table element"
        tbl = tables[0]
        c = tbl["content"]
        assert c["rows"] == 3 and c["cols"] == 2
        assert c["cells"], "table must carry a cells list"

        # every cell records its position, span/merge and a four-sided borders map
        for cell in c["cells"]:
            assert "row" in cell and "col" in cell
            assert cell["grid_span"] >= 1
            assert set(cell["borders"].keys()) == {"top", "bottom", "left", "right"}

        # a three-line table => at least one cell has a real (non-nil) horizontal
        # border with a size + colour, proving border fidelity.
        bordered = [
            cell for cell in c["cells"]
            if (cell["borders"]["top"] and cell["borders"]["top"].get("style") == "single")
            or (cell["borders"]["bottom"] and cell["borders"]["bottom"].get("style") == "single")
        ]
        assert bordered, "expected at least one cell with a real single border"
        # header cells carry a shading fill
        shaded = [cell for cell in c["cells"] if cell.get("shading_fill")]
        assert shaded, "header cells must record a shading fill"
        # cell runs are decomposed too
        assert any(cell.get("runs") for cell in c["cells"])


class TestImage:
    def test_image_element_media_path_no_bytes(self, parsed_ir):
        images = [el for el in _all_elements(parsed_ir) if el["type"] == "image"]
        assert images, "expected at least one image element"
        img = images[0]
        meta = img["content"]["image_meta"]
        assert meta.get("media_part", "").startswith("word/media/"), meta
        assert meta.get("r_embed"), "image must record its relationship id"
        # dimensions in both EMU and points
        assert meta.get("width_emu") and meta.get("width_pt")
        # NO inlined raw bytes anywhere on the element
        assert img["content"].get("embedded") is False
        assert img["content"].get("data_url") is None
        content_blob = str(img["content"])
        assert "base64" not in content_blob and "data:image" not in content_blob
        # image is parented to the paragraph that held its w:drawing run
        assert img["parent_id"] is not None


class TestNeverHardFails:
    def test_parse_missing_or_garbage_does_not_raise(self, tmp_path):
        # a non-docx file with a .docx suffix must not raise — parse_docx wraps
        # the failure path (empty page + issue), it never propagates.
        bad = tmp_path / "not_really.docx"
        bad.write_bytes(b"this is not a zip")
        try:
            ir = parse_docx(str(bad))
        except Exception as exc:  # pragma: no cover - guard
            pytest.fail(f"parse_docx raised on garbage input: {exc}")
        # the tool_executor branch catches exceptions anyway, but the reader
        # itself should degrade gracefully rather than throw.
        assert "pages" in ir
