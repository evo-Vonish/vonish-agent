"""element id 生成：p{page}-{local}。

id 必须全局唯一且稳定（A4/G4：同文件重复解析两次 id 集合完全一致）。
local 部分由调用方提供确定性后缀（如 shape_id 或 spTree 序号），不依赖随机/时间。
"""
from __future__ import annotations


def element_id(page_index: int, local: str) -> str:
    """形如 p0-sp3 / p1-anim2 / p2-unk1。"""
    return "p%d-%s" % (page_index, local)


def issue_id(seq: int) -> str:
    """全局 issue id：issue_1, issue_2 ...（确定性递增）。"""
    return "issue_%d" % seq
