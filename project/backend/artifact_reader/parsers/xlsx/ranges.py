"""连续数据块检测：把一个 worksheet 的非空单元格切成"矩形数据块"element。

粒度铁律（owner 任务书）：element 粒度是"连续数据块 / 命名区域 / 表头行"，不是每个单
cell 一个 element（太碎），但每个 element 要能定位到 cell range。

算法（v1，简单但确定性强，够用）：
1. 先收集 worksheet 内所有"非空"单元格坐标（有 value 或 formula 或非默认样式的单元格
   都算非空 —— 样式也是要保真读回的内容，纯格式化的空单元格不计入，避免整个 sheet 因
   预格式化而被判定为一个巨块）。
2. 用行游程编码（run-length）识别连续非空行段，再在行段内识别连续非空列段，取交集矩形。
   不做复杂的连通分量分析（v1 边界，见下方 docstring）——对规则表格（标题行+数据矩阵）
   场景完全够用；不规则/稀疏分布的极端情况会被合并进较大的外接矩形块，不丢弃数据，
   只是分块粒度变粗（可接受的降级，不是丢弃）。
3. 每个矩形块产出一个 element，type="cell_range"，element_id 用该块左上/右下 cell ref
   拼成的 "Sheet1!A1:D20" 语义 id。
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from openpyxl.utils import get_column_letter


def _cell_nonempty(cell) -> bool:
    """判定单元格是否"非空"：有值/公式，或有明显非默认样式（fill/border）。"""
    if cell.value is not None:
        return True
    try:
        if cell.fill is not None and cell.fill.fgColor is not None:
            fg = cell.fill.fgColor
            if getattr(fg, "rgb", None) not in (None, "00000000"):
                if cell.fill.fill_type not in (None, "none"):
                    return True
    except Exception:
        pass
    return False


def _row_col_bounds(ws) -> Tuple[int, int, int, int]:
    """worksheet 已用区域边界（1-based，含）。openpyxl dimensions 可能包含纯格式化的
    空区域（Excel 的 usedRange 膨胀是常见现象），下游按非空判定进一步收窄。"""
    min_row = ws.min_row or 1
    max_row = ws.max_row or 1
    min_col = ws.min_column or 1
    max_col = ws.max_column or 1
    return min_row, max_row, min_col, max_col


def detect_blocks(ws) -> List[Dict]:
    """返回矩形数据块列表：[{"min_row","max_row","min_col","max_col"}, ...]（1-based，含）。

    行游程编码 + 列游程编码两阶段：
    - 阶段一：按行扫描，标记每行是否含至少一个非空单元格，把连续非空行分组为"行段"。
    - 阶段二：在每个行段内，按列扫描该行段范围内每列是否含非空单元格，把连续非空列
      分组为"列段"；行段 x 列段的笛卡尔积产出候选矩形，再取每个候选矩形与实际非空
      单元格的外接矩形（避免产出全空的块）。

    已知边界（如实记录，不隐藏）：v1 不做真正的连通分量分析，一个行段内如果左右两块
    数据在不同列范围但共享至少一行，会被合并进同一个外接矩形块（block 粒度变粗，但
    不丢弃任何单元格 —— 符合"零丢弃"铁律，只是块的语义边界不如理想中精确）。
    """
    min_row, max_row, min_col, max_col = _row_col_bounds(ws)
    if max_row < min_row or max_col < min_col:
        return []

    # 阶段一：逐行非空判定
    row_nonempty: Dict[int, bool] = {}
    row_cell_cols: Dict[int, List[int]] = {}
    for r in range(min_row, max_row + 1):
        cols_with_data = []
        for c in range(min_col, max_col + 1):
            cell = ws.cell(row=r, column=c)
            if _cell_nonempty(cell):
                cols_with_data.append(c)
        row_nonempty[r] = bool(cols_with_data)
        row_cell_cols[r] = cols_with_data

    # 行段：连续 row_nonempty=True 的行分组
    row_segments: List[Tuple[int, int]] = []
    seg_start: Optional[int] = None
    for r in range(min_row, max_row + 1):
        if row_nonempty[r]:
            if seg_start is None:
                seg_start = r
        else:
            if seg_start is not None:
                row_segments.append((seg_start, r - 1))
                seg_start = None
    if seg_start is not None:
        row_segments.append((seg_start, max_row))

    blocks: List[Dict] = []
    for seg_r0, seg_r1 in row_segments:
        # 阶段二：该行段内所有非空列的并集，取外接矩形（简化连通分量，见 docstring）
        cols_union: set = set()
        for r in range(seg_r0, seg_r1 + 1):
            cols_union.update(row_cell_cols.get(r, []))
        if not cols_union:
            continue
        blocks.append({
            "min_row": seg_r0,
            "max_row": seg_r1,
            "min_col": min(cols_union),
            "max_col": max(cols_union),
        })
    return blocks


def block_ref(sheet_title: str, block: Dict) -> str:
    """块 -> 'Sheet1!A1:D20' 语义 ref（单格块退化为 'Sheet1!A1'）。"""
    c0 = get_column_letter(block["min_col"])
    c1 = get_column_letter(block["max_col"])
    r0, r1 = block["min_row"], block["max_row"]
    if c0 == c1 and r0 == r1:
        return f"{sheet_title}!{c0}{r0}"
    return f"{sheet_title}!{c0}{r0}:{c1}{r1}"


def cell_ref(sheet_title: str, row: int, col: int) -> str:
    return f"{sheet_title}!{get_column_letter(col)}{row}"


def looks_like_header_row(ws, block: Dict) -> bool:
    """启发式：块首行是否像表头（该行以字符串为主，下一行以数字/公式为主）。

    用于 element label 标注 "header_row" vs 纯 "data_block"，不影响块的物理边界。
    """
    r0 = block["min_row"]
    r1 = block["max_row"]
    if r1 <= r0:
        return False
    first_row_texty = 0
    first_row_total = 0
    second_row_numeric = 0
    second_row_total = 0
    for c in range(block["min_col"], block["max_col"] + 1):
        v0 = ws.cell(row=r0, column=c).value
        if v0 is not None:
            first_row_total += 1
            if isinstance(v0, str):
                first_row_texty += 1
        v1 = ws.cell(row=r0 + 1, column=c).value
        if v1 is not None:
            second_row_total += 1
            if isinstance(v1, (int, float)) or (isinstance(v1, str) and v1.startswith("=")):
                second_row_numeric += 1
    if first_row_total == 0:
        return False
    texty_ratio = first_row_texty / first_row_total
    numeric_ratio = (second_row_numeric / second_row_total) if second_row_total else 0
    return texty_ratio >= 0.6 and numeric_ratio >= 0.4
