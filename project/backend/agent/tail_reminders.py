"""Tail-injected system reminders — the append-only counterpart to the frozen
system prompt.

PRINCIPLE (owner, 2026-07-08): the system prompt is a CACHE PREFIX. Any byte
that changes between turns invalidates the whole KV-cache prefix on modern
providers (DeepSeek/Kimi context caching), collapsing hit-rate and inflating
cost. So the system prompt must stay FROZEN, short, and stateless — no
timestamp, no workspace state, no dynamically-toggled nudges.

Everything volatile or escalating goes HERE instead: assembled fresh each round
and appended as a single ``{role: "system"}`` message at the TAIL of the
message list (after the latest real message). Tail tokens are un-cached anyway,
so re-sending them costs nothing extra — and the model reads a fresh "you are
here / you're drifting" note at the very end, which creates a visible contrast
it can act on (far more effective than silently mutating the prefix).

Escalation: when the agent shows a persistent bad habit (only tool-calling and
never reporting to the user; running a long task with no todo list), the nudge
grows firmer with a counter — a one-liner becomes a hard directive.
"""
from __future__ import annotations

import json as _json
from datetime import datetime
from pathlib import Path

from core.config import settings
from core.logging import get_logger

logger = get_logger(__name__)


def _pick_tier(count: int, tiers: list[tuple[int, str]]) -> str | None:
    """Return the message for the highest threshold ``count`` has reached."""
    chosen: str | None = None
    for threshold, message in tiers:
        if count >= threshold:
            chosen = message
    return chosen


def _reply_nudge(rounds_since_user_text: int, base: int) -> str | None:
    n = rounds_since_user_text
    return _pick_tier(
        n,
        [
            (
                base,
                "[播报进展] 你已连续多轮只调用工具、没对用户说话。本轮在继续之前，"
                "先用一两句自然语言告诉用户你查到/完成了什么、接下来做什么。简短具体，别复述思维链。",
            ),
            (
                base + 6,
                f"[请立刻向用户汇报] 你已经连续 {n} 轮只干活、没有向用户输出任何可见文字。"
                "用户此刻只看到一堆工具调用、看不到任何进展。**这一轮必须先写一段面向用户的进展说明**，再决定是否继续。",
            ),
            (
                base + 12,
                f"[强制汇报] 已连续 {n} 轮无任何用户可见回复——这是明确的坏习惯。"
                "停止继续调用工具，**本轮只做一件事：向用户完整汇报当前进展、已得到的结果、卡点与下一步**，不要再静默工作。",
            ),
        ],
    )


def _todo_nudge(rounds_since_todo: int, has_todo: bool) -> str | None:
    # Only nudge on genuinely long runs; if a todo list already exists we only
    # escalate much later (avoid nagging when the agent is already tracking).
    n = rounds_since_todo
    floor = 16 if has_todo else 10
    return _pick_tier(
        n,
        [
            (
                floor,
                f"[建议整理任务] 这是一个较长的任务，你已执行 {n} 轮却没有维护任务列表。"
                "用 set_todo_list 把目标拆成可核对的步骤，能让你和用户都看清进度、少漏步。",
            ),
            (
                floor + 8,
                f"[请设置任务列表] 你已连续 {n} 轮在长任务里没有任何任务列表——进度不可见、易漏步、易重复劳动。"
                "**本轮请先用 set_todo_list 列出剩余步骤**再继续。",
            ),
        ],
    )


def _todo_status_line(conversation_id: str) -> tuple[str, bool]:
    """Compact current-todo snapshot from workspace/.agent/todo.json.
    Returns (text, has_items)."""
    todo_path = Path(settings.workspace_root) / conversation_id / ".agent" / "todo.json"
    if not todo_path.exists():
        return "", False
    try:
        data = _json.loads(todo_path.read_text(encoding="utf-8"))
    except Exception:
        return "", False
    items = data.get("items", [])
    if not items:
        return "", False
    counts: dict[str, int] = {}
    for it in items:
        counts[it.get("status", "todo")] = counts.get(it.get("status", "todo"), 0) + 1
    pending = counts.get("todo", 0) + counts.get("doing", 0)
    done = counts.get("done", 0)
    blocked = counts.get("blocked", 0)
    bits = []
    if done:
        bits.append(f"✅{done}")
    if pending:
        bits.append(f"⏳{pending}")
    if blocked:
        bits.append(f"🚫{blocked}")
    titles = " / ".join(
        f"{it.get('status','todo')[:1]}:{str(it.get('title',''))[:24]}" for it in items[:6]
    )
    return f"当前任务列表 {' '.join(bits)} — {titles}", True


def _workspace_line(conversation_id: str) -> str:
    try:
        from services.git_service import workspace_root

        root = workspace_root(conversation_id)
        if not root.is_dir():
            return "工作区尚未创建（首次写入时创建）"
        outputs = root / "outputs"
        n_out = sum(1 for _ in outputs.rglob("*") if _.is_file()) if outputs.is_dir() else 0
        bucket = "非空" if any(root.iterdir()) else "空"
        return f"工作区：{bucket}；outputs/ 内交付文件 {n_out} 个"
    except Exception:
        return ""


def build_tail_reminders(
    conversation_id: str,
    *,
    rounds_since_user_text: int,
    rounds_since_todo: int,
    reply_nudge_base: int,
) -> str:
    """Assemble the ephemeral tail system note for this round.

    Returns "" when there is nothing worth appending. The note always carries a
    cheap 'you are here' anchor (date + workspace) and, when a bad habit is
    active, exactly ONE escalating nudge (reply-avoidance takes priority over
    todo-avoidance to keep the tail lean and pointed).
    """
    lines: list[str] = [f"[运行时状态 · {datetime.now().strftime('%Y-%m-%d %H:%M')}]"]

    # Loaded tool packs — a volatile fact kept OUT of the (cached) mode menu.
    try:
        from agent.mode_registry import get_loaded_modes

        loaded = sorted(get_loaded_modes(conversation_id) or [])
        lines.append(
            f"已加载工具包: {', '.join(loaded)}" if loaded else "已加载工具包: 无（需要时用 load_mode 加载）"
        )
    except Exception:
        pass

    ws = _workspace_line(conversation_id)
    if ws:
        lines.append(ws)

    todo_line, has_todo = _todo_status_line(conversation_id)
    if todo_line:
        lines.append(todo_line)

    # At most one escalating nudge; reply-avoidance outranks todo-avoidance.
    nudge = _reply_nudge(rounds_since_user_text, reply_nudge_base)
    if not nudge:
        nudge = _todo_nudge(rounds_since_todo, has_todo)
    if nudge:
        lines.append("")
        lines.append(nudge)

    # Only the bare anchor with no todo and no nudge → still worth ~15 tokens as
    # a stable "current time / workspace" footer the model can trust.
    return "\n".join(lines)
