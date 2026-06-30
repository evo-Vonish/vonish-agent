"""动画 / 切换解析（原始 slideN.xml）。python-pptx 无 API（任务书 §5）。

transition：slide 根 <p:transition>，spd→speed，advClick/advTm→advance_*，
            子元素名（p:fade/p:push/...）→ type。

animation：<p:timing>→<p:tnLst> 时间树（par/seq/cTn）。对每个有 presetClass 的
           <p:cTn> 产出一个 animation element：
  presetClass → effect_class（entr/exit/emph/path/media）
  nodeType    → trigger（clickEffect/withEffect/afterEffect）
  presetID→preset_id，presetSubtype→subtype，子 cTn@dur→duration_ms，
  stCondLst/cond@delay→delay_ms。
  行为 p:animEffect@filter→filter，p:animMotion@path→motion_path。
  目标外键 p:cBhvr/p:tgtEl/p:spTgt@spid → 经 shape_id 映射解析为 element id。
  order：时间树遍历序递增。
  无法解析 target → support=failed + RELATION_UNRESOLVED；否则 partial + ANIMATION_PARTIAL
  （仅完整映射的简单效果可 full）。
"""
from __future__ import annotations

from typing import List, Optional

from ...ooxml.xml_utils import NS, find, findall, local_name, to_int, xpath

_PRESET_CLASS_MAP = {
    "entr": "entr",
    "exit": "exit",
    "emph": "emph",
    "path": "path",
    "mediacall": "media",
    "verb": "media",
}
_NODE_TYPE_TRIGGER = {
    "clickEffect": "clickEffect",
    "withEffect": "withEffect",
    "afterEffect": "afterEffect",
}


def parse_transition(slide_root) -> Optional[dict]:
    """从 slide 根解析 <p:transition>。无则 None。"""
    if slide_root is None:
        return None
    trans = find(slide_root, "p:transition")
    if trans is None:
        return None
    ttype = None
    for child in trans:
        ttype = local_name(child)
        break
    advance_on_click = None
    advance_after_ms = None
    adv_click = trans.get("advClick")
    if adv_click is not None:
        advance_on_click = adv_click not in ("0", "false")
    adv_tm = trans.get("advTm")
    if adv_tm is not None:
        advance_after_ms = to_int(adv_tm)
    return {
        "type": ttype,
        "speed": trans.get("spd"),
        "advance_on_click": advance_on_click,
        "advance_after_ms": advance_after_ms,
    }


def _node_xpath(slide_root, ctn) -> str:
    """构造该 cTn 的 xpath（绝对，相对 slide 根）。"""
    tree = slide_root.getroottree()
    # lxml getpath 返回 /*[name]/... 风格；转成带前缀更可读但 getpath 已可定位
    try:
        return tree.getpath(ctn)
    except Exception:
        return "/p:sld/p:timing"


def _collect_effect_ctns(timing) -> List:
    """深度遍历时间树，收集所有带 presetClass 的 cTn（即一个动画效果）。

    保持时间树文档遍历序（order 递增）。
    """
    result = []
    for ctn in findall(timing, ".//p:cTn"):
        if ctn.get("presetClass") is not None:
            result.append(ctn)
    return result


def parse_animations(slide_root, page_index, builder, page, prov_part):
    """解析该 slide 的所有动画，产出 animation element 并加入 page。

    builder：IRBuilder（用 element_id_for_shape 解析外键 + add_element + issue）。
    返回产出的 animation element 数量。
    """
    from ...ir import support as S
    from ...ir import issues as I

    if slide_root is None:
        return 0
    timing = find(slide_root, "p:timing")
    if timing is None:
        return 0

    effects = _collect_effect_ctns(timing)
    order = 0
    produced = 0
    for ctn in effects:
        order += 1
        preset_class = ctn.get("presetClass")
        effect_class = _PRESET_CLASS_MAP.get(preset_class, preset_class)
        node_type = ctn.get("nodeType")
        trigger = _NODE_TYPE_TRIGGER.get(node_type, node_type)
        preset_id = ctn.get("presetID")
        subtype = ctn.get("presetSubtype")

        # duration：自身或子 cTn 的 @dur
        duration_ms = to_int(ctn.get("dur"))
        if duration_ms is None:
            child_dur = find(ctn, ".//p:cTn[@dur]")
            if child_dur is not None:
                duration_ms = to_int(child_dur.get("dur"))

        # delay：stCondLst/cond@delay
        delay_ms = None
        cond = find(ctn, "p:stCondLst/p:cond")
        if cond is not None:
            delay_ms = to_int(cond.get("delay"))

        # 行为：filter / motion_path
        filt = None
        anim_effect = find(ctn, ".//p:animEffect")
        if anim_effect is not None:
            filt = anim_effect.get("filter")
        motion_path = None
        anim_motion = find(ctn, ".//p:animMotion")
        if anim_motion is not None:
            motion_path = anim_motion.get("path")

        # 目标外键：p:cBhvr/p:tgtEl/p:spTgt@spid
        spid = None
        sp_tgt = find(ctn, ".//p:tgtEl/p:spTgt")
        if sp_tgt is not None:
            spid = sp_tgt.get("spid")
        # 文本子范围
        char_range = None
        char_rg = find(ctn, ".//p:txEl/p:charRg")
        if char_rg is not None:
            char_range = {"start": to_int(char_rg.get("st")), "end": to_int(char_rg.get("end"))}

        target_id = None
        resolved = False
        if spid is not None:
            target_id = builder.element_id_for_shape(page_index, to_int(spid))
            resolved = target_id is not None

        xp = _node_xpath(slide_root, ctn)
        provenance = {"part": prov_part, "xpath": xp, "shape_id": None}
        local = "anim%d" % order
        from ...ir.ids import element_id
        eid = element_id(page_index, local)

        content = {
            "target_id": target_id,
            "order": order,
            "trigger": trigger,
            "effect_class": effect_class,
            "preset_id": preset_id,
            "subtype": subtype,
            "duration_ms": float(duration_ms) if duration_ms is not None else None,
            "delay_ms": float(delay_ms) if delay_ms is not None else None,
            "filter": filt,
            "motion_path": motion_path,
            "char_range": char_range,
        }

        # support_level + issue 判定
        if spid is not None and not resolved:
            support = S.FAILED
            iid = builder.issues.add(
                I.RELATION_UNRESOLVED,
                "动画 spTgt@spid=%s 无法解析到本页形状 element。" % spid,
                severity=I.SEVERITY_ERROR, page_index=page_index,
                element_id=eid, provenance=provenance)
        else:
            # 复杂效果（嵌套/未映射行为）标 partial；仅简单完整映射可 full
            is_simple = (motion_path is None and trigger in _NODE_TYPE_TRIGGER.values()
                         and effect_class in ("entr", "exit", "emph"))
            if is_simple and resolved:
                support = S.FULL
                iid = None
            else:
                support = S.PARTIAL
                iid = builder.issues.add(
                    I.ANIMATION_PARTIAL,
                    "效果参数未完整映射（复杂序列/路径/未映射行为按近似处理）。",
                    severity=I.SEVERITY_INFO, page_index=page_index,
                    element_id=eid, provenance=provenance)

        element = {
            "id": eid,
            "type": "animation",
            "label": None,
            "support_level": support,
            "native_type": "p:cTn",
            "bbox": None,
            "z_index": None,
            "provenance": provenance,
            "parent_id": None,
            "children": [],
            "content": content,
            "summary": None,
            "issue_refs": [],
        }
        builder.add_element(page, element)
        if iid:
            builder.link_issue(page, element, iid)
        produced += 1
    return produced
