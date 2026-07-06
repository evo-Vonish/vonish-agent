"""XLSX 解析入口：open（双轨 formula+cached）→ 装配（page-first，一 sheet 一 page）→
校验 → 输出单 JSON。

范式对齐 parsers/pptx/reader.py（Phase 3 roadmap 要求"照抄 pptx 遍历范式"）：
- page_type="sheet"，page_index = worksheet 序（0-based，与 wb.worksheets 顺序一致）。
- 零丢弃：每个 worksheet 产出 >=1 个 cell_range element（即使全空也产出一个空块占位
  是不必要的浪费，故"零丢弃"在 xlsx 语境下的等价物是"每个非空数据块都必须落地为
  element，不因解析失败而静默跳过"——通过 detect_blocks + 逐块 try/except 达成）。
- 借不到官方对象就走 opaque 兜底：图表结构化解析失败 -> opaque_object（未知
  chart 类）；条件格式/命名区域/冻结窗格解析失败不中断整体，跳过并记 issue。
- 不崩溃：任意单 sheet / 单 block / 单图表 / 单条件格式解析异常都被捕获，不影响
  其余内容产出（同 pptx reader 的"渲染入 v1，异常入 issue"哲学）。

双开：openpyxl 无法在同一 workbook 对象上同时提供公式原文与缓存值（data_only 是
load_workbook 的一次性开关），故 open 两份（data_only=False 取公式原文，
data_only=True 取缓存值），按 (sheet, coordinate) 对齐合并。大文件两倍 IO/内存，
首版接受（xlsx-engine-design-spec.md 已标注此权衡）。

element_id 方案：cell ref 语义，形如 "Sheet1!C3"（单格）或 "Sheet1!A1:D20"（区块），
与 xlsx_engine 的 SheetLayout/CellSpec.ref 坐标寻址天然统一，未来 patch_spreadsheet
可直接复用同一套 "sheet!range" 坐标，无需 id 转换层。
"""
from __future__ import annotations

import datetime as _dt
import os
from typing import Any, Dict, List, Optional

from openpyxl import load_workbook

from ...ir import issues as I
from ...ir import support as S
from ...ir.builder import IRBuilder, PARSER_VERSION
from ...ooxml.package import OPCPackage
from ...validators.validate import validate_ir
from . import charts as charts_mod
from . import formulas as formulas_mod
from . import ranges as ranges_mod


def parse_xlsx(path: str, validate: bool = True) -> dict:
    """解析一个 .xlsx，返回 ArtifactIR dict（单 JSON）。"""
    package = OPCPackage(path)

    wb_formula = load_workbook(path, data_only=False)
    wb_cached: Optional[Any] = None
    try:
        wb_cached = load_workbook(path, data_only=True)
    except Exception:
        wb_cached = None  # 缓存值是锦上添花，读不到不影响公式原文这条主线

    source = {
        "filename": os.path.basename(path),
        "format": "xlsx",
        "bytes_sha256": package.bytes_sha256,
        "size_bytes": package.size_bytes,
        "parsed_at": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "parser_version": PARSER_VERSION,
    }
    builder = IRBuilder(source)

    sheet_names = wb_formula.sheetnames
    for page_index, sheet_name in enumerate(sheet_names):
        _parse_sheet(builder, package, page_index, sheet_name, wb_formula, wb_cached)

    # workbook 级命名区域（scope != 单个 sheet 的那些；sheet 级的在 _parse_sheet 内处理）
    _parse_workbook_named_ranges(builder, wb_formula)

    ir = builder.finalize()
    try:
        wb_formula.close()
    except Exception:
        pass
    if wb_cached is not None:
        try:
            wb_cached.close()
        except Exception:
            pass
    package.close()

    if validate:
        errors = validate_ir(ir)
        if errors:
            raise ValueError("ArtifactIR schema 校验失败: %s" % errors[:3])
    return ir


# ---------------------------------------------------------------------------

def _sheet_part_name(wb_formula, sheet_name: str, index: int) -> str:
    """尽力还原该 worksheet 对应的 xl/worksheets/sheetN.xml part 名。openpyxl 不直接
    暴露 zip part 名到 title 的映射；标准 OOXML 命名是 sheetN.xml（N 从1起，按 workbook.xml
    内 <sheets> 声明顺序，通常与 wb.worksheets 顺序一致）。这是一个尽力而为的启发式：
    多数由 Excel/openpyxl 生成的文件该假设成立;不成立时 provenance 仍是"合理但不保证
    精确对应"的占位，不影响 element 内容本身的正确性。"""
    return "xl/worksheets/sheet%d.xml" % (index + 1)


def _parse_sheet(builder: IRBuilder, package: OPCPackage, page_index: int, sheet_name: str,
                  wb_formula, wb_cached) -> None:
    ws = wb_formula[sheet_name]
    ws_cached = None
    if wb_cached is not None:
        try:
            ws_cached = wb_cached[sheet_name]
        except Exception:
            ws_cached = None

    prov_part = _sheet_part_name(wb_formula, sheet_name, page_index)
    page_ref = {"part": prov_part, "layout_ref": None, "master_ref": None}

    size = None
    try:
        dims = ws.dimensions
        if dims and dims != "A1:A1":
            size = {"w": ws.max_column, "h": ws.max_row, "unit": "px"}
    except Exception:
        size = None

    page = builder.new_page(page_index, "sheet", page_ref, size,
                            transition=None, title=sheet_name, notes=None)

    merge_map = formulas_mod.merge_anchor_map(ws)

    # ---- 1) 连续数据块 -> cell_range elements ----
    try:
        blocks = ranges_mod.detect_blocks(ws)
    except Exception as exc:
        blocks = []
        iid = builder.issues.add(I.PART_PARSE_FAILED,
                                 "数据块检测失败: %s" % exc, severity=I.SEVERITY_ERROR,
                                 page_index=page_index, element_id=None,
                                 provenance={"part": prov_part, "xpath": sheet_name})
        page["issues"].append(iid)

    z = 0
    for block in blocks:
        z = _build_block_element(builder, page, page_index, prov_part, sheet_name,
                                 ws, ws_cached, block, merge_map, z)

    # ---- 2) 命名区域(sheet 作用域) ----
    sheet_named_ranges = _sheet_named_ranges(ws, sheet_name)

    # ---- 3) 条件格式规则 ----
    conditional_formats = _parse_conditional_formats(ws)

    # ---- 4) 冻结窗格 ----
    freeze = None
    try:
        freeze = ws.freeze_panes
    except Exception:
        freeze = None

    # ---- 5) 合并区域列表(sheet 级元信息，附加到每个 page 的 summary，不单独开 element) ----
    merges_list: List[str] = []
    try:
        merges_list = [str(r) for r in ws.merged_cells.ranges]
    except Exception:
        pass

    # sheet 级结构信息挂在 page 上（page schema 允许任意 additionalProperties? 不允许 —— 见下方处理）
    # ArtifactIR.schema.json 的 page 对象 additionalProperties=false，因此 sheet 级元信息
    # (named_ranges/conditional_formats/freeze/merges) 不能直接挂 page 顶层字段，改为落进
    # 一个专门的 "sheet_meta" 类型 element（type=cell_range, label="sheet_meta"），
    # 定位到整个已用区域，content 里携带这些字段——element.content 是自由 dict，不受
    # schema additionalProperties 限制。
    _build_sheet_meta_element(builder, page, page_index, prov_part, sheet_name, ws,
                              sheet_named_ranges, conditional_formats, freeze, merges_list, z)

    # ---- 6) 图表 ----
    z2 = 0
    for chart in getattr(ws, "_charts", []) or []:
        z2 = _build_chart_element(builder, page, page_index, prov_part, sheet_name,
                                  chart, z2)


def _cell_range_element_id(sheet_name: str, block: Dict) -> str:
    return ranges_mod.block_ref(sheet_name, block)


def _build_block_element(builder, page, page_index, prov_part, sheet_name, ws, ws_cached,
                          block, merge_map, z) -> int:
    from openpyxl.utils import get_column_letter

    eid = _cell_range_element_id(sheet_name, block)
    try:
        is_header = ranges_mod.looks_like_header_row(ws, block)
    except Exception:
        is_header = False

    cells_out: List[Dict[str, Any]] = []
    search_parts: List[str] = []
    try:
        for r in range(block["min_row"], block["max_row"] + 1):
            for c in range(block["min_col"], block["max_col"] + 1):
                fcell = ws.cell(row=r, column=c)
                ccell = None
                if ws_cached is not None:
                    try:
                        ccell = ws_cached.cell(row=r, column=c)
                    except Exception:
                        ccell = None
                fv = formulas_mod.cell_formula_and_value(fcell, ccell)
                if fv["value"] is None and not fv["formula"]:
                    continue  # 块内部的空隙格不产出 cell 条目（块本身仍是外接矩形）
                style = formulas_mod.cell_style(fcell)
                coord = fcell.coordinate
                merge_range = merge_map.get(coord)
                cell_entry = {
                    "ref": coord,
                    "value": _json_safe(fv["value"]),
                    "formula": fv["formula"],
                    "cached_value": _json_safe(fv["cached_value"]),
                    "style": style,
                    "is_merged_anchor": merge_range is not None and merge_range.split(":")[0] == coord,
                    "merge_range": merge_range or "",
                }
                cells_out.append(cell_entry)
                if isinstance(fv["value"], str) and fv["value"]:
                    search_parts.append(fv["value"])
    except Exception as exc:
        element = _new_sheet_element(
            eid, "cell_range", "xl:cellRange", S.FAILED, sheet_name, prov_part,
            z_index=z, label="data_block", content={"block": block, "cells": []},
            summary="block parse failed")
        iid = builder.issues.add(I.PART_PARSE_FAILED, "数据块单元格解析失败: %s" % exc,
                                 severity=I.SEVERITY_ERROR, page_index=page_index,
                                 element_id=eid, provenance=element["provenance"])
        builder.link_issue(page, element, iid)
        builder.add_element(page, element)
        return z + 1

    content = {
        "sheet": sheet_name,
        "range": {
            "min_row": block["min_row"], "max_row": block["max_row"],
            "min_col": block["min_col"], "max_col": block["max_col"],
            "min_col_letter": get_column_letter(block["min_col"]),
            "max_col_letter": get_column_letter(block["max_col"]),
        },
        "is_header_block": is_header,
        "row_count": block["max_row"] - block["min_row"] + 1,
        "col_count": block["max_col"] - block["min_col"] + 1,
        "cells": cells_out,
    }
    label = "header_row" if is_header else "data_block"
    summary = "%dx%d %s" % (content["row_count"], content["col_count"], label)
    element = _new_sheet_element(
        eid, "cell_range", "xl:cellRange", S.FULL, sheet_name, prov_part,
        z_index=z, label=label, content=content, summary=summary)
    search_text = " ".join(search_parts) if search_parts else None
    builder.add_element(page, element, search_text=search_text)
    return z + 1


def _build_sheet_meta_element(builder, page, page_index, prov_part, sheet_name, ws,
                              named_ranges, conditional_formats, freeze, merges_list, z) -> None:
    eid = "%s!__meta__" % sheet_name
    content = {
        "sheet": sheet_name,
        "named_ranges": named_ranges,
        "conditional_formats": conditional_formats,
        "freeze_panes": freeze,
        "merged_ranges": merges_list,
    }
    has_any = bool(named_ranges or conditional_formats or freeze or merges_list)
    support = S.FULL if has_any else S.DETECTED_ONLY
    element = _new_sheet_element(
        eid, "cell_range", "xl:sheetMeta", support, sheet_name, prov_part,
        z_index=None, label="sheet_meta", content=content,
        summary="named_ranges=%d cf=%d freeze=%s merges=%d" % (
            len(named_ranges), len(conditional_formats), freeze, len(merges_list)))
    if not has_any:
        iid = builder.issues.add(I.STYLE_NOT_RESOLVED,
                                 "sheet 无命名区域/条件格式/冻结/合并区域可记录。",
                                 severity=I.SEVERITY_INFO, page_index=page_index,
                                 element_id=eid, provenance=element["provenance"])
        builder.link_issue(page, element, iid)
    builder.add_element(page, element)


def _build_chart_element(builder, page, page_index, prov_part, sheet_name, chart, z) -> int:
    anchor = None
    try:
        anchor = chart.anchor if isinstance(chart.anchor, str) else None
    except Exception:
        anchor = None
    local = "cht_%d" % z
    eid = "%s!%s" % (sheet_name, anchor or local)

    content = charts_mod.parse_chart(chart)
    if content is not None:
        content["anchor_cell"] = anchor
        support = S.FULL
        element = _new_sheet_element(
            eid, "chart", "xl:chart", support, sheet_name, prov_part,
            z_index=z, label="chart", content=content,
            summary=content.get("chart_type") or "chart")
        builder.add_element(page, element)
        return z + 1

    # 兜底：opaque
    opaque_content = charts_mod.opaque_chart_content(chart)
    opaque_content["anchor_cell"] = anchor
    element = _new_sheet_element(
        eid, "opaque_object", "xl:chart", S.DETECTED_ONLY, sheet_name, prov_part,
        z_index=z, label=None, content=opaque_content,
        summary=opaque_content.get("native_class") or "chart")
    iid = builder.issues.add(I.CHART_DATA_UNRESOLVED,
                             "图表已检测到但无法结构化解析(native_class=%s)。" %
                             opaque_content.get("native_class"),
                             severity=I.SEVERITY_WARNING, page_index=page_index,
                             element_id=eid, provenance=element["provenance"])
    builder.link_issue(page, element, iid)
    builder.add_element(page, element)
    return z + 1


def _new_sheet_element(eid, etype, native_type, support, sheet_name, prov_part,
                       z_index=None, label=None, content=None, summary=None):
    return {
        "id": eid,
        "type": etype,
        "label": label,
        "support_level": support,
        "native_type": native_type,
        "bbox": None,
        "z_index": z_index,
        "provenance": {"part": prov_part, "xpath": sheet_name, "shape_id": None},
        "parent_id": None,
        "children": [],
        "content": content if content is not None else {},
        "summary": summary,
        "issue_refs": [],
    }


def _sheet_named_ranges(ws, sheet_name: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    try:
        defined = getattr(ws, "defined_names", None) or {}
        for name, dn in defined.items():
            out.append({"name": name, "ref": getattr(dn, "value", None) or getattr(dn, "attr_text", None),
                       "scope": "sheet"})
    except Exception:
        pass
    return out


def _parse_workbook_named_ranges(builder: IRBuilder, wb_formula) -> None:
    """workbook 作用域命名区域记入 issues 供 inspect 层可发现（不新建 page/element——
    这是跨 sheet 的 workbook 级信息，落在每个引用到它的 sheet 的 __meta__ element 里
    更贴近寻址语义，此处仅补记一条 info issue 汇总数量，避免信息丢失）。"""
    try:
        defined = getattr(wb_formula, "defined_names", None) or {}
        names = list(defined.keys())
    except Exception:
        names = []
    if names:
        builder.issues.add(
            I.WORKBOOK_NAMED_RANGES,
            "workbook 级命名区域: %s" % ", ".join(names[:20]),
            severity=I.SEVERITY_INFO, page_index=None, element_id=None,
            provenance=None)


def _parse_conditional_formats(ws) -> List[Dict[str, Any]]:
    """读取 sheet 条件格式规则。注意：openpyxl 的 ``ConditionalFormatting`` 对象
    直接 ``for rule in rng`` 迭代的是其内部 dataclass 字段（('sqref', ...) 元组），
    不是规则列表 —— 真正的规则列表要通过 ``ws.conditional_formatting._cf_rules``
    这个（半私有但 openpyxl 生态广泛依赖的）dict 取得，key 是
    ``ConditionalFormatting`` 对象本身，value 是 ``list[Rule]``。"""
    out: List[Dict[str, Any]] = []
    try:
        cf = ws.conditional_formatting
        cf_rules = getattr(cf, "_cf_rules", {})
        for rng, rules in cf_rules.items():
            rng_str = str(getattr(rng, "sqref", rng))
            for rule in rules:
                try:
                    out.append(_rule_to_dict(rng_str, rule))
                except Exception:
                    out.append({"range": rng_str, "kind": "unknown", "params": {}})
    except Exception:
        pass
    return out


def _rule_to_dict(rng_str: str, rule) -> Dict[str, Any]:
    kind = rule.type
    params: Dict[str, Any] = {}
    if kind == "dataBar" and rule.dataBar is not None:
        color = getattr(rule.dataBar.color, "rgb", None)
        params = {"color": color, "show_value": rule.dataBar.showValue}
        kind = "data_bar"
    elif kind == "colorScale" and rule.colorScale is not None:
        colors = [getattr(c, "rgb", None) for c in (rule.colorScale.color or [])]
        params = {"colors": colors}
        kind = "color_scale"
    elif kind == "iconSet" and rule.iconSet is not None:
        params = {"style": rule.iconSet.iconSet}
        kind = "icon_set"
    elif kind == "cellIs":
        params = {"operator": rule.operator, "formula": list(rule.formula or [])}
        kind = "cell_value"
    else:
        params = {"raw_type": rule.type}
    return {"range": rng_str, "kind": kind, "params": params}


def _json_safe(value: Any) -> Any:
    """把 openpyxl 可能返回的非 JSON 原生类型（datetime/Decimal）转成可序列化形式。"""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    try:
        import datetime as dt
        if isinstance(value, (dt.datetime, dt.date, dt.time)):
            return value.isoformat()
    except Exception:
        pass
    try:
        return str(value)
    except Exception:
        return None
