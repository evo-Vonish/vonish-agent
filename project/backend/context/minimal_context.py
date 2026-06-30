"""Minimal context policy.

The model receives an immutable conversation history until the fixed context
limit is reached. Tool results are the only content reduced for routine model
input: full values remain in the database, while the model sees a head/tail
view unless it explicitly requests a temporary expansion.
"""

from __future__ import annotations

import json
import os
import re
from collections import defaultdict
from typing import Any

MAX_CONTEXT_TOKENS = 256_000
THINKING_RETENTION_TURNS = 8
TOOL_RESULT_MAX_CHARS = 48_000
TOOL_RESULT_EXPANSION_BUILDS = 3

# ---------------------------------------------------------------------------
# Multimodal image content-blocks (云端多模态图片接入)
# ---------------------------------------------------------------------------
#
# Internal image marker. A message / tool result may carry image references by
# embedding blocks of this shape inside a *list* content value:
#
#     {"type": "image", "path": "<abs/rel path>", "caption": "...", "mime": "..."}
#
# This is a provider-agnostic, internal representation. It is converted into the
# concrete OpenAI-compatible multimodal format (image_url / text blocks) only at
# the model-adapter boundary (model_adapter._process_content_for_vision), and
# only when the target model is vision-capable. For non-vision models it is
# replaced with a plain text placeholder.
#
# Keeping it as a dict block (not raw bytes) means the immutable conversation
# history, token estimation, and persistence layers keep working on cheap text;
# only the final request body materializes the bytes.

IMAGE_BLOCK_TYPE = "image"

# File extensions treated as inlineable images by the read_file wiring helper.
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}

# Mapping from extension to mime type used when sniffing fails.
_EXT_TO_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
}


def is_image_block(block: Any) -> bool:
    """Return True if a content block is an internal image marker."""
    return (
        isinstance(block, dict)
        and block.get("type") == IMAGE_BLOCK_TYPE
        and bool(block.get("path"))
    )


def build_image_content_block(
    path: str,
    *,
    caption: str = "",
    mime: str = "",
) -> dict[str, Any]:
    """Wrap a single image path into an internal image content-block.

    This is the entry-point helper the tool layer (e.g. read_file when it reads
    a .png/.jpg/.webp) should call to attach an image to a tool result. The
    returned dict is the internal marker described above; it is NOT yet provider
    multimodal format and never contains raw/base64 bytes — those are only
    produced at the adapter boundary when the model is vision-capable.

    Args:
        path: Filesystem path (absolute preferred) to the image.
        caption: Optional human/model-facing description; falls back to the
            file name. Always preserved so non-vision models and out-of-window
            images still have a text reference.
        mime: Optional explicit mime type; guessed from extension otherwise.

    Returns:
        {"type": "image", "path": ..., "caption": ..., "mime": ...}
    """
    filename = os.path.basename(str(path)) or "image"
    if not mime:
        ext = os.path.splitext(filename)[1].lower()
        mime = _EXT_TO_MIME.get(ext, "")
    return {
        "type": IMAGE_BLOCK_TYPE,
        "path": str(path),
        "caption": str(caption or filename),
        "mime": mime,
        "filename": filename,
    }


def image_block_to_text(block: dict[str, Any], *, supported: bool = True) -> str:
    """Render an image block as a plain-text placeholder / content reference.

    Used both for the non-vision degrade path and for out-of-lifecycle-window
    images on vision models. Keeps the caption + a content_ref to the path so
    the model still knows an image exists and can recall / re-read it.

    Args:
        block: An internal image marker dict.
        supported: When False, signals the current model cannot see images.
    """
    filename = block.get("filename") or os.path.basename(str(block.get("path", ""))) or "image"
    caption = str(block.get("caption") or filename)
    if supported:
        return f"[图片: {filename}; caption: {caption}; content_ref: {block.get('path', '')}]"
    return f"[图片: {filename}，当前模型不支持视觉; caption: {caption}; content_ref: {block.get('path', '')}]"


def content_has_image_block(content: Any) -> bool:
    """Return True if a message/tool content carries any image marker."""
    if isinstance(content, list):
        return any(is_image_block(block) for block in content)
    return False


def apply_image_lifecycle(
    messages: list[dict[str, Any]],
    *,
    rounds: int,
    max_live: int,
) -> list[dict[str, Any]]:
    """Enforce the image lifecycle window over a message list.

    Owner requirement: "一张照片在上下文附带几轮" — a photo should travel as a
    real (vision) image only for the most recent ``rounds`` assistant turns,
    and never more than ``max_live`` live images at once. Older or excess image
    blocks are degraded in-place to a caption + content_ref text block so they
    keep their reference without re-sending bytes.

    The function NEVER mutates the input dicts: it returns new message dicts
    (and new content lists) only for messages that actually changed, otherwise
    it reuses the original object. Messages without image blocks are returned
    untouched (identity preserved), so the pure-text path is unaffected.

    "Round" boundary = each assistant message (model turn). An image is "live"
    if it belongs to one of the most recent ``rounds`` rounds: i.e. at most
    ``rounds`` assistant turns sit at-or-after it (``assistant_after[i] <=
    rounds``). For an image carried by a user/tool message in round r, its own
    round's assistant reply counts, so ``rounds=2`` keeps the two most recent
    user-image rounds live. Among live images, only the ``max_live`` most
    recent (closest to the end) stay as real images; earlier live images also
    degrade. This is deterministic and unit-testable.

    Args:
        messages: Model-facing message dicts (role/content/...).
        rounds: Number of most-recent assistant turns whose images stay live.
        max_live: Maximum simultaneously-live image blocks.

    Returns:
        A new list of messages with image lifecycle applied.
    """
    if rounds < 0:
        rounds = 0
    if max_live < 0:
        max_live = 0

    n = len(messages)
    # assistant_turns_after[i] = number of assistant messages strictly after i.
    assistant_after = [0] * n
    running = 0
    for i in range(n - 1, -1, -1):
        assistant_after[i] = running
        if isinstance(messages[i], dict) and messages[i].get("role") == "assistant":
            running += 1

    # First pass (end -> start): decide which image blocks remain live,
    # honoring both the round window and the global max_live cap.
    live_decisions: dict[tuple[int, int], bool] = {}
    live_count = 0
    for i in range(n - 1, -1, -1):
        msg = messages[i]
        if not isinstance(msg, dict):
            continue
        content = msg.get("content")
        if not content_has_image_block(content):
            continue
        # rounds == 0 disables the live window entirely (everything degrades).
        within_round = rounds > 0 and assistant_after[i] <= rounds
        for j, block in enumerate(content):
            if not is_image_block(block):
                continue
            keep = within_round and live_count < max_live
            live_decisions[(i, j)] = keep
            if keep:
                live_count += 1

    # Second pass (start -> end): rebuild only changed messages. A message
    # changes only if at least one of its image blocks must degrade to text.
    out: list[dict[str, Any]] = []
    for i, msg in enumerate(messages):
        if not isinstance(msg, dict) or not content_has_image_block(msg.get("content")):
            out.append(msg)
            continue
        content = msg["content"]
        needs_change = any(
            is_image_block(block) and not live_decisions.get((i, j), False)
            for j, block in enumerate(content)
        )
        if not needs_change:
            out.append(msg)
            continue
        new_content: list[Any] = []
        for j, block in enumerate(content):
            if is_image_block(block) and not live_decisions.get((i, j), False):
                new_content.append(
                    {"type": "text", "text": image_block_to_text(block, supported=True)}
                )
            else:
                new_content.append(block)
        new_msg = dict(msg)
        new_msg["content"] = new_content
        out.append(new_msg)
    return out

# conversation_id -> tool result id -> remaining context builds
_expansion_windows: dict[str, dict[str, int]] = defaultdict(dict)
_global_expansion_windows: dict[str, int] = defaultdict(int)
_tool_name_expansion_windows: dict[str, dict[str, int]] = defaultdict(dict)
_query_expansion_windows: dict[str, list[dict[str, Any]]] = defaultdict(list)

KEY_SECTION_PATTERNS = [
    r"\b(error|exception|traceback|failed|failure|warning|timeout|denied|invalid)\b",
    r"\b(success|completed|summary|result|evidence|source|citation|content_ref|result_ref)\b",
    r"\b(todo|next|recommend|conclusion|finding|risk|root cause|原因|结论|证据|引用|来源|错误|失败|成功|摘要)\b",
    r"^\s*(#{1,6}\s+|[-*]\s+\[|[-*]\s+|\d+[\.)]\s+)",
    r"\b(https?://|[A-Za-z]:\\|/[\w.-]+/|\.py\b|\.tsx?\b|\.md\b|\.json\b)\b",
]
KEY_SECTION_RE = re.compile("|".join(f"(?:{pattern})" for pattern in KEY_SECTION_PATTERNS), re.IGNORECASE | re.MULTILINE)


def estimate_tokens(value: Any) -> int:
    """Estimate tokens using the convention used throughout the project."""
    if value is None:
        return 0
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, default=str)
    return max(1, len(value) // 4) if value else 0


def serialize_tool_result(value: Any) -> str:
    """Serialize a tool result without losing Unicode or non-JSON values."""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, default=str)


def _compact(text: str) -> str:
    return " ".join(str(text or "").split())


def _split_sections(text: str) -> list[tuple[int, int, str]]:
    """Split long tool output into paragraph/line windows with offsets."""
    if not text:
        return []
    sections: list[tuple[int, int, str]] = []
    for match in re.finditer(r".+?(?:\n\s*\n|\Z)", text, re.DOTALL):
        block = match.group(0)
        if len(block) > 1800:
            start = match.start()
            lines = block.splitlines(keepends=True)
            cursor = start
            chunk: list[str] = []
            chunk_start = cursor
            chunk_len = 0
            for line in lines:
                if chunk and chunk_len + len(line) > 1400:
                    value = "".join(chunk)
                    sections.append((chunk_start, chunk_start + len(value), value))
                    chunk = []
                    chunk_start = cursor
                    chunk_len = 0
                chunk.append(line)
                chunk_len += len(line)
                cursor += len(line)
            if chunk:
                value = "".join(chunk)
                sections.append((chunk_start, chunk_start + len(value), value))
        else:
            sections.append((match.start(), match.end(), block))
    return sections


def _score_section(section: str, query_terms: list[str]) -> int:
    text = section.strip()
    if not text:
        return 0
    score = 0
    score += min(20, len(KEY_SECTION_RE.findall(text)) * 4)
    lower = text.lower()
    for term in query_terms:
        if term and term in lower:
            score += 8
    if len(text) < 80:
        score -= 2
    if len(text) > 1600:
        score -= 2
    if text.lstrip().startswith(("{", "[", "```")):
        score += 2
    return score


def extract_key_sections(
    content: str,
    *,
    max_chars: int,
    query: str = "",
    max_sections: int = 10,
) -> list[str]:
    """Pick useful middle sections from a long tool result."""
    text = str(content or "")
    terms = [term.lower() for term in re.findall(r"[\w\u4e00-\u9fff]{2,}", query or "")[:12]]
    sections = _split_sections(text)
    ranked: list[tuple[int, int, int, str]] = []
    for index, (start, _end, section) in enumerate(sections):
        score = _score_section(section, terms)
        if score <= 0:
            continue
        # Slightly prefer middle evidence over duplicating head/tail.
        if start < len(text) * 0.18 or start > len(text) * 0.82:
            score -= 3
        ranked.append((score, -len(section), index, section.strip()))

    ranked.sort(reverse=True)
    selected: list[tuple[int, str]] = []
    used = 0
    seen: set[str] = set()
    for score, _neg_len, index, section in ranked:
        if len(selected) >= max_sections or used >= max_chars:
            break
        fingerprint = _compact(section[:240]).lower()
        if not fingerprint or fingerprint in seen:
            continue
        seen.add(fingerprint)
        budget = max(240, min(len(section), max_chars - used))
        selected.append((index, section[:budget]))
        used += budget
    selected.sort(key=lambda item: item[0])
    return [section for _, section in selected]


def truncate_tool_result(
    content: str,
    *,
    tool_name: str,
    tool_result_id: str,
    max_chars: int = TOOL_RESULT_MAX_CHARS,
) -> str:
    """Return a model-facing head/key-sections/tail view of a tool result."""
    text = str(content or "")
    if len(text) <= max_chars:
        return text

    marker = (
        "\n\n[... middle of tool result compressed ...]\n"
        f"[tool={tool_name}; tool_result_id={tool_result_id}; "
        f"original_chars={len(text)}]\n"
        "The model sees head + selected key sections + tail. "
        "Call focus_tool_results for targeted recall, expand_tool_result for one full result, "
        "or CRAZY_for_tool_results when a report/final synthesis needs all stored tool evidence.\n"
    )
    available = max(2, max_chars - len(marker) - 240)
    head_chars = max(1200, int(available * 0.34))
    tail_chars = max(1000, int(available * 0.26))
    key_budget = max(1200, available - head_chars - tail_chars)
    key_sections = extract_key_sections(text, max_chars=key_budget)
    if key_sections:
        key_text = "\n\n".join(
            f"[key_section_{index + 1}]\n{section}"
            for index, section in enumerate(key_sections)
        )
    else:
        midpoint = len(text) // 2
        span = min(key_budget, len(text) // 5)
        key_text = f"[middle_context]\n{text[max(0, midpoint - span // 2): midpoint + span // 2]}"
    return (
        f"[tool_result_head]\n{text[:head_chars]}"
        f"{marker}"
        f"{key_text}\n\n"
        f"[tool_result_tail]\n{text[-tail_chars:]}"
    )


def mark_tool_result_expanded(
    conversation_id: str,
    tool_result_id: str,
    builds: int = TOOL_RESULT_EXPANSION_BUILDS,
) -> None:
    """Keep one stored tool result fully visible for upcoming context builds."""
    if conversation_id and tool_result_id:
        _expansion_windows[conversation_id][tool_result_id] = max(1, int(builds))


def mark_all_tool_results_expanded(
    conversation_id: str,
    builds: int = TOOL_RESULT_EXPANSION_BUILDS,
) -> None:
    """Keep all tool results fully visible for upcoming context builds."""
    if conversation_id:
        _global_expansion_windows[conversation_id] = max(1, int(builds))


def mark_tool_result_focus(
    conversation_id: str,
    *,
    tool_result_ids: list[str] | None = None,
    tool_names: list[str] | None = None,
    query: str = "",
    builds: int = TOOL_RESULT_EXPANSION_BUILDS,
) -> None:
    """Open targeted expansion windows by id, tool name, or content query."""
    if not conversation_id:
        return
    window = max(1, int(builds))
    for result_id in tool_result_ids or []:
        if result_id:
            _expansion_windows[conversation_id][str(result_id)] = window
    for tool_name in tool_names or []:
        if tool_name:
            _tool_name_expansion_windows[conversation_id][str(tool_name)] = window
    if query.strip():
        _query_expansion_windows[conversation_id].append(
            {"query": query.strip(), "remaining": window}
        )


def expansion_state(conversation_id: str) -> dict[str, Any]:
    """Return model-facing expansion state for diagnostics/tool output."""
    return {
        "all_results_remaining": _global_expansion_windows.get(conversation_id, 0),
        "tool_result_ids": dict(_expansion_windows.get(conversation_id, {})),
        "tool_names": dict(_tool_name_expansion_windows.get(conversation_id, {})),
        "queries": list(_query_expansion_windows.get(conversation_id, [])),
    }


def _query_matches(content: str, query: str) -> bool:
    terms = [term.lower() for term in re.findall(r"[\w\u4e00-\u9fff]{2,}", query or "")]
    if not terms:
        return False
    haystack = content.lower()
    return all(term in haystack for term in terms[:8])


def is_tool_result_expanded(
    conversation_id: str,
    tool_result_id: str,
    *,
    tool_name: str = "",
    content: str = "",
) -> bool:
    """Return whether a tool result is inside its temporary expansion window."""
    if _global_expansion_windows.get(conversation_id, 0) > 0:
        return True
    if _expansion_windows.get(conversation_id, {}).get(tool_result_id, 0) > 0:
        return True
    if tool_name and _tool_name_expansion_windows.get(conversation_id, {}).get(tool_name, 0) > 0:
        return True
    if content:
        for item in _query_expansion_windows.get(conversation_id, []):
            if int(item.get("remaining", 0)) > 0 and _query_matches(content, str(item.get("query", ""))):
                return True
    return False


def consume_expansion_build(conversation_id: str) -> None:
    """Advance temporary expansion windows after one context build."""
    windows = _expansion_windows.get(conversation_id)
    if windows:
        for result_id in list(windows):
            remaining = windows[result_id] - 1
            if remaining <= 0:
                windows.pop(result_id, None)
            else:
                windows[result_id] = remaining
        if not windows:
            _expansion_windows.pop(conversation_id, None)

    if _global_expansion_windows.get(conversation_id, 0) > 0:
        remaining = _global_expansion_windows[conversation_id] - 1
        if remaining <= 0:
            _global_expansion_windows.pop(conversation_id, None)
        else:
            _global_expansion_windows[conversation_id] = remaining

    name_windows = _tool_name_expansion_windows.get(conversation_id)
    if name_windows:
        for name in list(name_windows):
            remaining = name_windows[name] - 1
            if remaining <= 0:
                name_windows.pop(name, None)
            else:
                name_windows[name] = remaining
        if not name_windows:
            _tool_name_expansion_windows.pop(conversation_id, None)

    query_windows = _query_expansion_windows.get(conversation_id)
    if query_windows:
        next_items = []
        for item in query_windows:
            remaining = int(item.get("remaining", 0)) - 1
            if remaining > 0:
                next_items.append({**item, "remaining": remaining})
        if next_items:
            _query_expansion_windows[conversation_id] = next_items
        else:
            _query_expansion_windows.pop(conversation_id, None)


def format_tool_result_for_context(
    value: Any,
    *,
    conversation_id: str,
    tool_name: str,
    tool_result_id: str,
    force_full: bool = False,
) -> str:
    """Create the tool-result text sent to the model."""
    content = serialize_tool_result(value)
    expanded = force_full or is_tool_result_expanded(
        conversation_id,
        tool_result_id,
        tool_name=tool_name,
        content=content,
    )
    if expanded:
        query_remaining = 0
        for item in _query_expansion_windows.get(conversation_id, []):
            remaining = int(item.get("remaining", 0))
            if remaining > 0 and _query_matches(content, str(item.get("query", ""))):
                query_remaining = max(query_remaining, remaining)
        remaining = max(
            _global_expansion_windows.get(conversation_id, 0),
            _expansion_windows.get(conversation_id, {}).get(tool_result_id, 0),
            _tool_name_expansion_windows.get(conversation_id, {}).get(tool_name, 0),
            query_remaining,
        )
        suffix = ""
        if remaining == 1:
            suffix = (
                "\n\n[tool_result_expansion_notice]\n"
                "This full tool_result expansion expires after this context build. "
                "Call focus_tool_results or CRAZY_for_tool_results again if full evidence is still needed.\n"
            )
        return content + suffix
    return truncate_tool_result(
        content,
        tool_name=tool_name,
        tool_result_id=tool_result_id,
    )


class ContextLimitExceededError(ValueError):
    """Raised when the next model request would exceed the fixed context limit."""

    def __init__(self, token_count: int) -> None:
        self.token_count = token_count
        super().__init__(
            f"Context limit reached: estimated {token_count:,} tokens exceeds "
            f"the fixed {MAX_CONTEXT_TOKENS:,}-token limit. Start a new "
            "conversation or remove large tool output before continuing."
        )
