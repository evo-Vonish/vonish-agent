"""Runtime-environment prompt block: auto-detected, cache-friendly."""
from __future__ import annotations

import re

from context.model_capability import ModelCapability
from prompt.runtime_context import build_runtime_context, probe_environment


def _model(**overrides) -> ModelCapability:
    base = dict(
        provider="deepseek",
        model_id="deepseek-v4-pro",
        context_window=128000,
        max_output_tokens=8192,
        supports_tool_call=True,
        supports_vision=False,
        supports_json_mode=True,
        supports_thinking=True,
    )
    base.update(overrides)
    return ModelCapability(**base)


def test_probe_is_cached_and_sane():
    first = probe_environment()
    second = probe_environment()
    assert first is second  # lru_cache — probes must not run per turn
    assert first["shells"], "at least one shell must be detected"
    assert set(first["binaries"]) == {"git", "node", "ffmpeg", "soffice"}
    assert "cjk_font" in first and isinstance(first["cjk_font"], bool)
    assert "Python" not in first["python"]  # bare version string


def test_block_contains_identity_env_conversation_workspace():
    block = build_runtime_context(_model(), "abcd1234-ffff-0000", "work")
    assert "## Runtime Environment" in block
    assert "deepseek-v4-pro" in block and "provider: deepseek" in block
    assert "context 128,000 tokens" in block
    # vision ✗ must carry the do-not-hallucinate-screenshots warning
    assert "vision ✗" in block and "never claim" in block
    assert "surface mode: work" in block
    # The Conversation line itself uses the short id (the workspace PATH may
    # legitimately contain the full id).
    conv_line = next(line for line in block.splitlines() if line.startswith("- Conversation:"))
    assert "abcd1234" in conv_line and "abcd1234-ffff" not in conv_line
    # Date is DELIBERATELY absent from the frozen block (it lives in the tail).
    assert "Date:" not in block
    assert "Workspace root:" in block


def test_vision_capable_model_has_no_warning():
    block = build_runtime_context(_model(supports_vision=True), "c1", "chat")
    assert "vision ✓" in block


def test_block_is_stable_within_a_conversation():
    a = build_runtime_context(_model(), "same-conv", "chat")
    b = build_runtime_context(_model(), "same-conv", "chat")
    assert a == b  # byte-stable → provider prefix cache keeps hitting
