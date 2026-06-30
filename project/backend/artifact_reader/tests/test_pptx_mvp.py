"""ArtifactIR PPTX MVP 验收测试：G1-G4 + 适用的 A1-A8（用 python-pptx 可造的
t01/t03/t05/t06/t07）。

测试缺口（如实标注，见模块尾 docstring）：
- t04 动画 / t08 媒体 / t09 SmartArt+公式 / t10 未知对象 需真实 PowerPoint 另存，
  python-pptx 写不出，故这些文件不存在；A2/A5（动画外键）/t08/t09/t10 集成断言无法
  在 CI 跑。**解析路径代码已实现**（timing.py / opaque.py / reader._build_media /
  _build_alternate_content / unknown_object 兜底），但缺真实样本验证。
"""
from __future__ import annotations

import glob
import json
import os

import pytest

from artifact_reader.agent_tools.tools import (inspect, read_object, read_page,
                                               search_text)
from artifact_reader.parsers.pptx.reader import parse_pptx
from artifact_reader.tests.helpers import (FILES_DIR, count_sptree_top_children,
                                           fixture, xpath_resolves)
from artifact_reader.validators.validate import load_schema

from jsonschema import Draft202012Validator

SCHEMA = load_schema()
VALIDATOR = Draft202012Validator(SCHEMA)

ALL_FIXTURES = sorted(glob.glob(os.path.join(FILES_DIR, "*.pptx")))


# ===================== 全局硬门槛 G1-G4 =====================

@pytest.mark.parametrize("path", ALL_FIXTURES)
def test_g1_schema_valid(path):
    """G1：每个文件输出对 schema 0.1.0 用 Draft202012Validator 校验，iter_errors 必空。"""
    ir = parse_pptx(path, validate=False)
    errs = list(VALIDATOR.iter_errors(ir))
    assert not errs, (os.path.basename(path),
                      [(list(e.path), e.message) for e in errs[:5]])


@pytest.mark.parametrize("path", ALL_FIXTURES)
def test_g2_single_json(path):
    """G2：输出是单个 dict，可被 json.dumps 序列化为一个 JSON。"""
    ir = parse_pptx(path, validate=False)
    assert isinstance(ir, dict)
    blob = json.dumps(ir, ensure_ascii=False)
    assert blob.startswith("{") and blob.endswith("}")


@pytest.mark.parametrize("path", ALL_FIXTURES)
def test_g3_page_first_no_content_in_index(path):
    """G3：global_index 序列化后不含任何 element content 字段。"""
    ir = parse_pptx(path, validate=False)
    blob = json.dumps(ir["global_index"], ensure_ascii=False)
    for forbidden in ('"runs"', '"cells"', '"series"', '"data_url"', '"image_meta"'):
        assert forbidden not in blob, (os.path.basename(path), forbidden)


@pytest.mark.parametrize("path", ALL_FIXTURES)
def test_g4_ids_unique_and_stable(path):
    """G4：id 全局唯一；重复解析两次 id 集合完全一致。"""
    ir1 = parse_pptx(path, validate=False)
    ir2 = parse_pptx(path, validate=False)
    ids1 = [e["id"] for pg in ir1["pages"] for e in pg["elements"]]
    ids2 = [e["id"] for pg in ir2["pages"] for e in pg["elements"]]
    assert len(ids1) == len(set(ids1)), "id 非唯一"
    assert set(ids1) == set(ids2), "id 不稳定"


# ===================== 反作弊断言 A1/A3/A4/A7/A8 =====================

@pytest.mark.parametrize("path", ALL_FIXTURES)
def test_a1_no_silent_drop(path):
    """A1：每页 spTree 顶层子节点数 == 该页 type!=animation 且 parent_id 为空的 element 数。

    用 lxml 独立复算源 XML 顶层子节点数当裁判。
    """
    ir = parse_pptx(path, validate=False)
    for page in ir["pages"]:
        slide_no = page["page_index"] + 1
        n_xml = count_sptree_top_children(path, slide_no)
        n_top_el = sum(1 for e in page["elements"]
                       if e["type"] != "animation" and not e.get("parent_id"))
        assert n_top_el == n_xml, (os.path.basename(path), page["page_index"],
                                   n_top_el, n_xml)


@pytest.mark.parametrize("path", ALL_FIXTURES)
def test_a3_incomplete_has_real_issue(path):
    """A3：非 full / opaque / unknown 元素的 issue_refs 非空且引用真实存在（无悬空）。"""
    ir = parse_pptx(path, validate=False)
    issue_ids = {i["id"] for i in ir["issues"]}
    for page in ir["pages"]:
        for e in page["elements"]:
            needs = (e["support_level"] != "full"
                     or e["type"] in ("opaque_object", "unknown_object"))
            if needs:
                assert e["issue_refs"], (os.path.basename(path), e["id"])
                assert all(r in issue_ids for r in e["issue_refs"]), \
                    (os.path.basename(path), e["id"], e["issue_refs"])


@pytest.mark.parametrize("path", ALL_FIXTURES)
def test_a4_provenance_resolves(path):
    """A4：抽样 element 的 provenance.xpath 能在源 part XML 上定位到节点。"""
    ir = parse_pptx(path, validate=False)
    checked = 0
    for page in ir["pages"]:
        for e in page["elements"]:
            if e["type"] == "animation":
                continue  # 动画 xpath 用 getpath；形状是主验证对象
            prov = e["provenance"]
            assert prov["part"].startswith("ppt/slides/slide") and prov["part"].endswith(".xml")
            assert xpath_resolves(path, prov["part"], prov["xpath"]), \
                (os.path.basename(path), e["id"], prov["xpath"])
            checked += 1
    assert checked > 0


def test_a7_image_payload_controlled():
    """A7：所有 image 的 ocr.enabled==False；embedded 数量 ≤5；非 core 无 data_url。

    用可造文件 t01..t07 中含 image 的（本批无内嵌图片 → 至少验证“无泄漏/无超量”不变式）。
    真正多图去重场景需 t02_image_heavy（真实文件），列为缺口。
    """
    embedded_total = 0
    seen_any_image = False
    for path in ALL_FIXTURES:
        ir = parse_pptx(path, validate=False)
        for page in ir["pages"]:
            for e in page["elements"]:
                if e["type"] != "image":
                    continue
                seen_any_image = True
                content = e["content"]
                assert content["ocr"]["enabled"] is False
                if content.get("embedded"):
                    embedded_total += 1
                    assert content.get("data_url")
                else:
                    assert not content.get("data_url")
        # 每文档 ≤5
        doc_embedded = sum(1 for pg in ir["pages"] for e in pg["elements"]
                           if e["type"] == "image" and e["content"].get("embedded"))
        assert doc_embedded <= 5, (os.path.basename(path), doc_embedded)


def test_a8_inspect_no_content_leak():
    """A8：inspect 返回不含 element content；read_object 不存在 id 返回 None；
    search_text 命中项结构正确。"""
    ir = parse_pptx(fixture("t03_chart_table.pptx"), validate=False)
    blob = json.dumps(inspect(ir), ensure_ascii=False)
    for forbidden in ('"runs"', '"cells"', '"series"', '"data_url"', '"image_meta"'):
        assert forbidden not in blob, forbidden

    assert read_object(ir, "does-not-exist") is None

    # search_text 命中结构
    hits = search_text(ir, "季度")
    assert isinstance(hits, list)
    for h in hits:
        assert set(h.keys()) == {"element_id", "page_index", "snippet"}


def test_a8_tools_no_format_hardcode():
    """A8：agent_tools/tools.py 源码无 page_type=='slide' 之类格式硬编码分支。"""
    tools_path = os.path.join(os.path.dirname(os.path.dirname(__file__)),
                              "agent_tools", "tools.py")
    with open(tools_path, "r", encoding="utf-8") as f:
        src = f.read()
    for forbidden in ('== "slide"', "== 'slide'", '== "pptx"', "== 'pptx'",
                      '"word_page"', '"sheet"', '"pdf_page"'):
        assert forbidden not in src, forbidden


# ===================== 分步验收（Step1/2/3/6）=====================

def test_step1_skeleton():
    """Step1：t01 page_count==3；source.format=='pptx'；bytes_sha256 为 64 位 hex。"""
    ir = parse_pptx(fixture("t01_simple_text.pptx"), validate=False)
    assert len(ir["pages"]) == 3
    assert ir["source"]["format"] == "pptx"
    sha = ir["source"]["bytes_sha256"]
    assert len(sha) == 64 and all(c in "0123456789abcdef" for c in sha)


def test_step2_geometry_and_zorder():
    """Step2：bbox 单位 EMU、coord_origin top_left；group 子 parent_id 回指、父 children
    含全部子 id；z_index 随 spTree 顺序单调。"""
    ir = parse_pptx(fixture("t06_group_shapes.pptx"), validate=False)
    page = ir["pages"][0]
    groups = {e["id"]: e for e in page["elements"] if e["type"] == "group"}
    assert groups, "应有 group element"
    for e in page["elements"]:
        if e["bbox"] is not None:
            assert e["bbox"]["unit"] == "EMU"
            assert e["bbox"]["coord_origin"] == "top_left"
        if e["parent_id"]:
            parent = groups.get(e["parent_id"]) or \
                next(g for pg in ir["pages"] for g in pg["elements"] if g["id"] == e["parent_id"])
            assert e["id"] in parent["children"]
    # 顶层 z_index 单调递增
    top = [e for e in page["elements"] if not e.get("parent_id") and e["z_index"] is not None]
    zs = [e["z_index"] for e in top]
    assert zs == sorted(zs)


def test_step3_table_chart_notes():
    """Step3：表格 rows/cols 正确 + 合并单元格 span>1/is_merge_origin；
    图表 categories/series 与源一致 + value_source 诚实；备注文本提取。"""
    ir = parse_pptx(fixture("t03_chart_table.pptx"), validate=False)
    page = ir["pages"][0]
    table = next(e for e in page["elements"] if e["type"] == "table")
    assert table["content"]["rows"] == 3 and table["content"]["cols"] == 2
    origin = table["content"]["cells"][0][0]
    assert origin["col_span"] == 2 and origin["is_merge_origin"] is True

    charts = [e for e in page["elements"] if e["type"] == "chart"]
    assert len(charts) == 2
    bar = next(c for c in charts if c["content"]["chart_type"] == "bar")
    assert bar["content"]["categories"] == ["Q1", "Q2", "Q3", "Q4"]
    assert bar["content"]["series"][0]["values"] == [120.0, 180.0, 240.0, 310.0]
    assert bar["content"]["value_source"] == "python_pptx_api"
    assert bar["support_level"] == "full"

    # 备注（t05）
    ir5 = parse_pptx(fixture("t05_speaker_notes.pptx"), validate=False)
    assert ir5["pages"][0]["notes"] == "第一页备注：开场白。"


def test_step3_a6_chart_source_honest():
    """A6：chart 若有 series 则 value_source 在枚举内且非空；非 api 来源须 partial+
    CHART_VALUE_FROM_CACHE。"""
    ir = parse_pptx(fixture("t03_chart_table.pptx"), validate=False)
    for e in ir["pages"][0]["elements"]:
        if e["type"] != "chart":
            continue
        c = e["content"]
        if c.get("series") and any(s.get("values") for s in c["series"]):
            assert c["value_source"] in ("python_pptx_api", "chart_xml_cache",
                                         "embedded_workbook")
            if c["value_source"] != "python_pptx_api":
                assert e["support_level"] == "partial"
                codes = {i["code"] for i in ir["issues"] if i["id"] in e["issue_refs"]}
                assert "CHART_VALUE_FROM_CACHE" in codes


def test_step6_tools_work():
    """Step6：四个工具均正常返回。"""
    ir = parse_pptx(fixture("t03_chart_table.pptx"), validate=False)
    info = inspect(ir)
    assert info["page_count"] == 1
    assert "counts" in info and "support_distribution" in info
    pg = read_page(ir, 0)
    assert pg is not None and pg["page_index"] == 0
    assert read_page(ir, 99) is None
    some_id = ir["pages"][0]["elements"][0]["id"]
    obj = read_object(ir, some_id)
    assert obj is not None and obj["id"] == some_id


def test_transition_t07():
    """Step5（可造部分）：t07 每页 transition.type 与设置一致。"""
    ir = parse_pptx(fixture("t07_transition.pptx"), validate=False)
    types = [pg["transition"]["type"] for pg in ir["pages"]]
    assert types == ["fade", "push", "wipe"]
