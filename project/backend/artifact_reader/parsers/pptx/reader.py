"""PPTX 解析入口：open → 装配（page-first）→ 校验 → 输出单 JSON。

权威遍历源是**原始 spTree 的直接子元素（lxml）**（A1 零丢弃）：对每个直接子节点判定
类型，能借 python-pptx shape 对象就借，借不到走兜底（opaque/unknown/smartart/media/ole）。
group 递归遍历，子元素 parent_id 回指、父 children 收集，z_index = 各自层级 spTree 文档序。
"""
from __future__ import annotations

import datetime as _dt
import os
from typing import Dict, List, Optional

from pptx import Presentation

from ...ir import bbox as bbox_mod
from ...ir import issues as I
from ...ir import support as S
from ...ir.builder import IRBuilder, PARSER_VERSION
from ...ir.ids import element_id
from ...ooxml.package import OPCPackage
from ...ooxml.xml_utils import (NS, find, local_name, prefixed_name, to_int)
from ...validators.validate import validate_ir
from . import charts as charts_mod
from . import images as images_mod
from . import notes as notes_mod
from . import opaque as opaque_mod
from . import shapes as shapes_mod
from . import tables as tables_mod
from . import timing as timing_mod


def parse_pptx(path: str, validate: bool = True) -> dict:
    """解析一个 .pptx，返回 ArtifactIR dict（单 JSON）。"""
    package = OPCPackage(path)
    prs = Presentation(path)

    source = {
        "filename": os.path.basename(path),
        "format": "pptx",
        "bytes_sha256": package.bytes_sha256,
        "size_bytes": package.size_bytes,
        "parsed_at": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "parser_version": PARSER_VERSION,
    }
    builder = IRBuilder(source)

    # 全文档收集的 image records（最后统一做 core 选择）
    image_records: List[dict] = []

    slide_w = int(prs.slide_width) if prs.slide_width is not None else None
    slide_h = int(prs.slide_height) if prs.slide_height is not None else None

    for page_index, slide in enumerate(prs.slides):
        slide_no = page_index + 1
        prov_part = "ppt/slides/slide%d.xml" % slide_no

        # layout / master part 路径
        layout_ref = master_ref = None
        try:
            layout_part = slide.slide_layout.part.partname
            layout_ref = str(layout_part).lstrip("/")
            master_part = slide.slide_layout.slide_master.part.partname
            master_ref = str(master_part).lstrip("/")
        except Exception:
            pass

        page_ref = {"part": prov_part, "layout_ref": layout_ref, "master_ref": master_ref}
        size = {"w": slide_w, "h": slide_h, "unit": "EMU"} if slide_w else None

        # 原始 slide XML（用于 transition/timing + xpath 权威遍历）
        slide_root = package.read_xml(prov_part)
        transition = timing_mod.parse_transition(slide_root)
        page_title = _slide_title(slide)
        page_notes = notes_mod.extract_notes(slide)

        page = builder.new_page(page_index, "slide", page_ref, size,
                                transition=transition, title=page_title, notes=page_notes)

        # 建立 lxml-element -> python-pptx shape 的映射（顶层）
        shape_by_el = _map_shapes_by_element(slide.shapes)

        sptree = slide.shapes._spTree
        _walk_sptree(builder, package, page, page_index, prov_part,
                     sptree, shape_by_el, parent_id=None,
                     parent_xpath="/p:sld/p:cSld/p:spTree",
                     image_records=image_records)

        # 动画（来自 timing，不计入 spTree 顶层子节点数）
        timing_mod.parse_animations(slide_root, page_index, builder, page, prov_part)

    # 全文档 core image 选择（≤5）
    chosen = images_mod.select_core_images(image_records)
    if image_records and chosen == 0:
        builder.issues.add(I.NO_CORE_IMAGE, "未选出任何 core image（全部 metadata-only）。",
                           severity=I.SEVERITY_INFO)

    ir = builder.finalize()
    if validate:
        errors = validate_ir(ir)
        if errors:
            raise ValueError("ArtifactIR schema 校验失败: %s" % errors[:3])
    return ir


# ---------------------------------------------------------------------------

def _slide_title(slide) -> Optional[str]:
    # slide.shapes.title 内部会遍历占位符；若 spTree 含 python-pptx 无法识别的节点，
    # 该访问可能抛错（同 _map_shapes_by_element 的迭代器中断问题）。整体 try 兜底。
    try:
        title_shape = slide.shapes.title
        if title_shape is not None and title_shape.has_text_frame:
            t = title_shape.text_frame.text
            return t if t else None
    except Exception:
        pass
    return None


def _map_shapes_by_element(shapes) -> Dict[int, object]:
    """{id(lxml_element): shape} —— 仅当前层（group 内部由递归单独建）。

    不能直接 `for shp in shapes`：当 spTree 含 python-pptx 无法识别的子节点
    （如 mc:AlternateContent / 未知扩展）时，其 shape 工厂会抛 AttributeError，
    且会**中断整个迭代器**导致后续所有 shape 丢失。故逐个 lxml 子元素调用 shape 工厂，
    单个失败只跳过该节点（兜底路径会为其产出 element），不影响其余形状。
    """
    out = {}
    factory = getattr(shapes, "_shape_factory", None)
    sptree = getattr(shapes, "_spTree", None)
    if factory is None or sptree is None:
        # 退化：尽力直接迭代（可能因坏节点中断，但已是最后手段）
        try:
            for shp in shapes:
                out[id(shp._element)] = shp
        except Exception:
            pass
        return out
    for child in sptree:
        ln = local_name(child)
        if ln in ("nvGrpSpPr", "grpSpPr"):
            continue
        try:
            shp = factory(child)
            out[id(child)] = shp
        except Exception:
            # python-pptx 无法构造该节点（mc:AlternateContent/未知）→ 留给兜底路径
            continue
    return out


def _is_title_placeholder(shape) -> bool:
    try:
        if shape.is_placeholder:
            ph_type = str(shape.placeholder_format.type)
            return "TITLE" in ph_type or "CENTER_TITLE" in ph_type
    except Exception:
        pass
    return False


def _walk_sptree(builder, package, page, page_index, prov_part,
                 sptree, shape_by_el, parent_id, parent_xpath, image_records):
    """遍历一层 spTree（或 grpSp）的直接子元素，每个必产恰好一个 element。

    返回本层产出的 element id 列表（供父 group 的 children）。
    """
    child_ids: List[str] = []
    sibling_idx: Dict[str, int] = {}
    z = 0

    for child_el in shapes_mod.iter_sptree_children(sptree):
        name = prefixed_name(child_el)  # 如 p:sp / p:pic / mc:AlternateContent
        sibling_idx[name] = sibling_idx.get(name, 0) + 1
        xp = "%s/%s[%d]" % (parent_xpath, name, sibling_idx[name])
        shape = shape_by_el.get(id(child_el))
        kind = local_name(child_el)

        # 记录本层在处理该 group 前的 page elements 长度，用于事后取 group element id
        before_len = len(page["elements"])
        element, search_text, this_shape_id, sub_records = _build_element_for_child(
            builder, package, page, page_index, prov_part,
            child_el, shape, kind, name, xp, z, parent_id, image_records)

        z += 1
        if element is _ALREADY_ADDED:
            # group 路径：group element 已在内部 add（位于 before_len 处）
            child_ids.append(page["elements"][before_len]["id"])
            continue
        builder.add_element(page, element, search_text=search_text, shape_id=this_shape_id)
        child_ids.append(element["id"])
    return child_ids


def _new_element(eid, etype, native_type, support, xp, prov_part,
                 shape_id=None, bbox=None, z_index=None, parent_id=None,
                 label=None, content=None, summary=None):
    return {
        "id": eid,
        "type": etype,
        "label": label,
        "support_level": support,
        "native_type": native_type,
        "bbox": bbox,
        "z_index": z_index,
        "provenance": {"part": prov_part, "xpath": xp, "shape_id": shape_id},
        "parent_id": parent_id,
        "children": [],
        "content": content if content is not None else {},
        "summary": summary,
        "issue_refs": [],
    }


def _local_id(page_index, kind_abbrev, shape_id, xp_index):
    """确定性 element local 后缀：优先 shape_id，否则用类型缩写+序。"""
    if shape_id is not None:
        return "%s%d" % (kind_abbrev, shape_id)
    return "%s_%d" % (kind_abbrev, xp_index)


def _build_element_for_child(builder, package, page, page_index, prov_part,
                             child_el, shape, kind, native_name, xp, z,
                             parent_id, image_records):
    """为一个 spTree 直接子节点构造 element。返回
    (element, search_text, shape_id, sub_image_records)。

    kind: lxml 本地名（sp/pic/graphicFrame/grpSp/cxnSp/AlternateContent/...）。
    """
    shape_id = None
    if shape is not None:
        try:
            shape_id = int(shape.shape_id)
        except Exception:
            shape_id = None
    # 从 XML cNvPr 兜底取 shape_id
    if shape_id is None:
        cnvpr = find(child_el, ".//*[@id]")
        # 更精确：nvXxPr/cNvPr@id
        cnvpr = (find(child_el, "p:nvSpPr/p:cNvPr") or find(child_el, "p:nvPicPr/p:cNvPr")
                 or find(child_el, "p:nvGraphicFramePr/p:cNvPr")
                 or find(child_el, "p:nvGrpSpPr/p:cNvPr")
                 or find(child_el, "p:nvCxnSpPr/p:cNvPr"))
        if cnvpr is not None:
            shape_id = to_int(cnvpr.get("id"))

    # ---- group：递归 ----
    if kind == "grpSp":
        eid = element_id(page_index, _local_id(page_index, "grp", shape_id, z))
        left, top, width, height = shapes_mod.xfrm_geometry(child_el)
        bbox = bbox_mod.make_bbox(left, top, width, height)
        element = _new_element(eid, "group", native_name, S.FULL, xp, prov_part,
                               shape_id=shape_id, bbox=bbox, z_index=z, parent_id=parent_id,
                               label=None, content={}, summary="group")
        if bbox is None:
            iid = builder.issues.add(I.BBOX_UNAVAILABLE, "group 几何缺失。",
                                     severity=I.SEVERITY_INFO, page_index=page_index,
                                     element_id=eid, provenance=element["provenance"])
            builder.link_issue(page, element, iid)
            element["support_level"] = S.PARTIAL
        # 先把 group element 加入 page（保证顺序在子之前）
        builder.add_element(page, element, shape_id=shape_id)
        # 递归子形状
        child_shape_map = {}
        if shape is not None:
            try:
                child_shape_map = _map_shapes_by_element(shape.shapes)
            except Exception:
                child_shape_map = {}
        child_ids = _walk_sptree(builder, package, page, page_index, prov_part,
                                 child_el, child_shape_map, parent_id=eid,
                                 parent_xpath=xp, image_records=image_records)
        element["children"] = child_ids
        # group 子坐标系（chOff/chExt）未做全局仿射换算 → 标注策略
        iid = builder.issues.add(
            I.GROUP_CHILD_COORD_PARTIAL,
            "group 子形状坐标按原始局部坐标记录，未换算到 slide 全局坐标系（v1 策略）。",
            severity=I.SEVERITY_INFO, page_index=page_index,
            element_id=eid, provenance=element["provenance"])
        builder.link_issue(page, element, iid)
        if element["support_level"] == S.FULL:
            element["support_level"] = S.PARTIAL
        # group element 已 add，返回一个“哨兵”表示已处理（调用方需跳过再次 add）
        return _ALREADY_ADDED, None, None, None

    # ---- mc:AlternateContent ----
    if kind == "AlternateContent":
        return _build_alternate_content(builder, package, page, page_index, prov_part,
                                        child_el, native_name, xp, z, parent_id, shape_id)

    # ---- graphicFrame：table / chart / smartart / ole / media ----
    if kind == "graphicFrame":
        return _build_graphic_frame(builder, package, page, page_index, prov_part,
                                    child_el, shape, native_name, xp, z, parent_id, shape_id)

    # ---- pic：image（或媒体）----
    if kind == "pic":
        return _build_picture(builder, package, page, page_index, prov_part,
                              child_el, shape, native_name, xp, z, parent_id,
                              shape_id, image_records)

    # ---- sp：text / shape ----
    if kind == "sp":
        return _build_sp(builder, page, page_index, prov_part, child_el, shape,
                         native_name, xp, z, parent_id, shape_id)

    # ---- cxnSp：connector ----
    if kind == "cxnSp":
        eid = element_id(page_index, _local_id(page_index, "cxn", shape_id, z))
        left, top, width, height = shapes_mod.xfrm_geometry(child_el)
        bbox = bbox_mod.make_bbox(left, top, width, height)
        element = _new_element(eid, "connector", native_name, S.FULL, xp, prov_part,
                               shape_id=shape_id, bbox=bbox, z_index=z, parent_id=parent_id,
                               label="connector", content={}, summary="connector")
        return element, None, shape_id, None

    # ---- 未知 native_type → unknown_object（兜底，绝不丢弃）----
    eid = element_id(page_index, _local_id(page_index, "unk", shape_id, z))
    left, top, width, height = shapes_mod.xfrm_geometry(child_el)
    bbox = bbox_mod.make_bbox(left, top, width, height)
    element = _new_element(eid, "unknown_object", native_name, S.DETECTED_ONLY, xp, prov_part,
                           shape_id=shape_id, bbox=bbox, z_index=z, parent_id=parent_id,
                           label=None, content={"raw_included": False, "extracted_text": None,
                                                 "metadata": {}},
                           summary=native_name)
    iid = builder.issues.add(I.UNKNOWN_NATIVE_TYPE,
                             "未知 spTree 子节点类型 %s，已封存为 unknown_object。" % native_name,
                             severity=I.SEVERITY_WARNING, page_index=page_index,
                             element_id=eid, provenance=element["provenance"])
    builder.link_issue(page, element, iid)
    return element, None, shape_id, None


# 哨兵：表示 element 已在 _build_element_for_child 内部加入 page（group 路径）
_ALREADY_ADDED = "__ALREADY_ADDED__"


def _build_sp(builder, page, page_index, prov_part, child_el, shape,
              native_name, xp, z, parent_id, shape_id):
    left = top = width = height = None
    if shape is not None:
        left, top, width, height = shapes_mod.emu_geometry(shape)
    if left is None:
        left, top, width, height = shapes_mod.xfrm_geometry(child_el)
    bbox = bbox_mod.make_bbox(left, top, width, height)

    has_text = False
    runs = []
    text = ""
    if shape is not None and getattr(shape, "has_text_frame", False):
        tf = shape.text_frame
        text = shapes_mod.shape_text(tf)
        runs = shapes_mod.extract_runs(tf)
        has_text = bool(text.strip()) or bool(runs)

    if has_text:
        etype = "text"
        label = "title" if _is_title_placeholder(shape) else "text"
        content = {"text": text, "runs": runs}
        summary = text[:80] if text else None
        support = S.FULL
        search_text = text
    else:
        etype = "shape"
        label = "shape"
        content = {}
        summary = (shape.name if shape is not None else None) or "shape"
        support = S.FULL
        search_text = None

    eid = element_id(page_index, _local_id(page_index, "sp", shape_id, z))
    element = _new_element(eid, etype, native_name, support, xp, prov_part,
                           shape_id=shape_id, bbox=bbox, z_index=z, parent_id=parent_id,
                           label=label, content=content, summary=summary)
    if bbox is None:
        iid = builder.issues.add(I.BBOX_UNAVAILABLE, "形状几何缺失。",
                                 severity=I.SEVERITY_INFO, page_index=page_index,
                                 element_id=eid, provenance=element["provenance"])
        builder.link_issue(page, element, iid)
        element["support_level"] = S.PARTIAL
    return element, search_text, shape_id, None


def _build_graphic_frame(builder, package, page, page_index, prov_part,
                         child_el, shape, native_name, xp, z, parent_id, shape_id):
    left = top = width = height = None
    if shape is not None:
        left, top, width, height = shapes_mod.emu_geometry(shape)
    if left is None:
        left, top, width, height = shapes_mod.xfrm_geometry(child_el)
    bbox = bbox_mod.make_bbox(left, top, width, height)

    # ---- table ----
    if opaque_mod.is_table_frame(child_el):
        try:
            content = tables_mod.parse_table(shape)
            eid = element_id(page_index, _local_id(page_index, "tbl", shape_id, z))
            element = _new_element(eid, "table", native_name, S.FULL, xp, prov_part,
                                   shape_id=shape_id, bbox=bbox, z_index=z, parent_id=parent_id,
                                   label="table", content=content,
                                   summary=tables_mod.table_summary(content))
            return element, tables_mod.table_search_text(content), shape_id, None
        except Exception as exc:
            eid = element_id(page_index, _local_id(page_index, "tbl", shape_id, z))
            element = _new_element(eid, "table", native_name, S.FAILED, xp, prov_part,
                                   shape_id=shape_id, bbox=bbox, z_index=z, parent_id=parent_id,
                                   label="table", content={}, summary="table")
            iid = builder.issues.add(I.PART_PARSE_FAILED, "表格解析失败: %s" % exc,
                                     severity=I.SEVERITY_ERROR, page_index=page_index,
                                     element_id=eid, provenance=element["provenance"])
            builder.link_issue(page, element, iid)
            return element, None, shape_id, None

    # ---- chart ----
    if opaque_mod.is_chart_frame(child_el):
        return _build_chart(builder, package, page, page_index, prov_part,
                            child_el, shape, native_name, xp, z, parent_id, shape_id, bbox)

    # ---- smartart (diagram) ----
    if opaque_mod.is_smartart(child_el):
        eid = element_id(page_index, _local_id(page_index, "dgm", shape_id, z))
        nodes, data_part = opaque_mod.extract_smartart_text(package, prov_part, child_el)
        if nodes:
            extracted = "\n".join(n["text"] for n in nodes)
            content = {"extracted_text": extracted,
                       "metadata": {"data_part": data_part, "nodes": nodes}}
            support = S.PARTIAL
            summary = extracted[:80]
            search_text = extracted
        else:
            content = {"extracted_text": None, "metadata": {"data_part": data_part}}
            support = S.DETECTED_ONLY
            summary = "smartart"
            search_text = None
        element = _new_element(eid, "smartart", native_name, support, xp, prov_part,
                               shape_id=shape_id, bbox=bbox, z_index=z, parent_id=parent_id,
                               label=None, content=content, summary=summary)
        iid = builder.issues.add(I.SMARTART_NOT_EXPANDED,
                                 "SmartArt 仅提取文本与层级，未还原图形布局。",
                                 severity=I.SEVERITY_WARNING, page_index=page_index,
                                 element_id=eid, provenance=element["provenance"])
        builder.link_issue(page, element, iid)
        return element, search_text, shape_id, None

    # ---- media (video/audio in graphicFrame) ----
    if opaque_mod.has_media(child_el):
        return _build_media(builder, package, page, page_index, prov_part,
                           child_el, native_name, xp, z, parent_id, shape_id, bbox)

    # ---- OLE ----
    if opaque_mod.is_ole_frame(child_el):
        eid = element_id(page_index, _local_id(page_index, "ole", shape_id, z))
        prog_id = None
        ole_obj = find(child_el, ".//p:oleObj")
        if ole_obj is not None:
            prog_id = ole_obj.get("progId")
        content = {"prog_id": prog_id, "raw_included": False}
        element = _new_element(eid, "ole", native_name, S.DETECTED_ONLY, xp, prov_part,
                               shape_id=shape_id, bbox=bbox, z_index=z, parent_id=parent_id,
                               label=None, content=content, summary="ole:%s" % (prog_id or "?"))
        iid = builder.issues.add(I.EMBEDDED_OBJECT_SKIPPED,
                                 "嵌入 OLE 对象仅记录 prog_id，未解析内容。",
                                 severity=I.SEVERITY_WARNING, page_index=page_index,
                                 element_id=eid, provenance=element["provenance"])
        builder.link_issue(page, element, iid)
        return element, None, shape_id, None

    # ---- 未知 graphicFrame → opaque ----
    eid = element_id(page_index, _local_id(page_index, "gf", shape_id, z))
    uri = opaque_mod.graphic_data_uri(child_el)
    content = {"raw_included": False, "extracted_text": None,
               "metadata": {"graphic_data_uri": uri}}
    element = _new_element(eid, "opaque_object", native_name, S.DETECTED_ONLY, xp, prov_part,
                           shape_id=shape_id, bbox=bbox, z_index=z, parent_id=parent_id,
                           label=None, content=content, summary=uri or native_name)
    iid = builder.issues.add(I.UNKNOWN_NATIVE_TYPE,
                             "未知 graphicFrame（uri=%s），封存为 opaque_object。" % uri,
                             severity=I.SEVERITY_WARNING, page_index=page_index,
                             element_id=eid, provenance=element["provenance"])
    builder.link_issue(page, element, iid)
    return element, None, shape_id, None


def _build_chart(builder, package, page, page_index, prov_part,
                 child_el, shape, native_name, xp, z, parent_id, shape_id, bbox):
    eid = element_id(page_index, _local_id(page_index, "cht", shape_id, z))
    content = None
    issue_code = None
    support = S.FULL

    if shape is not None:
        content = charts_mod.parse_chart_api(shape)
    if content is None:
        # 降级：解 chart part XML cache
        chart_root = _chart_part_root(package, prov_part, child_el)
        content = charts_mod.parse_chart_xml_cache(chart_root)
        if content is not None:
            support = S.PARTIAL
            issue_code = I.CHART_VALUE_FROM_CACHE
    if content is None:
        content = {"chart_type": None, "categories": [], "series": [], "value_source": None}
        support = S.DETECTED_ONLY
        issue_code = I.CHART_DATA_UNRESOLVED

    element = _new_element(eid, "chart", native_name, support, xp, prov_part,
                           shape_id=shape_id, bbox=bbox, z_index=z, parent_id=parent_id,
                           label="chart", content=content,
                           summary=content.get("chart_type") or "chart")
    if issue_code == I.CHART_VALUE_FROM_CACHE:
        iid = builder.issues.add(I.CHART_VALUE_FROM_CACHE,
                                 "图表数值来自 chart XML 缓存（numCache/strCache），非 API。",
                                 severity=I.SEVERITY_WARNING, page_index=page_index,
                                 element_id=eid, provenance=element["provenance"])
        builder.link_issue(page, element, iid)
    elif issue_code == I.CHART_DATA_UNRESOLVED:
        iid = builder.issues.add(I.CHART_DATA_UNRESOLVED,
                                 "图表已检测到但无法解析数值。",
                                 severity=I.SEVERITY_WARNING, page_index=page_index,
                                 element_id=eid, provenance=element["provenance"])
        builder.link_issue(page, element, iid)
    return element, None, shape_id, None


def _chart_part_root(package, slide_part, child_el):
    """通过 graphicFrame 内 c:chart@r:id → slide rels → chartN.xml。"""
    chart_ref = find(child_el, ".//*[@{%s}id]" % NS["r"])
    # 更精确：a:graphicData/c:chart@r:id
    c_chart = find(child_el, ".//{%s}chart" % NS["c"])
    rid = None
    if c_chart is not None:
        rid = c_chart.get("{%s}id" % NS["r"])
    if rid is None:
        return None
    rels = package.rels_for(slide_part)
    if rid not in rels:
        return None
    chart_part = package.resolve_target(slide_part, rels[rid]["target"])
    return package.read_xml(chart_part)


def _build_media(builder, package, page, page_index, prov_part,
                 child_el, native_name, xp, z, parent_id, shape_id, bbox):
    eid = element_id(page_index, _local_id(page_index, "media", shape_id, z))
    media_part = None
    content_type = None
    media = find(child_el, ".//p14:media")
    nv = None
    if media is not None:
        embed = media.get("{%s}embed" % NS["r"]) or media.get("{%s}link" % NS["r"])
        if embed:
            rels = package.rels_for(prov_part)
            if embed in rels:
                media_part = package.resolve_target(prov_part, rels[embed]["target"])
    content = {"raw_included": False, "raw_reason": "media_blob_not_inlined",
               "extracted_text": None,
               "metadata": {"media_part": media_part, "content_type": content_type}}
    native = "p14:media" if media is not None else native_name
    element = _new_element(eid, "opaque_object", native, S.DETECTED_ONLY, xp, prov_part,
                           shape_id=shape_id, bbox=bbox, z_index=z, parent_id=parent_id,
                           label=None, content=content, summary=native)
    iid = builder.issues.add(I.MEDIA_DETECTED, "检测到嵌入媒体，未解析内容。",
                             severity=I.SEVERITY_WARNING, page_index=page_index,
                             element_id=eid, provenance=element["provenance"])
    builder.link_issue(page, element, iid)
    return element, None, shape_id, None


def _build_picture(builder, package, page, page_index, prov_part,
                   child_el, shape, native_name, xp, z, parent_id, shape_id, image_records):
    left = top = width = height = None
    if shape is not None:
        left, top, width, height = shapes_mod.emu_geometry(shape)
    if left is None:
        left, top, width, height = shapes_mod.xfrm_geometry(child_el)
    bbox = bbox_mod.make_bbox(left, top, width, height)

    # 视频/音频常以 pic + p14:media 表达 → 走媒体兜底
    if opaque_mod.has_media(child_el):
        return _build_media(builder, package, page, page_index, prov_part,
                           child_el, native_name, xp, z, parent_id, shape_id, bbox)

    eid = element_id(page_index, _local_id(page_index, "pic", shape_id, z))
    meta = images_mod.image_metadata(shape) if shape is not None else None
    if meta is None:
        # 无法取 blob：仍产 element（失败但不丢弃）
        element = _new_element(eid, "image", native_name, S.FAILED, xp, prov_part,
                               shape_id=shape_id, bbox=bbox, z_index=z, parent_id=parent_id,
                               label="picture", content={"image_meta": {}, "embedded": False,
                                                         "data_url": None,
                                                         "ocr": {"enabled": False, "text": None}},
                               summary="image")
        iid = builder.issues.add(I.PART_PARSE_FAILED, "图片 blob 无法读取。",
                                 severity=I.SEVERITY_ERROR, page_index=page_index,
                                 element_id=eid, provenance=element["provenance"])
        builder.link_issue(page, element, iid)
        return element, None, shape_id, None

    content = images_mod.build_image_content(meta)
    summary = meta.get("filename") or "image"
    element = _new_element(eid, "image", native_name, S.FULL, xp, prov_part,
                           shape_id=shape_id, bbox=bbox, z_index=z, parent_id=parent_id,
                           label="picture", content=content, summary=summary)
    # OCR 默认关闭 → info issue（任务书 Step3：IMAGE_PAYLOAD_SKIPPED severity=info）
    iid = builder.issues.add(I.IMAGE_PAYLOAD_SKIPPED,
                             "图片负载默认仅存 metadata（OCR 关闭）。",
                             severity=I.SEVERITY_INFO, page_index=page_index,
                             element_id=eid, provenance=element["provenance"])
    # 注意：image 默认 full 且 metadata-only 是预期状态，不因此降级；issue 仅作信息记录，
    # 不挂到 element.issue_refs（full 元素无需 issue_refs，A3 不要求）。
    # 但为可追溯仍记入全局 issues 供 inspect 统计。
    image_records.append({"element": element, "meta": meta, "bbox": bbox})
    return element, None, shape_id, None


def _build_alternate_content(builder, package, page, page_index, prov_part,
                             child_el, native_name, xp, z, parent_id, shape_id):
    """mc:AlternateContent：取 Choice/Fallback，发 ALTERNATE_CONTENT_FALLBACK。

    v1：无法可靠把分支内容重建为已知 element（python-pptx 不识别），故落为 opaque_object，
    native_type 记实际标签，content 存所走分支 + 提取到的文本（如有 a:t）。
    """
    branch_el, branch_name = opaque_mod.alternate_content_branch(child_el)
    eid = element_id(page_index, _local_id(page_index, "alt", shape_id, z))
    extracted = None
    bbox = None
    if branch_el is not None:
        # 尝试取几何与文本
        left, top, width, height = shapes_mod.xfrm_geometry(branch_el)
        bbox = bbox_mod.make_bbox(left, top, width, height)
        texts = [t.text for t in branch_el.findall(".//{%s}t" % NS["a"]) if t.text]
        if texts:
            extracted = "".join(texts)
    content = {"raw_included": False, "branch": branch_name,
               "extracted_text": extracted, "metadata": {}}
    summary = "AlternateContent(%s)" % (branch_name or "none")
    element = _new_element(eid, "opaque_object", "mc:AlternateContent", S.DETECTED_ONLY,
                           xp, prov_part, shape_id=shape_id, bbox=bbox, z_index=z,
                           parent_id=parent_id, label=None, content=content, summary=summary)
    iid = builder.issues.add(
        I.ALTERNATE_CONTENT_FALLBACK,
        "mc:AlternateContent 走 %s 分支%s。" % (
            branch_name or "无可用分支",
            "（提取到文本）" if extracted else "（未能解析内容）"),
        severity=I.SEVERITY_WARNING, page_index=page_index,
        element_id=eid, provenance=element["provenance"])
    builder.link_issue(page, element, iid)
    search = extracted if extracted else None
    return element, search, shape_id, None
