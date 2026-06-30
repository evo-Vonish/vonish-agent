"""Model Adapter layer for the Agent system.

Provides a unified interface for different LLM providers:
- DeepSeek (V4-Pro, V4-Flash)
- Kimi (K2.7, K2.6, K2.5)

Implements abstract ModelAdapter with stream_chat() interface.
"""

from __future__ import annotations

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


class StreamChunk(TypedDict):
    """A chunk from the model's streaming response."""

    type: Literal[
        "thinking_delta",
        "text_delta",
        "tool_call",
        "usage",
        "done",
    ]
    content: str | dict[str, Any] | None
    usage: TokenUsage | None
    # Accumulated tool calls (non-streaming, assembled)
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

    All model providers must implement this interface.
    """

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

    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create an HTTP client."""
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(120.0, connect=10.0),
                trust_env=False,
            )
        return self._client

    @abstractmethod
    async def stream_chat(
        self,
        messages: list[MessageBlock],
        system_prompt: str | None = None,
        tools: list[ToolDefinition] | None = None,
        enable_thinking: bool = True,
        json_mode: bool = False,
    ) -> AsyncGenerator[StreamChunk, None]:
        """Stream chat completion from the model.

        Args:
            messages: List of message blocks (conversation history).
            system_prompt: Optional system prompt override.
            tools: Optional tool definitions for function calling.
            enable_thinking: Whether to enable thinking/reasoning.
            json_mode: Whether to force JSON output.

        Yields:
            StreamChunk objects containing deltas or final usage.
        """
        ...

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

    @abstractmethod
    def _parse_stream_line(self, line: str) -> StreamChunk | None:
        """Parse a single SSE line from the model's stream."""
        ...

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


# ---------------------------------------------------------------------------
# DeepSeek Adapter
# ---------------------------------------------------------------------------


class DeepSeekAdapter(ModelAdapter):
    """Adapter for DeepSeek API (V4-Pro, V4-Flash).

    Features:
    - extra_body thinking parameter
    - reasoning_content / content split
    - JSON mode support
    - Context cache support
    """

    MODEL_MAP = {
        "deepseek-v4-pro": "deepseek-v4-pro",
        "deepseek-v4-flash": "deepseek-v4-flash",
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

    @property
    def provider_model(self) -> str:
        return self.MODEL_MAP.get(self.model_id, self.model_id)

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
        """Build DeepSeek API request body."""
        messages = sanitize_model_messages(messages)
        # Convert messages to DeepSeek format
        api_messages: list[dict[str, Any]] = []

        # Add system prompt
        if system_prompt:
            api_messages.append({"role": "system", "content": system_prompt})

        for msg in messages:
            api_msg: dict[str, Any] = {"role": msg.role}

            if msg.content is not None:
                if isinstance(msg.content, str):
                    api_msg["content"] = msg.content
                elif isinstance(msg.content, list):
                    # DeepSeek is non-vision: image markers degrade to text and
                    # the list collapses back to a string. Lists with no image
                    # markers keep the prior json.dumps behavior to avoid any
                    # change for existing non-image multimodal payloads.
                    if any(is_image_block(b) for b in msg.content):
                        api_msg["content"] = self._process_content_blocks(msg.content)
                    else:
                        api_msg["content"] = json.dumps(msg.content)
                else:
                    api_msg["content"] = json.dumps(msg.content)

            if msg.tool_calls:
                api_msg["tool_calls"] = msg.tool_calls
            if msg.role == "assistant" and msg.tool_calls and "content" not in api_msg:
                # Some thinking-enabled providers reject assistant tool-call
                # history unless both content and reasoning_content are present.
                api_msg["content"] = ""
            if msg.role == "assistant" and msg.tool_calls:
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

        body: dict[str, Any] = {
            "model": self.provider_model,
            "messages": api_messages,
            "stream": True,
        }

        # Product requirement: DeepSeek always uses thinking at max effort.
        body["thinking"] = {
            "type": "enabled",
            "reasoning_effort": "max",
        }

        # Tool definitions
        if tools:
            body["tools"] = [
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

        # JSON mode
        if json_mode:
            body["response_format"] = {"type": "json_object"}

        return body

    def _parse_stream_line(self, line: str) -> StreamChunk | None:
        """Parse a DeepSeek SSE stream line.

        Handles:
        - Thinking delta (reasoning_content)
        - Text delta (content)
        - Tool call delta (incremental, accumulated into self._tool_call_acc)
        - Usage (final chunk)
        - Done marker ([DONE] or finish_reason)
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
                return StreamChunk(
                    type="usage",
                    content=None,
                    usage=TokenUsage(
                        input_tokens=usage_data.get("prompt_tokens", 0),
                        output_tokens=usage_data.get("completion_tokens", 0),
                        cached_tokens=usage_data.get("prompt_cache_hit_tokens", 0),
                    ),
                )
            return None

        delta = choices[0].get("delta", {})
        finish_reason = choices[0].get("finish_reason")

        # reasoning_content
        if delta.get("reasoning_content"):
            return StreamChunk(
                type="thinking_delta",
                content=delta["reasoning_content"],
                usage=None,
            )

        # text content
        if delta.get("content"):
            return StreamChunk(
                type="text_delta",
                content=delta["content"],
                usage=None,
            )

        # tool calls — accumulate by index for incremental streaming
        raw_tool_calls = delta.get("tool_calls")
        if raw_tool_calls:
            self._accumulate_tool_calls(raw_tool_calls)

        # If finish_reason is "tool_calls", emit assembled tool_calls as final chunk
        if finish_reason == "tool_calls":
            assembled = self._flush_tool_calls()
            if assembled:
                return StreamChunk(
                    type="done",
                    content=None,
                    usage=None,
                    tool_calls=assembled,
                )

        return None

    # ------------------------------------------------------------------
    # Tool Call Accumulator (for streaming incremental tool_calls)
    # ------------------------------------------------------------------

    def _accumulate_tool_calls(self, raw_tool_calls: list[dict]) -> None:
        """Accumulate incremental streaming tool_calls by index."""
        if not hasattr(self, "_tool_call_acc"):
            self._tool_call_acc: dict[int, dict] = {}
        for tc in raw_tool_calls:
            idx = tc.get("index", 0)
            if idx not in self._tool_call_acc:
                self._tool_call_acc[idx] = {
                    "id": tc.get("id", ""),
                    "type": "function",
                    "function": {"name": "", "arguments": ""},
                }
            acc = self._tool_call_acc[idx]
            if "id" in tc and tc["id"]:
                acc["id"] = tc["id"]
            fn = tc.get("function", {})
            if "name" in fn and fn["name"]:
                acc["function"]["name"] = fn["name"]
            if "arguments" in fn:
                acc["function"]["arguments"] += fn["arguments"]

    def _flush_tool_calls(self) -> list[dict] | None:
        """Return assembled tool_calls and reset accumulator."""
        if not hasattr(self, "_tool_call_acc") or not self._tool_call_acc:
            return None
        result = sorted(
            [
                {
                    "id": v["id"],
                    "type": v["type"],
                    "function": {
                        "name": v["function"]["name"],
                        "arguments": v["function"]["arguments"],
                    },
                }
                for v in self._tool_call_acc.values()
            ],
            key=lambda x: x["id"],
        )
        self._tool_call_acc = {}
        return result if result else None

    async def stream_chat(
        self,
        messages: list[MessageBlock],
        system_prompt: str | None = None,
        tools: list[ToolDefinition] | None = None,
        enable_thinking: bool = True,
        json_mode: bool = False,
    ) -> AsyncGenerator[StreamChunk, None]:
        """Stream chat completion from DeepSeek API.

        Emits StreamChunks with:
        - thinking_delta: reasoning tokens
        - text_delta: normal content tokens
        - usage: token usage stats
        - done: stream ended; may carry tool_calls field if model called tools
        """
        if not self.api_key:
            yield StreamChunk(
                type="done",
                content={"error": "DEEPSEEK_API_KEY is not configured."},
                usage=None,
            )
            return

        # Reset tool call accumulator for this stream
        self._tool_call_acc = {}

        body = self._build_request_body(
            messages, system_prompt, tools, enable_thinking, json_mode
        )
        client = await self._get_client()

        logger.debug(
            "DeepSeek stream_chat request",
            extra={
                "model": self.model_id,
                "message_count": len(messages),
                "has_tools": bool(tools),
            },
        )

        try:
            async with client.stream(
                "POST",
                f"{self.api_base}/chat/completions",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json=body,
            ) as response:
                if response.status_code >= 400:
                    yield await self._provider_http_error("DeepSeek", response)
                    return

                async for raw_line in response.aiter_lines():
                    if not raw_line.strip():
                        continue

                    chunk = self._parse_stream_line(raw_line)
                    if chunk:
                        yield chunk

        except httpx.HTTPStatusError as e:
            logger.error(
                "DeepSeek API HTTP error",
                extra={"status": e.response.status_code, "detail": str(e)},
            )
            yield StreamChunk(
                type="done",
                content={"error": f"HTTP {e.response.status_code}: {str(e)}"},
                usage=None,
            )
        except Exception as e:
            logger.error("DeepSeek API error", extra={"error": str(e)})
            yield StreamChunk(
                type="done",
                content={"error": str(e)},
                usage=None,
            )


# ---------------------------------------------------------------------------
# Kimi Adapter
# ---------------------------------------------------------------------------


class KimiAdapter(ModelAdapter):
    """Adapter for Kimi/Moonshot API (K2.7, K2.6, K2.5).

    Features:
    - reasoning_content handling
    - Image base64 injection for vision
    - JSON mode support
    - Context cache support (automatic)
    """

    MODEL_MAP = {
        # Moonshot has no plain "kimi-k2.7"; K2.7 ships only as the code variant.
        # (k2.6 / k2.5 exist as-is.) VonishAgent is a coding agent, so this fits.
        "kimi-k2-7": "kimi-k2.7-code",
        "kimi-k2-6": "kimi-k2.6",
        "kimi-k2-5": "kimi-k2.5",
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

    @property
    def provider_model(self) -> str:
        return self.MODEL_MAP.get(self.model_id, self.model_id)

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
        api_messages: list[dict[str, Any]] = []

        # Add system prompt
        if system_prompt:
            api_messages.append({"role": "system", "content": system_prompt})

        for msg in messages:
            api_msg: dict[str, Any] = {"role": msg.role}

            if msg.content is not None:
                if isinstance(msg.content, (str, list)):
                    # Vision-capable path. _process_content_for_vision is a no-op
                    # for plain strings and for lists without image markers, so
                    # only true image content materializes image_url blocks.
                    api_msg["content"] = self._process_content_for_vision(msg.content)
                else:
                    api_msg["content"] = msg.content

            if msg.tool_calls:
                api_msg["tool_calls"] = msg.tool_calls
            if msg.role == "assistant" and msg.tool_calls and "content" not in api_msg:
                api_msg["content"] = ""
            if msg.role == "assistant" and msg.tool_calls:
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

        body: dict[str, Any] = {
            "model": self.provider_model,
            "messages": api_messages,
            "stream": True,
            "thinking": {"type": "enabled"},
        }

        # Tool definitions
        if tools:
            body["tools"] = [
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

        # JSON mode
        if json_mode:
            body["response_format"] = {"type": "json_object"}

        return body

    def _parse_stream_line(self, line: str) -> StreamChunk | None:
        """Parse a Kimi SSE stream line.

        Handles:
        - Thinking delta (reasoning_content)
        - Text delta (content)
        - Tool call delta (incremental, accumulated)
        - Usage (final chunk)
        - Done marker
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
                return StreamChunk(
                    type="usage",
                    content=None,
                    usage=TokenUsage(
                        input_tokens=usage_data.get("prompt_tokens", 0),
                        output_tokens=usage_data.get("completion_tokens", 0),
                        cached_tokens=usage_data.get("cached_tokens", 0),
                    ),
                )
            return None

        delta = choices[0].get("delta", {})
        finish_reason = choices[0].get("finish_reason")

        if delta.get("reasoning_content"):
            return StreamChunk(
                type="thinking_delta",
                content=delta["reasoning_content"],
                usage=None,
            )

        if delta.get("content"):
            return StreamChunk(
                type="text_delta",
                content=delta["content"],
                usage=None,
            )

        raw_tool_calls = delta.get("tool_calls")
        if raw_tool_calls:
            self._accumulate_tool_calls(raw_tool_calls)

        if finish_reason == "tool_calls":
            assembled = self._flush_tool_calls()
            if assembled:
                return StreamChunk(
                    type="done",
                    content=None,
                    usage=None,
                    tool_calls=assembled,
                )

        return None

    def _accumulate_tool_calls(self, raw_tool_calls: list[dict]) -> None:
        """Accumulate incremental streaming tool_calls by index."""
        if not hasattr(self, "_tool_call_acc"):
            self._tool_call_acc: dict[int, dict] = {}
        for tc in raw_tool_calls:
            idx = tc.get("index", 0)
            if idx not in self._tool_call_acc:
                self._tool_call_acc[idx] = {
                    "id": tc.get("id", ""),
                    "type": "function",
                    "function": {"name": "", "arguments": ""},
                }
            acc = self._tool_call_acc[idx]
            if "id" in tc and tc["id"]:
                acc["id"] = tc["id"]
            fn = tc.get("function", {})
            if "name" in fn and fn["name"]:
                acc["function"]["name"] = fn["name"]
            if "arguments" in fn:
                acc["function"]["arguments"] += fn["arguments"]

    def _flush_tool_calls(self) -> list[dict] | None:
        """Return assembled tool_calls and reset accumulator."""
        if not hasattr(self, "_tool_call_acc") or not self._tool_call_acc:
            return None
        result = sorted(
            [
                {
                    "id": v["id"],
                    "type": v["type"],
                    "function": {
                        "name": v["function"]["name"],
                        "arguments": v["function"]["arguments"],
                    },
                }
                for v in self._tool_call_acc.values()
            ],
            key=lambda x: x["id"],
        )
        self._tool_call_acc = {}
        return result if result else None

    async def stream_chat(
        self,
        messages: list[MessageBlock],
        system_prompt: str | None = None,
        tools: list[ToolDefinition] | None = None,
        enable_thinking: bool = True,
        json_mode: bool = False,
    ) -> AsyncGenerator[StreamChunk, None]:
        """Stream chat completion from Kimi API."""
        if not self.api_key:
            yield StreamChunk(
                type="done",
                content={"error": "KIMI_API_KEY is not configured."},
                usage=None,
            )
            return

        # Reset tool call accumulator
        self._tool_call_acc = {}

        body = self._build_request_body(
            messages, system_prompt, tools, enable_thinking, json_mode
        )
        client = await self._get_client()

        logger.debug(
            "Kimi stream_chat request",
            extra={"model": self.model_id, "message_count": len(messages)},
        )

        try:
            async with client.stream(
                "POST",
                f"{self.api_base}/chat/completions",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json=body,
            ) as response:
                if response.status_code >= 400:
                    yield await self._provider_http_error("Kimi", response)
                    return

                async for raw_line in response.aiter_lines():
                    if not raw_line.strip():
                        continue

                    chunk = self._parse_stream_line(raw_line)
                    if chunk:
                        yield chunk

        except httpx.HTTPStatusError as e:
            logger.error(
                "Kimi API HTTP error",
                extra={"status": e.response.status_code, "detail": str(e)},
            )
            yield StreamChunk(
                type="done",
                content={"error": f"HTTP {e.response.status_code}: {str(e)}"},
                usage=None,
            )
        except Exception as e:
            logger.error("Kimi API error", extra={"error": str(e)})
            yield StreamChunk(
                type="done",
                content={"error": str(e)},
                usage=None,
            )


# ---------------------------------------------------------------------------
# Model Adapter Factory
# ---------------------------------------------------------------------------


class ModelAdapterFactory:
    """Factory for creating model adapters."""

    _adapters: dict[str, type[ModelAdapter]] = {
        "deepseek-v4-pro": DeepSeekAdapter,
        "deepseek-v4-flash": DeepSeekAdapter,
        "kimi-k2-7": KimiAdapter,
        "kimi-k2-6": KimiAdapter,
        "kimi-k2-5": KimiAdapter,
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
