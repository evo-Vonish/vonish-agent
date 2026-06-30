"""图片解析：metadata-only + 全文档 core image 选择（≤5 张内嵌 base64）。

A7：OCR 默认关闭；embedded=true 数量 ≤5；其余无 data_url；重复图（同 sha256）
在 core 选择只占一个名额。
"""
from __future__ import annotations

import base64
import hashlib
from typing import List, Optional

from ...ir import issues as I

MAX_CORE_IMAGES = 5


def image_metadata(pic) -> Optional[dict]:
    """读取 pic.image 的 metadata（content_type/filename/像素宽高/sha256）。"""
    try:
        image = pic.image
    except Exception:
        return None
    blob = image.blob
    try:
        size = image.size  # (w_px, h_px)
        w_px, h_px = int(size[0]), int(size[1])
    except Exception:
        w_px = h_px = None
    return {
        "content_type": image.content_type,
        "filename": image.filename,
        "width_px": w_px,
        "height_px": h_px,
        "bytes_sha256": hashlib.sha256(blob).hexdigest(),
        "_blob": blob,  # 临时，core 选择后剔除
    }


def build_image_content(meta: dict) -> dict:
    """初始 content：metadata-only，embedded=false，ocr 关闭。"""
    return {
        "image_meta": {
            "content_type": meta.get("content_type"),
            "filename": meta.get("filename"),
            "width_px": meta.get("width_px"),
            "height_px": meta.get("height_px"),
            "bytes_sha256": meta.get("bytes_sha256"),
        },
        "embedded": False,
        "core_image_reason": None,
        "data_url": None,
        "ocr": {"enabled": False, "text": None},
    }


def select_core_images(image_records: List[dict]):
    """全文档一次性选择 ≤5 张 core image。

    image_records: [{"element": el_dict, "meta": meta_with_blob, "bbox": bbox}]
    就地修改被选中 element 的 content（embedded/data_url/core_image_reason）。
    去重：同 sha256 只占一个名额。装饰图（极小面积）排除。
    返回选中数量。
    """
    seen_sha = set()
    candidates = []
    for rec in image_records:
        meta = rec["meta"]
        sha = meta.get("bytes_sha256")
        if sha in seen_sha:
            continue  # 重复图（含重复 logo）只算一次
        seen_sha.add(sha)
        bbox = rec.get("bbox")
        area = (bbox["w"] * bbox["h"]) if bbox else 0
        # 排除疑似装饰：面积极小
        if bbox and area > 0 and area < 200000:  # < ~ 极小（约 0.0002 sq inch 级别以下）
            continue
        candidates.append((area, rec))
    # 按面积降序（封面/大图优先）
    candidates.sort(key=lambda t: t[0], reverse=True)
    chosen = 0
    for area, rec in candidates:
        if chosen >= MAX_CORE_IMAGES:
            break
        meta = rec["meta"]
        blob = meta.get("_blob")
        if not blob:
            continue
        content = rec["element"]["content"]
        ctype = meta.get("content_type") or "application/octet-stream"
        b64 = base64.b64encode(blob).decode("ascii")
        content["embedded"] = True
        content["data_url"] = "data:%s;base64,%s" % (ctype, b64)
        content["core_image_reason"] = "largest_area"
        chosen += 1
    return chosen
