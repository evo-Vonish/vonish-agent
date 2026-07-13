"""Runtime environment context — a dynamic, auto-detected system-prompt block.

Tells the model WHAT it is (model id / provider / capabilities), WHERE it runs
(deployment shape, OS, available shells, key binaries), WHICH conversation it
serves and WHERE the workspace lives.

Dynamic is NOT the same as volatile: provider prefix caching (DeepSeek/Kimi
context caching) treats the system prompt as the cache prefix, so every byte
that changes between turns re-primes the whole conversation cache. Hence:

- process-level facts (OS, shells, binaries, deployment) are probed ONCE and
  memoized;
- conversation-level facts (model, conversation id, workspace path) are stable
  within a conversation by construction;
- genuinely volatile facts are quantised: the date is day-granular, the
  workspace state is a coarse bucket (missing / empty / non-empty) instead of
  an exact entry count.
"""
from __future__ import annotations

import platform
import shutil
import sys
from functools import lru_cache

from core.config import settings
from core.logging import get_logger

logger = get_logger(__name__)

# Binaries the agent's shell/ipython work commonly assumes. Telling the model
# up front which are MISSING prevents doomed tool calls (e.g. ffmpeg on a slim
# cloud sandbox).
_PROBE_BINARIES = ("git", "node", "ffmpeg", "soffice")


def _cjk_font_ok() -> bool:
    """Whether the PPT/chart previews can render Chinese without tofu."""
    try:
        from ppt_engine.preview import fonts_available

        return bool(fonts_available())
    except Exception:
        return False


@lru_cache(maxsize=1)
def probe_environment() -> dict:
    """Process-level environment probe. Cached for the process lifetime."""
    is_windows = platform.system() == "Windows"
    shell_candidates = ("powershell", "cmd") if is_windows else ("bash", "sh")
    shells = [shell for shell in shell_candidates if shutil.which(shell)]
    binaries = {name: bool(shutil.which(name)) for name in _PROBE_BINARIES}
    cjk_font = _cjk_font_ok()
    deployment = (
        "cloud multi-tenant (auth required; treat the machine as shared)"
        if settings.auth_required
        else "local desktop (single user)"
    )
    os_label = f"{platform.system()} {platform.release()}"
    version = platform.version()
    if version:
        os_label += f" ({version})"
    return {
        "os": os_label,
        "python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        "shells": shells,
        "binaries": binaries,
        "deployment": deployment,
        "cjk_font": cjk_font,
    }


def _workspace_root(conversation_id: str) -> str:
    """The workspace PATH only — stable per conversation, so cache-safe in the
    system prompt. The live *state* (empty/non-empty, file counts) changes every
    turn and is intentionally NOT here; it goes to the tail reminder instead."""
    try:
        from services.git_service import workspace_root

        return str(workspace_root(conversation_id))
    except Exception as exc:  # never let the prompt build fail on a probe
        logger.warning("runtime_context workspace probe failed: %s", exc)
        return "unavailable"


def build_runtime_context(model, conversation_id: str, chat_mode: str) -> str:
    """Assemble the '## Runtime Environment' system-prompt section.

    ``model`` is a ModelCapability (duck-typed to avoid an import cycle).
    """
    env = probe_environment()

    caps: list[str] = []
    caps.append(
        "vision ✓"
        if getattr(model, "supports_vision", False)
        else "vision ✗ (you cannot see images — never claim to have viewed a screenshot; ask for text instead)"
    )
    caps.append("thinking ✓" if getattr(model, "supports_thinking", False) else "thinking ✗")

    binaries = env["binaries"]
    present = [name for name, ok in binaries.items() if ok]
    missing = [name for name, ok in binaries.items() if not ok]
    binary_bits = [f"{name} ✓" for name in present] + [f"{name} ✗" for name in missing]
    binaries_line = " · ".join(binary_bits)
    if missing:
        binaries_line += " — never run commands that need a ✗ binary"

    lines = [
        "",
        "## Runtime Environment (auto-detected — trust this over assumptions)",
        f"- Model: {model.model_id} (provider: {model.provider}) · "
        f"context {model.context_window:,} tokens · max output {model.max_output_tokens:,} tokens",
        f"- Capabilities: {' · '.join(caps)}",
        f"- Deployment: {env['deployment']}",
        f"- OS: {env['os']} · shells: {', '.join(env['shells']) or 'none'} · Python {env['python']}",
        f"- Binaries: {binaries_line}",
        (
            "- CJK fonts: ✓ (deck/document/chart previews render Chinese correctly)"
            if env.get("cjk_font")
            else "- CJK fonts: ✗ — PPT/chart PNG previews will render Chinese as tofu; warn the user "
            "that generated .pptx/.docx are correct but their in-app PREVIEW image is garbled until "
            "server fonts are installed"
        ),
        f"- Conversation: {str(conversation_id)[:8]} · surface mode: {chat_mode}",
        f"- Workspace root: {_workspace_root(conversation_id)}",
        "- Deliverables belong in `outputs/` inside the workspace.",
        # NOTE: the current date and live workspace state are DELIBERATELY absent
        # here — they change between turns and would bust the system-prompt cache
        # prefix. They are injected fresh at the message TAIL each round via
        # agent.tail_reminders (append-only, cache-safe).
    ]
    return "\n".join(lines)
