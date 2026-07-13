"""Chat/Build/Design surface split in the system-prompt builder.

Locks in the behaviour of the per-surface prompt blocks: exactly one of
CHAT_MODE_RULES / BUILD_MODE_RULES / DESIGN_MODE_RULES is injected per turn,
selected by chat_mode, while the shared upgrades live in the always-on blocks.

Surface mapping (see PromptBuilder.build):
  'chat'   -> CHAT_MODE_RULES   (result-first conversation)
  'design' -> DESIGN_MODE_RULES (design-artifact workspace)
  else     -> BUILD_MODE_RULES  ('build' plus any legacy 'work'/'code'/unknown)
"""
from prompt.prompt_builder import PromptBuilder
from prompt.prompt_blocks import (
    CHAT_MODE_RULES,
    BUILD_MODE_RULES,
    DESIGN_MODE_RULES,
    SAFETY_RULES,
    FIXED_HEADER,
    BEHAVIOR_RULES,
)

_SURFACE_BLOCKS = (CHAT_MODE_RULES, BUILD_MODE_RULES, DESIGN_MODE_RULES)


def _build(chat_mode: str) -> str:
    return PromptBuilder().build(
        enabled_tools=[], model_id="test", loaded_modes=set(), chat_mode=chat_mode
    ).content


def test_chat_mode_injects_only_the_chat_block() -> None:
    content = _build("chat")
    assert CHAT_MODE_RULES.content in content
    assert BUILD_MODE_RULES.content not in content
    assert DESIGN_MODE_RULES.content not in content


def test_build_mode_injects_only_the_build_block() -> None:
    content = _build("build")
    assert BUILD_MODE_RULES.content in content
    assert CHAT_MODE_RULES.content not in content
    assert DESIGN_MODE_RULES.content not in content


def test_design_mode_injects_only_the_design_block() -> None:
    content = _build("design")
    assert DESIGN_MODE_RULES.content in content
    assert CHAT_MODE_RULES.content not in content
    assert BUILD_MODE_RULES.content not in content


def test_legacy_work_and_code_surfaces_use_the_build_block() -> None:
    # 'work' and 'code' are the deleted legacy surfaces; both fold into Build.
    for legacy in ("work", "code"):
        content = _build(legacy)
        assert BUILD_MODE_RULES.content in content
        assert CHAT_MODE_RULES.content not in content
        assert DESIGN_MODE_RULES.content not in content


def test_unknown_nonempty_mode_falls_back_to_build() -> None:
    # A non-empty token that isn't 'chat'/'design' routes to Build so no turn is
    # dropped (the API layer normalizes legacy/unknown values before they arrive).
    for mode in ("nonsense", "CODE", "work"):
        content = _build(mode)
        assert BUILD_MODE_RULES.content in content


def test_empty_or_none_mode_defaults_to_chat_at_builder() -> None:
    # With no surface supplied, the builder's own default is the conversational
    # block — the safest bare-build default.
    for mode in ("", None):  # type: ignore[arg-type]
        content = _build(mode)  # type: ignore[arg-type]
        assert CHAT_MODE_RULES.content in content


def test_case_insensitive_surface_selection() -> None:
    assert CHAT_MODE_RULES.content in _build("CHAT")
    assert DESIGN_MODE_RULES.content in _build("Design")


def test_exactly_one_surface_block_per_turn() -> None:
    for mode in ("chat", "build", "design", "work", "code", "nonsense"):
        content = _build(mode)
        present = [b for b in _SURFACE_BLOCKS if b.content in content]
        assert len(present) == 1, f"{mode} injected {len(present)} surface blocks"


def test_build_block_covers_both_deliverables_and_code() -> None:
    # The Build block folds in the old Code mode, so it must speak to coding work
    # as well as office/document deliverables.
    body = BUILD_MODE_RULES.content.lower()
    assert "code" in body
    assert "pptx" in body or "docx" in body or "xlsx" in body


def test_shared_upgrades_apply_to_every_surface() -> None:
    # Honesty / anti-sycophancy and mistake-ownership live in BEHAVIOR_RULES,
    # so they must be present regardless of surface.
    for mode in ("chat", "build", "design"):
        content = _build(mode)
        assert "do not agree by default" in content
        assert BEHAVIOR_RULES.content in content


def test_safety_floor_is_present_in_every_surface() -> None:
    # Safety must not be gated by surface — a distressed user in any surface still
    # gets wellbeing handling, and harmful requests are declined everywhere.
    for mode in ("chat", "build", "design", "work", "code"):
        content = _build(mode)
        assert SAFETY_RULES.content in content
        assert "not a licensed doctor" in content
        assert "self-harm or suicidal thinking" in content


def test_evenhandedness_is_chat_only() -> None:
    # Political/moral neutrality is a conversational stance, not an execution rule.
    chat = _build("chat")
    build = _build("build")
    design = _build("design")
    assert "contested political, moral, or partisan questions" in chat
    assert "contested political, moral, or partisan questions" not in build
    assert "contested political, moral, or partisan questions" not in design


def test_fixed_header_no_longer_mandates_heavy_markdown() -> None:
    # The old unconditional "ALWAYS format responses in Markdown: use ## headings"
    # directive conflicted with prose-by-default; it must be gone.
    assert "ALWAYS format responses in Markdown" not in FIXED_HEADER.content
    assert "not by default" in FIXED_HEADER.content
