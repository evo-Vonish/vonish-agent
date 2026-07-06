"""DOCX 解析入口：open → 按 Word SECTION 切分（page-first）→ 逐 body 子节点装配
→ 校验 → 输出单 JSON。

范式对齐 parsers/pptx/reader.py 与 parsers/xlsx/reader.py（Phase 3 roadmap 要求
"照抄 pptx 遍历范式"）：

- page_type="word_page"，一个 Word SECTION（sectPr 边界）对应一个 page；单 section
  文档即整篇一个 page。docx 无渲染前的固定分页，故 element 的 bbox 为 null，
  z_index = body 文档序（跨 section 全局递增，保证文档顺序可还原）。
- 零丢弃：body 的每个直接子节点（w:p / w:tbl / 其它）都必须产出恰好一个 element；
  段落内的图片/绘图额外拆成独立 element（parent_id 回指其段落）。
- 借不到官方对象就走 opaque 兜底：未知 body 子节点 → unknown_object；单元素解析
  抛错 → 封成 opaque_object 挂 issue，绝不让一个坏节点炸掉整篇。
- 不崩溃：任意单 element 解析异常都被捕获入 issue，其余内容照常产出。

element_id 方案：``p{page}-{kind}{seq}``（doc-order 序号），确定性、同文件重复解析
两次 id 集合一致。
"""
from __future__ import annotations

import datetime as _dt
import os
from typing import List, Optional

from docx import Document

from ...ir import issues as I
from ...ir import support as S
from ...ir.builder import IRBuilder, PARSER_VERSION
from ...ir.ids import element_id
from ...ooxml.package import OPCPackage
from ...ooxml.xml_utils import NS, local_name, prefixed_name
from ...validators.validate import validate_ir
from . import drawings as draw_mod
from . import paragraphs as para_mod
from . import sections as sect_mod
from . import tables as tables_mod

_W = NS["w"]
_DOC_PART = "word/document.xml"


def _wq(tag):
    return "{%s}%s" % (_W, tag)


def parse_docx(path: str, validate: bool = True) -> dict:
    """解析一个 .docx，返回 ArtifactIR dict（单 JSON），shape 与 parse_pptx 一致。"""
    try:
        package = OPCPackage(path)
    except Exception as exc:
        # 连 OPC zip 都打不开（损坏/非 zip）：返回一个诚实的空 IR + issue，绝不抛。
        return _degraded_ir(path, exc)

    source = {
        "filename": os.path.basename(path),
        "format": "docx",
        "bytes_sha256": package.bytes_sha256,
        "size_bytes": package.size_bytes,
        "parsed_at": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "parser_version": PARSER_VERSION,
    }
    builder = IRBuilder(source)

    # 关系表（图片 rId → media part）
    rels = package.rels_for(_DOC_PART)

    def _resolve(target: str) -> str:
        return package.resolve_target(_DOC_PART, target)

    body = _load_body(package, path)
    if body is None:
        # 极端：document.xml 读不到 → 产一个空 page + issue，绝不崩
        page = builder.new_page(0, "word_page",
                                {"part": _DOC_PART, "layout_ref": None, "master_ref": None},
                                None, title=None, notes=None)
        builder.issues.add(I.PART_PARSE_FAILED, "word/document.xml 无法解析。",
                           severity=I.SEVERITY_ERROR, page_index=0, element_id=None,
                           provenance={"part": _DOC_PART, "xpath": "/w:document"})
        ir = builder.finalize()
        package.close()
        return ir

    sections = sect_mod.split_body_into_sections(body)

    z_global = 0  # 跨 section 的全局文档序
    for page_index, sec in enumerate(sections):
        sect_props = sect_mod.parse_sect_pr(sec.get("sect_pr"))
        size = _section_size(sect_props)
        page_ref = {"part": _DOC_PART, "layout_ref": None, "master_ref": None}
        page = builder.new_page(page_index, "word_page", page_ref, size,
                                transition=None, title=None, notes=None)

        z_global = _walk_section(builder, page, page_index, sec["children"],
                                 rels, _resolve, z_global)

        # section 属性作为一个专门 element（type=shape, label=section_props），
        # content 自由 dict 不受 schema additionalProperties 限制。
        _emit_section_element(builder, page, page_index, sect_props, z_global)
        z_global += 1

    # page title：取全文第一个标题段落文本（若有）
    _set_doc_title(builder)

    ir = builder.finalize()
    package.close()

    if validate:
        try:
            errors = validate_ir(ir)
            if errors:
                # 校验非致命：记 issue，不抛（读绝不硬失败）
                builder.issues.add(
                    I.PART_PARSE_FAILED,
                    "ArtifactIR schema 校验未通过（非致命）: %s" % errors[:3],
                    severity=I.SEVERITY_WARNING, page_index=None, element_id=None,
                    provenance=None)
        except Exception:
            pass
    return ir


# ---------------------------------------------------------------------------

def _degraded_ir(path: str, exc: Exception) -> dict:
    """当 OPC 包本身打不开时构造的最小合法 IR（单空 page + 一条 error issue）。

    读绝不硬失败——即使文件损坏也返回可校验的空壳，让上层照常展示 issue。
    """
    import hashlib
    size = 0
    sha = hashlib.sha256(b"").hexdigest()
    try:
        with open(path, "rb") as f:
            data = f.read()
        size = len(data)
        sha = hashlib.sha256(data).hexdigest()
    except Exception:
        pass
    source = {
        "filename": os.path.basename(path),
        "format": "docx",
        "bytes_sha256": sha,
        "size_bytes": size,
        "parsed_at": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "parser_version": PARSER_VERSION,
    }
    builder = IRBuilder(source)
    builder.new_page(0, "word_page",
                     {"part": _DOC_PART, "layout_ref": None, "master_ref": None},
                     None, title=None, notes=None)
    builder.issues.add(
        I.PART_PARSE_FAILED, "无法打开 .docx（OPC 包损坏或非 zip）: %s" % exc,
        severity=I.SEVERITY_ERROR, page_index=0, element_id=None,
        provenance={"part": _DOC_PART, "xpath": "/w:document"})
    return builder.finalize()


def _load_body(package: OPCPackage, path: str):
    """取 word/document.xml 的 w:body。优先走 package 原始 XML；失败回退 python-docx。"""
    root = package.read_xml(_DOC_PART)
    if root is not None:
        body = root.find(_wq("body"))
        if body is not None:
            return body
    # 回退：python-docx（其 document element 也是同一 body）
    try:
        doc = Document(path)
        return doc.element.body
    except Exception:
        return None


def _section_size(sect_props: dict) -> Optional[dict]:
    ps = sect_props.get("page_size")
    if not ps or ps.get("w") is None:
        return None
    # twip → px 近似（page schema 只认 EMU/pt/px）；1 twip = 1/1440 inch, 96px/inch
    def _twip_to_px(v):
        return round(v / 1440.0 * 96.0) if v is not None else None
    return {"w": _twip_to_px(ps.get("w")), "h": _twip_to_px(ps.get("h")), "unit": "px"}


def _walk_section(builder, page, page_index, children, rels, resolve, z) -> int:
    """遍历一个 section 的 body 子节点，doc 序产出 element。返回更新后的 z。"""
    sibling_idx: dict = {}
    for child in children:
        ln = local_name(child)
        name = prefixed_name(child)
        sibling_idx[name] = sibling_idx.get(name, 0) + 1
        xp = "/w:document/w:body/%s[%d]" % (name, sibling_idx[name])

        try:
            if ln == "p":
                z = _build_paragraph(builder, page, page_index, child, xp, z,
                                     rels, resolve)
            elif ln == "tbl":
                z = _build_table(builder, page, page_index, child, xp, z)
            elif ln == "sdt":
                # 结构化文档标签（内容控件）：递归其 sdtContent 的子节点
                z = _build_sdt(builder, page, page_index, child, xp, z, rels, resolve)
            else:
                z = _build_unknown(builder, page, page_index, child, name, xp, z)
        except Exception as exc:
            z = _build_failed_opaque(builder, page, page_index, name, xp, z, exc)
    return z


def _build_paragraph(builder, page, page_index, p_el, xp, z, rels, resolve) -> int:
    """一个 w:p → 一个 paragraph element（type=text），其内的图片/绘图/VML 各自
    额外拆成独立 element（parent_id 回指该段落）。空段落也产出（保真结构）。"""
    props = para_mod.paragraph_properties(p_el)
    runs = para_mod.extract_runs(p_el)
    text = para_mod.paragraph_text(runs)
    page_break = para_mod.has_page_break(p_el)

    if props["is_heading"]:
        label = "heading"
    elif props["numbering"] is not None:
        label = "list_item"
    else:
        label = "paragraph"

    eid = element_id(page_index, "p%d" % z)
    content = {
        "text": text,
        "runs": runs,
        "style": props["style"],
        "align": props["align"],
        "indent": props["indent"],
        "spacing": props["spacing"],
        "numbering": props["numbering"],
        "is_heading": props["is_heading"],
        "heading_level": props["heading_level"],
        "page_break": page_break,
    }
    summary = (text[:80] if text else None) or (
        "heading" if props["is_heading"] else "paragraph")
    element = _new_element(eid, "text", "w:p", S.FULL, xp, z,
                           label=label, content=content, summary=summary)
    builder.add_element(page, element, search_text=text or None)
    z += 1

    if page_break:
        iid = builder.issues.add(
            I.PAGE_BREAK_DETECTED, "段落含显式分页符（w:br type=page）。",
            severity=I.SEVERITY_INFO, page_index=page_index,
            element_id=eid, provenance=element["provenance"])
        builder.link_issue(page, element, iid)

    # 段落内嵌入对象（图片 / DrawingML 形状 / VML）——各产独立 element
    z = _emit_inline_objects(builder, page, page_index, p_el, xp, z, eid, rels, resolve)
    return z


def _emit_inline_objects(builder, page, page_index, p_el, xp, z, parent_id,
                         rels, resolve) -> int:
    """扫描段落内的 w:drawing / w:pict，逐个产出 image / shape element。"""
    sub = 0
    for drawing in p_el.iter(_wq("drawing")):
        sub += 1
        d_xp = "%s/w:r/w:drawing[%d]" % (xp, sub)
        if draw_mod.find_blip_embed(drawing) is not None:
            z = _build_image_element(builder, page, page_index, drawing, d_xp, z,
                                     parent_id, rels, resolve)
        else:
            z = _build_drawing_shape_element(builder, page, page_index, drawing,
                                             d_xp, z, parent_id, framework="drawingml")
    pict_i = 0
    for pict in p_el.iter(_wq("pict")):
        pict_i += 1
        pv_xp = "%s/w:r/w:pict[%d]" % (xp, pict_i)
        z = _build_drawing_shape_element(builder, page, page_index, pict,
                                         pv_xp, z, parent_id, framework="vml")
    return z


def _build_image_element(builder, page, page_index, drawing, xp, z, parent_id,
                         rels, resolve) -> int:
    eid = element_id(page_index, "img%d" % z)
    try:
        content = draw_mod.parse_image_drawing(drawing, rels, resolve)
    except Exception:
        content = None
    if content is None:
        content = {"image_meta": {}, "embedded": False, "data_url": None}
        support = S.FAILED
    else:
        support = S.FULL
    element = _new_element(eid, "image", "w:drawing", support, xp, z,
                           label="picture", content=content, parent_id=parent_id,
                           summary=(content.get("image_meta") or {}).get("media_part") or "image")
    builder.add_element(page, element)
    _link_children(page, parent_id, eid)
    iid = builder.issues.add(
        I.IMAGE_PAYLOAD_SKIPPED, "图片仅记录 metadata + asset 引用（未内联字节）。",
        severity=I.SEVERITY_INFO, page_index=page_index,
        element_id=eid, provenance=element["provenance"])
    return z + 1


def _build_drawing_shape_element(builder, page, page_index, el, xp, z, parent_id,
                                 *, framework) -> int:
    eid = element_id(page_index, "shp%d" % z)
    try:
        if framework == "vml":
            content = draw_mod.parse_vml_pict(el)
        else:
            content = draw_mod.parse_drawingml_shape(el)
    except Exception as exc:
        content = {"kind": "drawing", "framework": framework, "parse_error": str(exc)}
    kind = content.get("kind", "drawing")
    etype = "connector" if kind == "connector" else "shape"
    element = _new_element(eid, etype, "w:pict" if framework == "vml" else "w:drawing",
                           S.FULL, xp, z, label=kind, content=content,
                           parent_id=parent_id, summary="%s(%s)" % (kind, framework))
    search = content.get("text") or None
    builder.add_element(page, element, search_text=search)
    _link_children(page, parent_id, eid)
    iid = builder.issues.add(
        I.DRAWING_PARTIAL,
        "绘图/线条(%s/%s)已提取几何与线条属性，未还原矢量渲染。" % (kind, framework),
        severity=I.SEVERITY_INFO, page_index=page_index,
        element_id=eid, provenance=element["provenance"])
    builder.link_issue(page, element, iid)
    return z + 1


def _build_table(builder, page, page_index, tbl_el, xp, z) -> int:
    eid = element_id(page_index, "tbl%d" % z)
    try:
        content = tables_mod.parse_table(tbl_el)
        element = _new_element(eid, "table", "w:tbl", S.FULL, xp, z,
                               label="table", content=content,
                               summary=tables_mod.table_summary(content))
        builder.add_element(page, element,
                            search_text=tables_mod.table_search_text(content) or None)
        return z + 1
    except Exception as exc:
        element = _new_element(eid, "table", "w:tbl", S.FAILED, xp, z,
                               label="table", content={}, summary="table")
        iid = builder.issues.add(I.PART_PARSE_FAILED, "表格解析失败: %s" % exc,
                                 severity=I.SEVERITY_ERROR, page_index=page_index,
                                 element_id=eid, provenance=element["provenance"])
        builder.link_issue(page, element, iid)
        builder.add_element(page, element)
        return z + 1


def _build_sdt(builder, page, page_index, sdt_el, xp, z, rels, resolve) -> int:
    """内容控件 w:sdt：解析其 sdtContent 内的 w:p / w:tbl（保真其承载的正文）。"""
    content_el = sdt_el.find(_wq("sdtContent"))
    if content_el is None:
        return _build_unknown(builder, page, page_index, sdt_el, "w:sdt", xp, z)
    sub_idx: dict = {}
    for child in content_el:
        ln = local_name(child)
        name = prefixed_name(child)
        sub_idx[name] = sub_idx.get(name, 0) + 1
        c_xp = "%s/w:sdtContent/%s[%d]" % (xp, name, sub_idx[name])
        if ln == "p":
            z = _build_paragraph(builder, page, page_index, child, c_xp, z, rels, resolve)
        elif ln == "tbl":
            z = _build_table(builder, page, page_index, child, c_xp, z)
        else:
            z = _build_unknown(builder, page, page_index, child, name, c_xp, z)
    return z


def _build_unknown(builder, page, page_index, el, name, xp, z) -> int:
    eid = element_id(page_index, "unk%d" % z)
    texts = [t.text for t in el.iter(_wq("t")) if t.text]
    extracted = "".join(texts) if texts else None
    content = {"raw_included": False, "extracted_text": extracted, "metadata": {}}
    element = _new_element(eid, "unknown_object", name, S.DETECTED_ONLY, xp, z,
                           label=None, content=content, summary=name)
    iid = builder.issues.add(
        I.UNKNOWN_NATIVE_TYPE,
        "未知 body 子节点 %s，已封存为 unknown_object。" % name,
        severity=I.SEVERITY_WARNING, page_index=page_index,
        element_id=eid, provenance=element["provenance"])
    builder.link_issue(page, element, iid)
    builder.add_element(page, element, search_text=extracted)
    return z + 1


def _build_failed_opaque(builder, page, page_index, name, xp, z, exc) -> int:
    eid = element_id(page_index, "opq%d" % z)
    content = {"raw_included": False, "extracted_text": None,
               "metadata": {"parse_error": str(exc)}}
    element = _new_element(eid, "opaque_object", name, S.FAILED, xp, z,
                           label=None, content=content, summary=name)
    iid = builder.issues.add(
        I.PART_PARSE_FAILED,
        "body 子节点 %s 解析抛错，封存为 opaque_object: %s" % (name, exc),
        severity=I.SEVERITY_ERROR, page_index=page_index,
        element_id=eid, provenance=element["provenance"])
    builder.link_issue(page, element, iid)
    builder.add_element(page, element)
    return z + 1


def _emit_section_element(builder, page, page_index, sect_props, z) -> None:
    """把 section 属性落成一个 element（sectPr），供 agent 查页面尺寸/边距/页眉页脚。"""
    eid = element_id(page_index, "sect%d" % z)
    has_any = bool(sect_props)
    content = dict(sect_props)
    element = _new_element(eid, "shape", "w:sectPr",
                           S.FULL if has_any else S.DETECTED_ONLY,
                           "/w:document/w:body/w:sectPr", z,
                           label="section_props", content=content,
                           summary="section: %s %s" % (
                               sect_props.get("orientation") or "?",
                               (sect_props.get("page_size") or {}).get("w")))
    iid = builder.issues.add(
        I.SECTION_PROPS,
        "已记录 section 属性（页面尺寸/方向/边距/页眉页脚引用）。",
        severity=I.SEVERITY_INFO, page_index=page_index,
        element_id=eid, provenance=element["provenance"])
    builder.link_issue(page, element, iid)
    builder.add_element(page, element)


def _set_doc_title(builder) -> None:
    """把全文第一个标题段落的文本设为其所在 page 的 title。"""
    for page in builder.pages:
        for el in page["elements"]:
            c = el.get("content") or {}
            if el.get("type") == "text" and c.get("is_heading") and c.get("text"):
                page["title"] = c["text"][:120]
                return


def _link_children(page, parent_id, child_id) -> None:
    """把 child_id 追加到 parent element 的 children 列表。"""
    if parent_id is None:
        return
    for el in page["elements"]:
        if el["id"] == parent_id:
            if child_id not in el["children"]:
                el["children"].append(child_id)
            return


def _new_element(eid, etype, native_type, support, xp, z_index,
                 label=None, content=None, summary=None, parent_id=None):
    return {
        "id": eid,
        "type": etype,
        "label": label,
        "support_level": support,
        "native_type": native_type,
        "bbox": None,   # 流式文档无渲染前的绝对坐标
        "z_index": z_index,
        "provenance": {"part": _DOC_PART, "xpath": xp, "shape_id": None},
        "parent_id": parent_id,
        "children": [],
        "content": content if content is not None else {},
        "summary": summary,
        "issue_refs": [],
    }
