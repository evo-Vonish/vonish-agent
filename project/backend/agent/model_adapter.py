"""Model Adapter layer for the Agent system.

Provides a unified interface for the three supported LLM providers:
- DeepSeek (deepseek-v4-pro)
- Kimi / Moonshot (kimi-k2.7-code)
- GLM / Zhipu AI (glm-5.2)

Implements abstract ModelAdapter with stream_chat() interface.

Design note: the streaming transport, SSE parsing, incremental tool-call
accumulation, and connection retry are shared in the base class. Each provider
only customizes _build_request_body() (the thinking / tool / structured-output
knobs differ per vendor) and get_capabilities(). This keeps the per-provider
wire quirks in exactly one place each.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import os
from abc import ABC, abstractmethod
from typing import Any, AsyncGenerator, Literal, TypedDict

import httpx
from pydantic import BaseModel, Field

from agent.message_sanitizer import sanitize_model_messages
from context.minimal_context import (
    IMAGE_BLOCK_TYPE,
    image_block_to_text,
    is_image_block,
)
from core.config import settings
from core.logging import get_logger

logger = get_logger(__name__)

# Client-side auto-reconnect: retry a dropped/refused stream ONLY before any
# content has been yielded (connect errors, 429, 5xx). Once tokens have started
# flowing there is no server-side resume token for any of the three providers,
# so we never silently re-request mid-stream (that would duplicate output); the
# agent loop's higher-level resume handles that case.
_STREAM_MAX_RETRIES = 2
_STREAM_RETRY_BACKOFF_SECONDS = 1.0


# ---------------------------------------------------------------------------
# Multimodal image encoding helpers
# ---------------------------------------------------------------------------

# Extension -> mime fallback used when content sniffing is unavailable.
_IMAGE_EXT_TO_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
}

# Magic-byte signatures for mime sniffing (covers the common web image formats).
_IMAGE_MAGIC = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
    (b"BM", "image/bmp"),
)


def _sniff_image_mime(data: bytes, path: str) -> str:
    """Guess an image mime type from magic bytes, falling back to extension."""
    for signature, mime in _IMAGE_MAGIC:
        if data.startswith(signature):
            return mime
    # WEBP: "RIFF....WEBP"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    ext = os.path.splitext(path)[1].lower()
    return _IMAGE_EXT_TO_MIME.get(ext, "image/png")


def _encode_image_for_vision(
    path: str,
    *,
    max_edge: int,
    max_bytes: int,
) -> tuple[str, str] | None:
    """Read an image, optionally downscale it, and return (mime, base64).

    Single-image protection: if the longest edge exceeds ``max_edge`` the image
    is downscaled (aspect preserved) via Pillow before encoding, to avoid
    blowing up the token budget. If the resulting encoded payload still exceeds
    ``max_bytes`` the function returns None so the caller can degrade to text.

    Returns None on any failure (missing file, unreadable, too large), which
    signals the caller to fall back to a text placeholder. Never raises.
    """
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except Exception as e:
        logger.warning(f"Vision image read failed for {path}: {e}")
        return None

    if not raw:
        return None

    mime = _sniff_image_mime(raw, path)
    encoded_bytes = raw

    # Downscale if too large on the longest edge (best-effort; Pillow optional).
    try:
        from PIL import Image  # type: ignore

        with Image.open(io.BytesIO(raw)) as img:
            width, height = img.size
            longest = max(width, height)
            needs_resize = max_edge > 0 and longest > max_edge
            needs_shrink_bytes = len(raw) > max_bytes
            if needs_resize or needs_shrink_bytes:
                work = img
                if needs_resize:
                    scale = max_edge / float(longest)
                    new_size = (
                        max(1, int(width * scale)),
                        max(1, int(height * scale)),
                    )
                    work = img.resize(new_size, Image.LANCZOS)
                # Re-encode. Normalize to PNG/JPEG for broad provider support.
                buf = io.BytesIO()
                if mime == "image/jpeg":
                    rgb = work.convert("RGB")
                    rgb.save(buf, format="JPEG", quality=85, optimize=True)
                    mime = "image/jpeg"
                else:
                    work.convert("RGBA").save(buf, format="PNG", optimize=True)
                    mime = "image/png"
                encoded_bytes = buf.getvalue()
    except Exception as e:
        # Pillow missing or decode failed: fall back to raw bytes, still gated
        # by the max_bytes hard cap below.
        logger.debug(f"Vision image resize skipped for {path}: {e}")
        encoded_bytes = raw

    if max_bytes > 0 and len(encoded_bytes) > max_bytes:
        logger.warning(
            f"Vision image too large after processing ({len(encoded_bytes)} bytes), "
            f"degrading to text: {path}"
        )
        return None

    b64 = base64.b64encode(encoded_bytes).decode("ascii")
    return mime, b64


def _image_block_to_image_url(
    block: dict[str, Any],
    *,
    max_edge: int,
    max_bytes: int,
) -> dict[str, Any] | None:
    """Convert an internal image marker to an OpenAI-compatible image_url block.

    Returns None if the image cannot be encoded (caller degrades to text).
    """
    path = str(block.get("path", ""))
    if not path:
        return None
    encoded = _encode_image_for_vision(path, max_edge=max_edge, max_bytes=max_bytes)
    if encoded is None:
        return None
    mime, b64 = encoded
    return {
        "type": "image_url",
        "image_url": {"url": f"data:{mime};base64,{b64}"},
    }

# ---------------------------------------------------------------------------
# Type Definitions
# ---------------------------------------------------------------------------


class TokenUsage(TypedDict, total=False):
    """Token usage statistics."""

    input_tokens: int
    output_tokens: int
    cached_tokens: int
    reasoning_tokens: int


class StreamChunk(TypedDict, total=False):
    """A chunk from the model's streaming response.

    ``tool_call_delta`` carries the *raw* incremental tool-call fragments (each
    a dict with ``index`` and a partial ``function.arguments`` string) in the
    ``tool_calls`` field, for live rendering of streamed tool JSON. ``done`` may
    carry the *assembled* final tool_calls (also in ``tool_calls``); the two are
    told apart by ``type``.
    """

    type: Literal[
        "thinking_delta",
        "text_delta",
        "tool_call_delta",
        "tool_call",
        "usage",
        "done",
    ]
    content: str | dict[str, Any] | None
    usage: TokenUsage | None
    # Accumulated tool calls (on "done") or raw incremental fragments (on "tool_call_delta").
    tool_calls: list[dict[str, Any]] | None


class ModelCapability(TypedDict):
    """Capabilities of a specific model."""

    provider: str
    model_id: str
    context_window: int
    max_output_tokens: int
    supports_vision: bool
    supports_json_mode: bool
    supports_thinking: bool
    supports_context_cache: bool


class MessageBlock(BaseModel):
    """A message block for model input.

    Supports:
    - Regular text messages: role + content string
    - Tool-call messages: role="assistant", content=None, tool_calls=[...]
    - Tool-result messages: role="tool", content="result", tool_call_id="..."
    """

    role: str  # system | user | assistant | tool
    content: str | list[dict[str, Any]] | None = None
    thinking_content: str | None = None
    tool_calls: list[dict[str, Any]] | None = None
    tool_call_id: str | None = None


class ToolDefinition(BaseModel):
    """Tool definition for model function calling."""

    name: str
    description: str
    parameters: dict[str, Any]


ASSISTANT_TOOL_REASONING_STUB = "I prepared the next tool call."
ASSISTANT_EMPTY_CONTENT_STUB = "[Historical assistant checkpoint; no visible final text was stored.]"


# ---------------------------------------------------------------------------
# Abstract Model Adapter
# ---------------------------------------------------------------------------


class ModelAdapter(ABC):
    """Abstract base class for model adapters.

    Concrete providers implement :meth:`_build_request_body` (the per-vendor
    thinking / tools / structured-output wire shape) and :meth:`get_capabilities`.
    The streaming transport, SSE parsing, incremental tool-call accumulation and
    connection retry are shared here so every provider behaves identically on the
    wire-handling side.
    """

    #: Human-readable provider name used in logs and error codes.
    PROVIDER_NAME: str = "Model"
    #: Env var name (without value) surfaced when the key is missing.
    ENV_KEY_NAME: str = "API_KEY"

    def __init__(
        self,
        model_id: str,
        api_key: str | None = None,
        api_base: str | None = None,
    ) -> None:
        self.model_id = model_id
        self.api_key = api_key or ""
        self.api_base = api_base.rstrip("/") if api_base else ""
        self._client: httpx.AsyncClient | None = None
        self._tool_call_acc: dict[int, dict] = {}

    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create an HTTP client."""
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(120.0, connect=10.0),
                trust_env=False,
            )
        return self._client

    @property
    def provider_model(self) -> str:
        """Wire model id sent to the provider (override via MODEL_MAP)."""
        model_map = getattr(self, "MODEL_MAP", {})
        return model_map.get(self.model_id, self.model_id)

    @abstractmethod
    def get_capabilities(self) -> ModelCapability:
        """Return the model's capabilities."""
        ...

    @abstractmethod
    def _build_request_body(
        self,
        messages: list[MessageBlock],
        system_prompt: str | None,
        tools: list[ToolDefinition] | None,
        enable_thinking: bool,
        json_mode: bool,
    ) -> dict[str, Any]:
        """Build the API request body."""
        ...

    # ------------------------------------------------------------------
    # Shared message assembly (OpenAI-compatible for all three providers)
    # ------------------------------------------------------------------

    def _build_api_messages(
        self,
        messages: list[MessageBlock],
        system_prompt: str | None,
        enable_thinking: bool,
        *,
        vision: bool,
    ) -> list[dict[str, Any]]:
        """Convert MessageBlocks to OpenAI-compatible message dicts.

        Carries reasoning_content back onto assistant turns (preserved thinking):
        tool-call assistant turns MUST retain reasoning_content (Kimi/GLM error
        otherwise), and any assistant turn with stored thinking replays it so the
        model continues its prior chain-of-thought across turns.
        """
        api_messages: list[dict[str, Any]] = []
        if system_prompt:
            api_messages.append({"role": "system", "content": system_prompt})

        for msg in messages:
            # Tolerate raw dict messages some context/compression paths inject
            # alongside MessageBlock objects — normalize before attribute access.
            if isinstance(msg, dict):
                msg = MessageBlock(**{k: v for k, v in msg.items() if k in MessageBlock.model_fields})
            api_msg: dict[str, Any] = {"role": msg.role}

            if msg.content is not None:
                if vision and isinstance(msg.content, (str, list)):
                    # Vision path: no-op for plain strings and image-free lists.
                    api_msg["content"] = self._process_content_for_vision(msg.content)
                elif isinstance(msg.content, str):
                    api_msg["content"] = msg.content
                elif isinstance(msg.content, list):
                    # Non-vision: image markers degrade to text and collapse to a
                    # string; image-free lists keep the prior json.dumps behavior.
                    if any(is_image_block(b) for b in msg.content):
                        api_msg["content"] = self._process_content_blocks(msg.content)
                    else:
                        api_msg["content"] = json.dumps(msg.content)
                else:
                    api_msg["content"] = json.dumps(msg.content)

            if msg.tool_calls:
                api_msg["tool_calls"] = msg.tool_calls
            if msg.role == "assistant" and msg.tool_calls and "content" not in api_msg:
                # Thinking-enabled providers reject assistant tool-call history
                # unless both content and reasoning_content are present.
                api_msg["content"] = ""
            if msg.role == "assistant" and msg.tool_calls:
                # PRESERVED THINKING (required): the tool-call turn must carry its
                # reasoning_content back verbatim or Kimi/GLM return 400.
                api_msg["reasoning_content"] = (
                    msg.thinking_content or ASSISTANT_TOOL_REASONING_STUB
                )
            elif enable_thinking and msg.role == "assistant" and msg.thinking_content:
                api_msg["reasoning_content"] = msg.thinking_content
            if msg.role == "assistant" and "content" not in api_msg and not msg.tool_calls:
                api_msg["content"] = ASSISTANT_EMPTY_CONTENT_STUB
            if msg.tool_call_id:
                api_msg["tool_call_id"] = msg.tool_call_id

            api_messages.append(api_msg)

        return api_messages

    def _tool_defs_body(self, tools: list[ToolDefinition] | None) -> list[dict[str, Any]] | None:
        """Standard OpenAI function-tool schema block (shared by all providers)."""
        if not tools:
            return None
        return [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.parameters,
                },
            }
            for t in tools
        ]

    # ------------------------------------------------------------------
    # Multimodal content processing (shared by all OpenAI-compatible providers)
    # ------------------------------------------------------------------

    def _supports_vision(self) -> bool:
        """Whether the current model can accept image_url blocks."""
        try:
            return bool(self.get_capabilities().get("supports_vision"))
        except Exception:
            return False

    def _process_content_for_vision(
        self, content: str | list[dict[str, Any]] | None
    ) -> str | list[dict[str, Any]] | None:
        """Unified multimodal entry point at the adapter boundary.

        Dispatches by content shape:
          - ``str`` / ``None``: returned unchanged. Image markers only ever live
            inside *list* content, so plain strings never carry an image and the
            pure-text path is byte-for-byte identical to before this feature.
          - ``list``: if it contains at least one internal image marker, it is
            converted via :meth:`_process_content_blocks` (image_url for vision
            models, text placeholder otherwise). A list with no image marker is
            returned untouched so existing non-image multimodal payloads are
            unaffected.
        """
        if isinstance(content, list):
            if any(is_image_block(b) for b in content):
                return self._process_content_blocks(content)
            return content
        return content

    def _process_content_blocks(
        self, content: list[dict[str, Any]]
    ) -> str | list[dict[str, Any]]:
        """Convert a list content value into provider-ready content.

        Handles the internal image marker ({"type": "image", ...}):
          - vision model: encode -> {"type": "image_url", ...}; on encode
            failure, degrade to a text block.
          - non-vision model: ALWAYS degrade to a "[图片: ...]" text block;
            an image_url is never emitted for a model that cannot see it.

        Non-image blocks are passed through untouched. If, after processing,
        the list contains no image_url block (e.g. all text), it is collapsed
        back to a plain string so the pure-text path and providers that expect
        string content are entirely unaffected.
        """
        supports_vision = self._supports_vision()
        max_edge = int(getattr(settings, "image_max_edge_px", 1568) or 0)
        max_bytes = int(getattr(settings, "image_max_bytes", 5_000_000) or 0)

        processed: list[dict[str, Any]] = []
        has_image_url = False
        for block in content:
            if is_image_block(block):
                if supports_vision:
                    image_url = _image_block_to_image_url(
                        block, max_edge=max_edge, max_bytes=max_bytes
                    )
                    if image_url is not None:
                        processed.append(image_url)
                        has_image_url = True
                        continue
                    # Encode failed -> degrade to text (still vision-capable).
                    processed.append(
                        {"type": "text", "text": image_block_to_text(block, supported=True)}
                    )
                else:
                    processed.append(
                        {"type": "text", "text": image_block_to_text(block, supported=False)}
                    )
            elif isinstance(block, dict):
                processed.append(block)
            else:
                # Unknown scalar inside a list — coerce to a text block.
                processed.append({"type": "text", "text": str(block)})

        if has_image_url:
            # 强硬要求(owner)：把"看图→先描述再推理"焊进随图同行的指令，确保模型在思维链里
            # 真正逐张审视图片而非一扫而过，显著提升视觉任务质量。仅在确有图片喂给视觉模型时注入。
            processed.insert(0, {
                "type": "text",
                "text": (
                    "[图像分析要求] 本条消息附带了图片。你必须在推理(思维链)中先逐一仔细观察并描述"
                    "每张图实际呈现的内容——主体、文字、版式、颜色、图表/数据的关键数值——再据此得出"
                    "结论或采取行动。禁止跳过图片或臆测其内容；未经审视的图片是视觉任务出错的首要原因。"
                ),
            })

        if not has_image_url:
            # Collapse text-only content back into a single string to preserve
            # the exact prior behavior for non-image multimodal lists.
            texts = [
                str(b.get("text", ""))
                for b in processed
                if isinstance(b, dict) and b.get("type") == "text"
            ]
            if len(processed) == len(texts):
                return "\n".join(t for t in texts if t)
        return processed

    async def close(self) -> None:
        """Close the HTTP client."""
        if self._client and not self._client.is_closed:
            await self._client.aclose()

    async def _provider_http_error(
        self,
        provider: str,
        response: httpx.Response,
    ) -> StreamChunk:
        """Read and format a provider HTTP error without leaking credentials."""
        try:
            detail = (await response.aread()).decode("utf-8", errors="replace").strip()
        except Exception:
            detail = ""

        message = (
            f"HTTP {response.status_code}: {detail}"
            if detail
            else f"HTTP {response.status_code}: {response.reason_phrase}"
        )
        logger.error(
            f"{provider} API HTTP error",
            extra={
                "status": response.status_code,
                "detail": detail[:1000],
                "model": self.model_id,
            },
        )
        return StreamChunk(
            type="done",
            content={
                "error": message[:2000],
                "code": f"{provider.upper()}_HTTP_{response.status_code}".replace(" ", "_"),
                "status": response.status_code,
            },
            usage=None,
        )

    # ------------------------------------------------------------------
    # Incremental tool-call accumulator (shared)
    # ------------------------------------------------------------------

    def _accumulate_tool_calls(self, raw_tool_calls: list[dict]) -> None:
        """Accumulate incremental streaming tool_calls keyed by ``index``."""
        for tc in raw_tool_calls:
            idx = tc.get("index", 0)
            if idx not in self._tool_call_acc:
                self._tool_call_acc[idx] = {
                    "id": tc.get("id", ""),
                    "type": "function",
                    "function": {"name": "", "arguments": ""},
                }
            acc = self._tool_call_acc[idx]
            if tc.get("id"):
                acc["id"] = tc["id"]
            fn = tc.get("function", {})
            if fn.get("name"):
                acc["function"]["name"] = fn["name"]
            if "arguments" in fn and fn["arguments"]:
                acc["function"]["arguments"] += fn["arguments"]

    def _flush_tool_calls(self) -> list[dict] | None:
        """Return assembled tool_calls in call order (by ``index``) and reset."""
        if not self._tool_call_acc:
            return None
        result = [
            {
                "id": v["id"],
                "type": v["type"],
                "function": {
                    "name": v["function"]["name"],
                    "arguments": v["function"]["arguments"],
                },
            }
            # Order by the integer accumulator key = provider call order. (The
            # old code sorted by string ``id``, which scrambled call order when
            # providers streamed ids that don't sort lexically.)
            for _, v in sorted(self._tool_call_acc.items(), key=lambda kv: kv[0])
        ]
        self._tool_call_acc = {}
        return result or None

    # ------------------------------------------------------------------
    # SSE parsing (shared OpenAI-compatible contract)
    # ------------------------------------------------------------------

    def _parse_stream_line(self, line: str) -> StreamChunk | None:
        """Parse one OpenAI-compatible SSE line into a StreamChunk.

        Emits, in order of arrival:
        - thinking_delta   (delta.reasoning_content)
        - text_delta       (delta.content)
        - tool_call_delta  (raw incremental delta.tool_calls fragments)
        - done             (assembled tool_calls on finish_reason == "tool_calls")
        - usage            (final usage block)
        """
        if not line.startswith("data: "):
            return None

        data = line[6:]
        if data.strip() == "[DONE]":
            return StreamChunk(type="done", content=None, usage=None)

        try:
            parsed = json.loads(data)
        except json.JSONDecodeError:
            return None

        choices = parsed.get("choices", [])
        if not choices:
            usage_data = parsed.get("usage")
            if usage_data:
                return StreamChunk(type="usage", content=None, usage=self._parse_usage(usage_data))
            return None

        delta = choices[0].get("delta", {})
        finish_reason = choices[0].get("finish_reason")

        if delta.get("reasoning_content"):
            return StreamChunk(type="thinking_delta", content=delta["reasoning_content"], usage=None)

        if delta.get("content"):
            return StreamChunk(type="text_delta", content=delta["content"], usage=None)

        raw_tool_calls = delta.get("tool_calls")
        if raw_tool_calls:
            self._accumulate_tool_calls(raw_tool_calls)

        # A chunk may carry the final fragment AND finish_reason together: flush wins.
        if finish_reason == "tool_calls":
            assembled = self._flush_tool_calls()
            if assembled:
                return StreamChunk(type="done", content=None, usage=None, tool_calls=assembled)

        # Otherwise surface the raw fragment so the UI can stream tool JSON live.
        if raw_tool_calls:
            return StreamChunk(
                type="tool_call_delta",
                content=None,
                usage=None,
                tool_calls=raw_tool_calls,
            )

        return None

    @staticmethod
    def _parse_usage(usage_data: dict[str, Any]) -> TokenUsage:
        """Read usage, handling cached-token nesting across providers.

        DeepSeek reports cache hits as ``prompt_cache_hit_tokens``; GLM/Kimi nest
        them under ``prompt_tokens_details.cached_tokens``. Read all three so
        cached input is never mis-billed as uncached.
        """
        cached = usage_data.get("prompt_cache_hit_tokens")
        if cached is None:
            details = usage_data.get("prompt_tokens_details") or {}
            cached = details.get("cached_tokens", usage_data.get("cached_tokens", 0))
        out_details = usage_data.get("completion_tokens_details") or {}
        return TokenUsage(
            input_tokens=int(usage_data.get("prompt_tokens", 0) or 0),
            output_tokens=int(usage_data.get("completion_tokens", 0) or 0),
            cached_tokens=int(cached or 0),
            reasoning_tokens=int(out_details.get("reasoning_tokens", 0) or 0),
        )

    # ------------------------------------------------------------------
    # Streaming transport with bounded pre-content auto-reconnect (shared)
    # ------------------------------------------------------------------

    async def stream_chat(
        self,
        messages: list[MessageBlock],
        system_prompt: str | None = None,
        tools: list[ToolDefinition] | None = None,
        enable_thinking: bool = True,
        json_mode: bool = False,
    ) -> AsyncGenerator[StreamChunk, None]:
        """Stream a chat completion, retrying only before the first token."""
        if not self.api_key:
            yield StreamChunk(
                type="done",
                content={"error": f"{self.ENV_KEY_NAME} is not configured."},
                usage=None,
            )
            return

        body = self._build_request_body(
            messages, system_prompt, tools, enable_thinking, json_mode
        )
        client = await self._get_client()
        url = f"{self.api_base}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        logger.debug(
            f"{self.PROVIDER_NAME} stream_chat request",
            extra={
                "model": self.model_id,
                "message_count": len(messages),
                "has_tools": bool(tools),
            },
        )

        attempt = 0
        while True:
            # Fresh accumulator per attempt so a pre-content retry can't inherit
            # a half-built tool call.
            self._tool_call_acc = {}
            yielded_any = False
            try:
                async with client.stream("POST", url, headers=headers, json=body) as response:
                    if response.status_code >= 400:
                        retryable = response.status_code == 429 or response.status_code >= 500
                        if retryable and attempt < _STREAM_MAX_RETRIES:
                            attempt += 1
                            await response.aread()
                            await asyncio.sleep(_STREAM_RETRY_BACKOFF_SECONDS * attempt)
                            continue
                        yield await self._provider_http_error(self.PROVIDER_NAME, response)
                        return

                    async for raw_line in response.aiter_lines():
                        if not raw_line.strip():
                            continue
                        chunk = self._parse_stream_line(raw_line)
                        if chunk:
                            yielded_any = True
                            yield chunk
                return  # stream completed normally
            except (httpx.TransportError, httpx.TimeoutException) as e:
                # Connection-level failure. Only safe to retry if nothing has
                # been emitted yet (no server resume token → mid-stream retry
                # would duplicate output).
                if not yielded_any and attempt < _STREAM_MAX_RETRIES:
                    attempt += 1
                    logger.warning(
                        f"{self.PROVIDER_NAME} stream reconnect",
                        extra={"attempt": attempt, "error": str(e)},
                    )
                    await asyncio.sleep(_STREAM_RETRY_BACKOFF_SECONDS * attempt)
                    continue
                logger.error(f"{self.PROVIDER_NAME} API error", extra={"error": str(e)})
                yield StreamChunk(type="done", content={"error": str(e)}, usage=None)
                return
            except Exception as e:
                logger.error(f"{self.PROVIDER_NAME} API error", extra={"error": str(e)})
                yield StreamChunk(type="done", content={"error": str(e)}, usage=None)
                return


# ---------------------------------------------------------------------------
# DeepSeek Adapter
# ---------------------------------------------------------------------------


class DeepSeekAdapter(ModelAdapter):
    """Adapter for DeepSeek API (deepseek-v4-pro).

    Features:
    - thinking parameter locked to max effort
    - reasoning_content / content split
    - JSON mode support
    - Context cache support
    """

    PROVIDER_NAME = "DeepSeek"
    ENV_KEY_NAME = "DEEPSEEK_API_KEY"

    MODEL_MAP = {
        "deepseek-v4-pro": "deepseek-v4-pro",
    }

    def __init__(
        self,
        model_id: str,
        api_key: str | None = None,
        api_base: str | None = None,
    ) -> None:
        super().__init__(
            model_id,
            api_key or settings.deepseek_api_key,
            api_base or settings.deepseek_api_base,
        )

    def get_capabilities(self) -> ModelCapability:
        from core.config import MODEL_CONFIGS

        cfg = MODEL_CONFIGS.get(self.model_id, {})
        return ModelCapability(
            provider="deepseek",
            model_id=self.model_id,
            context_window=cfg.context_window if hasattr(cfg, "context_window") else 1_000_000,
            max_output_tokens=cfg.max_output_tokens if hasattr(cfg, "max_output_tokens") else 8192,
            supports_vision=cfg.supports_vision if hasattr(cfg, "supports_vision") else False,
            supports_json_mode=True,
            supports_thinking=True,
            supports_context_cache=True,
        )

    def _build_request_body(
        self,
        messages: list[MessageBlock],
        system_prompt: str | None,
        tools: list[ToolDefinition] | None,
        enable_thinking: bool,
        json_mode: bool,
    ) -> dict[str, Any]:
        """Build DeepSeek API request body (DeepSeek is non-vision)."""
        messages = sanitize_model_messages(messages)
        body: dict[str, Any] = {
            "model": self.provider_model,
            "messages": self._build_api_messages(
                messages, system_prompt, enable_thinking, vision=False
            ),
            "stream": True,
            # Product requirement: DeepSeek always thinks at max effort.
            "thinking": {"type": "enabled", "reasoning_effort": "max"},
        }

        tool_defs = self._tool_defs_body(tools)
        if tool_defs:
            body["tools"] = tool_defs

        if json_mode:
            body["response_format"] = {"type": "json_object"}

        return body


# ---------------------------------------------------------------------------
# Kimi Adapter
# ---------------------------------------------------------------------------


class KimiAdapter(ModelAdapter):
    """Adapter for Kimi / Moonshot API (kimi-k2.7-code).

    kimi-k2.7-code specifics (per Moonshot docs):
    - Thinking is always on and cannot be disabled; there is NO reasoning_effort
      field (sending one 400s). "Max thinking" = the model itself + generous
      output budget. thinking.keep="all" locks Preserved Thinking on.
    - reasoning_content MUST be carried back on assistant tool-call turns (handled
      in the shared _build_api_messages), or the API returns 400.
    - temperature / top_p / n / penalties are FIXED — we never send them.
    - tool arguments already stream incrementally (standard OpenAI deltas).
    """

    PROVIDER_NAME = "Kimi"
    ENV_KEY_NAME = "KIMI_API_KEY"

    MODEL_MAP = {
        # Moonshot ships K2.7 only as the code variant (no plain "kimi-k2.7").
        "kimi-k2-7": "kimi-k2.7-code",
    }

    def __init__(
        self,
        model_id: str,
        api_key: str | None = None,
        api_base: str | None = None,
    ) -> None:
        super().__init__(
            model_id,
            api_key or settings.kimi_api_key,
            api_base or settings.kimi_api_base,
        )

    def get_capabilities(self) -> ModelCapability:
        from core.config import MODEL_CONFIGS

        cfg = MODEL_CONFIGS.get(self.model_id, {})
        return ModelCapability(
            provider="kimi",
            model_id=self.model_id,
            context_window=cfg.context_window if hasattr(cfg, "context_window") else 256_000,
            max_output_tokens=cfg.max_output_tokens if hasattr(cfg, "max_output_tokens") else 8192,
            supports_vision=cfg.supports_vision if hasattr(cfg, "supports_vision") else True,
            supports_json_mode=True,
            supports_thinking=True,
            supports_context_cache=True,
        )

    def _build_request_body(
        self,
        messages: list[MessageBlock],
        system_prompt: str | None,
        tools: list[ToolDefinition] | None,
        enable_thinking: bool,
        json_mode: bool,
    ) -> dict[str, Any]:
        """Build Kimi API request body."""
        messages = sanitize_model_messages(messages)
        body: dict[str, Any] = {
            "model": self.provider_model,
            "messages": self._build_api_messages(
                messages, system_prompt, enable_thinking, vision=True
            ),
            "stream": True,
            # keep="all" = Preserved Thinking. NO reasoning_effort (Kimi has none).
            "thinking": {"type": "enabled", "keep": "all"},
        }

        tool_defs = self._tool_defs_body(tools)
        if tool_defs:
            body["tools"] = tool_defs

        if json_mode:
            body["response_format"] = {"type": "json_object"}

        return body


# ---------------------------------------------------------------------------
# GLM Adapter (Zhipu AI / BigModel)
# ---------------------------------------------------------------------------

class GLMAdapter(ModelAdapter):
    """Adapter for Zhipu AI GLM API (glm-5.2).

    glm-5.2 specifics (per bigmodel.cn docs):
    - reasoning_effort is a TOP-LEVEL param (glm-5.2 only); "max" is max effort.
    - thinking.clear_thinking=false = Preserved Thinking (prior reasoning_content
      is kept in context and must be replayed verbatim — handled in the shared
      message builder).
    - tool_stream=true streams tool-call arguments incrementally (needed on top
      of stream=true; without it arguments arrive only in the final chunk).
    - tool_choice supports only "auto" (never forced) — we leave it unset.
    """

    PROVIDER_NAME = "GLM"
    ENV_KEY_NAME = "GLM_API_KEY"

    MODEL_MAP = {
        "glm-5.2": "glm-5.2",
    }

    def __init__(
        self,
        model_id: str,
        api_key: str | None = None,
        api_base: str | None = None,
    ) -> None:
        super().__init__(
            model_id,
            api_key or settings.glm_api_key,
            api_base or settings.glm_api_base,
        )

    def get_capabilities(self) -> ModelCapability:
        from core.config import MODEL_CONFIGS

        cfg = MODEL_CONFIGS.get(self.model_id, {})
        return ModelCapability(
            provider="glm",
            model_id=self.model_id,
            context_window=cfg.context_window if hasattr(cfg, "context_window") else 256_000,
            max_output_tokens=cfg.max_output_tokens if hasattr(cfg, "max_output_tokens") else 8192,
            supports_vision=cfg.supports_vision if hasattr(cfg, "supports_vision") else True,
            supports_json_mode=True,
            supports_thinking=True,
            supports_context_cache=True,
        )

    def _build_request_body(
        self,
        messages: list[MessageBlock],
        system_prompt: str | None,
        tools: list[ToolDefinition] | None,
        enable_thinking: bool,
        json_mode: bool,
    ) -> dict[str, Any]:
        """Build GLM API request body."""
        messages = sanitize_model_messages(messages)
        body: dict[str, Any] = {
            "model": self.provider_model,
            "messages": self._build_api_messages(
                messages, system_prompt, enable_thinking, vision=True
            ),
            "stream": True,
            # clear_thinking=false → Preserved/Interleaved Thinking across turns.
            "thinking": {"type": "enabled", "clear_thinking": False},
            # reasoning_effort is top-level on glm-5.2; "max" locks maximum effort.
            "reasoning_effort": "max",
        }

        tool_defs = self._tool_defs_body(tools)
        if tool_defs:
            body["tools"] = tool_defs
            # Stream tool-call argument fragments incrementally (glm-5.x feature).
            body["tool_stream"] = True

        if json_mode:
            body["response_format"] = {"type": "json_object"}

        return body


# ---------------------------------------------------------------------------
# Model Adapter Factory
# ---------------------------------------------------------------------------


class ModelAdapterFactory:
    """Factory for creating model adapters."""

    _adapters: dict[str, type[ModelAdapter]] = {
        "deepseek-v4-pro": DeepSeekAdapter,
        "kimi-k2-7": KimiAdapter,
        "glm-5.2": GLMAdapter,
    }

    @classmethod
    def create(
        cls,
        model_id: str,
        api_key: str | None = None,
        api_base: str | None = None,
    ) -> ModelAdapter:
        """Create a model adapter for the given model ID.

        Args:
            model_id: Model identifier (e.g., 'deepseek-v4-pro').
            api_key: Optional API key override.

        Returns:
            Configured ModelAdapter instance.

        Raises:
            ValueError: If model_id is not supported.
        """
        adapter_class = cls._adapters.get(model_id)
        if adapter_class is None:
            raise ValueError(
                f"Unsupported model: {model_id}. "
                f"Available: {list(cls._adapters.keys())}"
            )
        return adapter_class(model_id=model_id, api_key=api_key, api_base=api_base)

    @classmethod
    def register(
        cls, model_id: str, adapter_class: type[ModelAdapter]
    ) -> None:
        """Register a new adapter class for a model ID."""
        cls._adapters[model_id] = adapter_class

    @classmethod
    def list_models(cls) -> list[str]:
        """List all supported model IDs."""
        return list(cls._adapters.keys())
