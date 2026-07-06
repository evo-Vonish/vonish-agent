"""Chat/Work surface split in the system-prompt builder.

Locks in the behaviour added when VonishAgent's prompt was upgraded from a
single mode-agnostic ruleset to per-surface blocks: exactly one of
CHAT_MODE_RULES / WORK_MODE_RULES is injected per turn, selected by chat_mode,
while the shared upgrades live in the always-on blocks.
"""
from prompt.prompt_builder import PromptBuilder
from prompt.prompt_blocks import (
    CHAT_MODE_RULES,
    WORK_MODE_RULES,
    SAFETY_RULES,
    FIXED_HEADER,
    BEHAVIOR_RULES,
)


def _build(chat_mode: str) -> str:
    return PromptBuilder().build(
        enabled_tools=[], model_id="test", loaded_modes=set(), chat_mode=chat_mode
    ).content


def test_chat_mode_injects_only_the_chat_block() -> None:
    content = _build("chat")
    assert CHAT_MODE_RULES.content in content
    assert WORK_MODE_RULES.content not in content


def test_work_mode_injects_only_the_work_block() -> None:
    content = _build("work")
    assert WORK_MODE_RULES.content in content
    assert CHAT_MODE_RULES.content not in content


def test_code_surface_uses_the_work_block() -> None:
    # 'code' is an agentic surface; it shares the Work execution discipline.
    content = _build("code")
    assert WORK_MODE_RULES.content in content
    assert CHAT_MODE_RULES.content not in content


def test_unknown_or_empty_mode_falls_back_to_chat() -> None:
    for mode in ("", "CHAT", "nonsense"):
        content = _build(mode)
        # Empty/unknown is treated conservatively as the conversational surface,
        # except an explicit non-chat token which routes to Work.
        if mode.strip().lower() == "chat" or mode.strip() == "":
            assert CHAT_MODE_RULES.content in content
        else:
            assert WORK_MODE_RULES.content in content


def test_exactly_one_surface_block_per_turn() -> None:
    for mode in ("chat", "work", "code"):
        content = _build(mode)
        present = [
            b for b in (CHAT_MODE_RULES, WORK_MODE_RULES) if b.content in content
        ]
        assert len(present) == 1, f"{mode} injected {len(present)} surface blocks"


def test_shared_upgrades_apply_to_both_surfaces() -> None:
    # Honesty / anti-sycophancy and mistake-ownership live in BEHAVIOR_RULES,
    # so they must be present regardless of surface.
    for mode in ("chat", "work"):
        content = _build(mode)
        assert "do not agree by default" in content
        assert BEHAVIOR_RULES.content in content


def test_safety_floor_is_present_in_every_surface() -> None:
    # Safety must not be gated by surface — a distressed user in Work mode still
    # gets wellbeing handling, and harmful requests are declined in both.
    for mode in ("chat", "work", "code"):
        content = _build(mode)
        assert SAFETY_RULES.content in content
        assert "not a licensed doctor" in content
        assert "self-harm or suicidal thinking" in content


def test_evenhandedness_is_chat_only() -> None:
    # Political/moral neutrality is a conversational stance, not an execution rule.
    chat = _build("chat")
    work = _build("work")
    assert "contested political, moral, or partisan questions" in chat
    assert "contested political, moral, or partisan questions" not in work


def test_fixed_header_no_longer_mandates_heavy_markdown() -> None:
    # The old unconditional "ALWAYS format responses in Markdown: use ## headings"
    # directive conflicted with prose-by-default; it must be gone.
    assert "ALWAYS format responses in Markdown" not in FIXED_HEADER.content
    assert "not by default" in FIXED_HEADER.content
