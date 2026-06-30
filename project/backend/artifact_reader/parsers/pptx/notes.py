"""演讲者备注提取：slide.has_notes_slide → notes_text_frame.text。"""
from __future__ import annotations

from typing import Optional


def extract_notes(slide) -> Optional[str]:
    try:
        if not slide.has_notes_slide:
            return None
        tf = slide.notes_slide.notes_text_frame
        if tf is None:
            return None
        text = tf.text
        return text if text else None
    except Exception:
        return None
