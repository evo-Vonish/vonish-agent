"""support_level 常量与定义（报告 §10.2，写进 code）。

- full         : 对象语义被完整结构化解析（text run / cell value / chart series cached）。
- partial      : 主体解析但有缺失（chart 有 cached 无源公式；动画解了 preset 但 path 未解）。
- detected_only: 检测到存在但未解析内容（SmartArt 知道是 dgm 但未展开；OLE 仅 prog_id）。
- unsupported  : 明确不支持该类型解析（当前版本范围外）。
- failed       : 尝试解析但抛错（XML 损坏、AlternateContent 两分支都失败、动画外键无法解析）。
"""
from __future__ import annotations

FULL = "full"
PARTIAL = "partial"
DETECTED_ONLY = "detected_only"
UNSUPPORTED = "unsupported"
FAILED = "failed"

ALL = (FULL, PARTIAL, DETECTED_ONLY, UNSUPPORTED, FAILED)
NON_FULL = (PARTIAL, DETECTED_ONLY, UNSUPPORTED, FAILED)
