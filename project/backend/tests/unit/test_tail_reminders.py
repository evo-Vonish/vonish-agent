"""Tail reminders (append-only, escalating) + frozen-prefix guarantee."""
from __future__ import annotations

from agent.tail_reminders import build_tail_reminders
from context.model_capability import ModelCapability
from prompt.runtime_context import build_runtime_context


def _model():
    return ModelCapability(
        provider="deepseek", model_id="deepseek-v4-pro",
        context_window=128000, max_output_tokens=8192,
        supports_tool_call=True, supports_vision=False,
        supports_json_mode=True, supports_thinking=True,
    )


# --- The frozen prefix must NOT contain volatile facts (cache safety) --------

def test_system_prompt_block_has_no_date_or_live_state():
    block = build_runtime_context(_model(), "conv-x", "work")
    assert "Date:" not in block  # date moved to the tail
    # live workspace state words must not appear in the frozen block
    for volatile in ("non-empty", "empty ·", "交付文件"):
        assert volatile not in block
    assert "Workspace root:" in block  # the stable PATH is fine to keep


# --- The tail carries the volatile 'you are here' anchor ---------------------

def test_tail_always_has_time_anchor():
    note = build_tail_reminders(
        "conv-x", rounds_since_user_text=0, rounds_since_todo=0, reply_nudge_base=8
    )
    assert note.startswith("[运行时状态")


# --- Reply-avoidance escalates with the counter ------------------------------

def test_reply_nudge_escalates():
    def note(n):
        return build_tail_reminders(
            "c", rounds_since_user_text=n, rounds_since_todo=0, reply_nudge_base=8
        )

    assert "播报进展" not in note(3)          # below threshold: no nudge
    assert "[播报进展]" in note(8)            # tier 1
    assert "[请立刻向用户汇报]" in note(14)   # tier 2 (firmer)
    assert "[强制汇报]" in note(20)           # tier 3 (hard)


# --- Todo-avoidance only fires on a long run, and yields to reply nudge ------

def test_todo_nudge_gated_and_lower_priority():
    # reply nudge active → todo nudge suppressed (at most one nudge, reply wins)
    both = build_tail_reminders(
        "c", rounds_since_user_text=20, rounds_since_todo=30, reply_nudge_base=8
    )
    assert "[强制汇报]" in both and "任务列表" not in both.split("[强制汇报]")[1]
    # reply fine, but long run with no todo → todo nudge appears
    todo_only = build_tail_reminders(
        "c", rounds_since_user_text=0, rounds_since_todo=12, reply_nudge_base=8
    )
    assert "set_todo_list" in todo_only


# --- Mode menu is frozen; loaded state lives in the tail (cache win) ----------

def test_mode_menu_is_loaded_independent():
    from agent.mode_registry import render_mode_menu

    # Byte-identical regardless of which packs are 'loaded' → stays cached.
    assert render_mode_menu(set()) == render_mode_menu({"research", "deck"})
    assert "[LOADED]" not in render_mode_menu({"research"})


def test_loaded_packs_surface_in_tail():
    import agent.mode_registry as mr

    cid = "tail-loaded-probe"
    mr.clear_modes(cid)
    empty = build_tail_reminders(
        cid, rounds_since_user_text=0, rounds_since_todo=0, reply_nudge_base=8
    )
    assert "已加载工具包: 无" in empty
    mr.load_modes(cid, ["research"])
    loaded = build_tail_reminders(
        cid, rounds_since_user_text=0, rounds_since_todo=0, reply_nudge_base=8
    )
    assert "已加载工具包: research" in loaded
    mr.clear_modes(cid)
