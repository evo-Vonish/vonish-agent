"""SSE Streaming Chat API routes.

Provides:
- POST /api/chat/{conversation_id}/stream - SSE streaming chat
- POST /api/chat/{conversation_id}/stop - Interrupt generation
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from typing import Any, AsyncGenerator
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from agent.agent_loop import AgentLoop, AgentLoopConfig
from core.auth import User, get_current_user
from core.authz import get_owned_conversation, require_workspace_access
from core.config import DEFAULT_HELPER_MODEL_ID, MODEL_CONFIGS, canonical_model_id, settings
from core.logging import get_logger
from core.streaming import SSEStream, sse_event
from db.session import get_db
from services.ai_settings_service import resolve_model_config

logger = get_logger(__name__)

router = APIRouter(prefix="/api")


def _allow_dev_test_conversation() -> bool:
    """Local-only bypass for conversation_id == 'test'. Never in cloud/auth mode."""
    return not settings.auth_required and not settings.is_cloud


async def _require_chat_conversation(
    db: AsyncSession,
    user: User,
    conversation_id: str,
) -> Any | None:
    if conversation_id == "test":
        if not _allow_dev_test_conversation():
            raise HTTPException(status_code=404, detail="Conversation not found")
        return None
    return await get_owned_conversation(db, user, conversation_id)

# Fire-and-forget background tasks (e.g. best-effort git checkpoints). Keep strong refs
# so they are not garbage-collected mid-flight.
_bg_tasks: set = set()


def _track_bg_task(task) -> None:
    _bg_tasks.add(task)
    task.add_done_callback(_bg_tasks.discard)


class LiveChatRun:
    """A backend-owned chat run that survives frontend disconnects.

    The AgentLoop continues in a background task. Browser tabs only subscribe to
    this event feed, so refreshing/closing the frontend no longer cancels the
    workflow or loses the final persisted assistant message.
    """

    def __init__(
        self,
        conversation_id: str,
        model: str,
        *,
        max_history_events: int = 20_000,
        max_history_bytes: int = 8 * 1024 * 1024,
        subscriber_queue_size: int = 512,
    ) -> None:
        self.conversation_id = conversation_id
        self.model = model
        self.status = "running"
        self.started_at = time.time()
        self.ended_at: float | None = None
        self.error: str | None = None
        self.history: deque[tuple[int, str, int]] = deque()
        self.max_history_events = max(100, int(max_history_events))
        self.max_history_bytes = max(256 * 1024, int(max_history_bytes))
        self.subscriber_queue_size = max(32, int(subscriber_queue_size))
        self.history_bytes = 0
        self.event_count = 0
        self.subscribers: set[asyncio.Queue[str | None]] = set()
        self.task: asyncio.Task | None = None
        self._lock = asyncio.Lock()

    @property
    def running(self) -> bool:
        return self.status == "running" and bool(self.task and not self.task.done())

    @staticmethod
    def _with_event_id(event_str: str, seq: int) -> str:
        """Attach an absolute replay cursor without changing event payloads."""

        return f"id: {seq}\n{event_str}"

    def _trim_history(self) -> None:
        while self.history and (
            len(self.history) > self.max_history_events
            or self.history_bytes > self.max_history_bytes
        ):
            _, _, size = self.history.popleft()
            self.history_bytes = max(0, self.history_bytes - size)

    async def publish(self, event_str: str) -> None:
        encoded_size = len(event_str.encode("utf-8", errors="replace"))
        async with self._lock:
            self.event_count += 1
            framed_event = self._with_event_id(event_str, self.event_count)
            self.history.append((self.event_count, framed_event, encoded_size))
            self.history_bytes += encoded_size
            self._trim_history()
            subscribers = list(self.subscribers)
        for queue in subscribers:
            try:
                queue.put_nowait(framed_event)
            except asyncio.QueueFull:
                # A disconnected or throttled browser must never backpressure
                # the Agent loop. Drop this subscriber; its next connection can
                # replay from the last absolute SSE cursor.
                async with self._lock:
                    self.subscribers.discard(queue)
                while not queue.empty():
                    try:
                        queue.get_nowait()
                    except asyncio.QueueEmpty:
                        break
                queue.put_nowait(None)

    async def close(self, status: str = "completed", error: str | None = None) -> None:
        async with self._lock:
            self.status = status
            self.error = error
            self.ended_at = time.time()
            subscribers = list(self.subscribers)
            self.subscribers.clear()
        for queue in subscribers:
            try:
                queue.put_nowait(None)
            except asyncio.QueueFull:
                while not queue.empty():
                    try:
                        queue.get_nowait()
                    except asyncio.QueueEmpty:
                        break
                queue.put_nowait(None)

    async def stream(self, after: int = 0) -> AsyncGenerator[str, None]:
        queue: asyncio.Queue[str | None] = asyncio.Queue(
            maxsize=self.subscriber_queue_size
        )
        cursor = max(0, int(after))
        async with self._lock:
            replay_floor = self.history[0][0] if self.history else self.event_count + 1
            replay = [event for seq, event, _ in self.history if seq > cursor]
            should_subscribe = self.running
            if should_subscribe:
                # Snapshot and subscription are protected by the same lock as
                # publish(), so an event cannot land in the gap between them.
                self.subscribers.add(queue)

        if cursor < replay_floor - 1:
            yield self._with_event_id(
                sse_event(
                    "runtime_status",
                    {
                        "conversation_id": self.conversation_id,
                        "running": should_subscribe,
                        "status": self.status,
                        "replay_gap": True,
                        "requested_after": cursor,
                        "replay_available_from": replay_floor,
                        "live_event_count": self.event_count,
                    },
                ),
                max(0, replay_floor - 1),
            )
        for event in replay:
            yield event
        if not should_subscribe:
            return
        try:
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                if event is None:
                    break
                yield event
        finally:
            self.subscribers.discard(queue)

    def summary(self) -> dict[str, Any]:
        replay_floor = self.history[0][0] if self.history else self.event_count + 1
        return {
            "conversation_id": self.conversation_id,
            "model": self.model,
            "running": self.running,
            "status": self.status,
            "event_count": self.event_count,
            "history_event_count": len(self.history),
            "history_bytes": self.history_bytes,
            "replay_available_from": replay_floor,
            "subscriber_count": len(self.subscribers),
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "error": self.error,
        }


_chat_runs: dict[str, LiveChatRun] = {}


def _running_chat_run(conversation_id: str) -> LiveChatRun | None:
    run = _chat_runs.get(conversation_id)
    if run and run.running:
        return run
    return None


async def _cleanup_chat_run_later(conversation_id: str, delay_seconds: float = 300.0) -> None:
    await asyncio.sleep(delay_seconds)
    run = _chat_runs.get(conversation_id)
    if run and not run.running:
        _chat_runs.pop(conversation_id, None)


# ---------------------------------------------------------------------------
# Request/Response Models
# ---------------------------------------------------------------------------


class ChatStreamRequest(BaseModel):
    """Request body for streaming chat."""

    message: str = Field(default="", description="User message text")
    model: str = Field(default="deepseek-v4-pro", description="Model to use")

    @field_validator("model", mode="before")
    @classmethod
    def normalize_retired_model_id(cls, value: Any) -> str:
        return canonical_model_id(str(value or "deepseek-v4-pro"))
    context_profile: str = Field(default="balanced", description="Context profile to use")
    enable_thinking: bool = Field(default=True, description="Enable thinking/reasoning")
    internal_continue: bool = Field(
        default=False,
        description="Run a hidden recovery turn without storing a user message.",
    )
    workspace_id: str | None = Field(default=None, description="Selected workspace/project id")
    permission_mode: str = Field(default="full_access", description="default / auto_review / full_access")
    directory_access_mode: str = Field(default="request_external", description="locked_workspace / request_external")
    chat_mode: str = Field(
        default="chat",
        description="UI surface the turn was sent from: 'chat' (result-first) / 'build' (make-something) / 'design' (design workspace). Legacy 'work'/'code' normalize to 'build'.",
    )
    resources: list[dict[str, Any]] = Field(
        default_factory=list, description="Attached resource references"
    )
    references: list[dict[str, Any]] = Field(
        default_factory=list, description="User-selected workbench references"
    )
    modes: list[str] = Field(
        default_factory=list, description="One-shot capability cards attached to this turn (e.g. research, deck)"
    )
    design_context: dict[str, Any] | None = Field(
        default=None,
        description="Design-surface workspace snapshot: {pages, active_page_id, active, events}. Rendered into the message-tail note on design turns only.",
    )


class StopRequest(BaseModel):
    """Request body for stopping generation."""

    reason: str = Field(default="user_request", description="Stop reason")


class ThinkingSummaryRequest(BaseModel):
    """Request body for summarizing a thinking block."""

    content: str = Field(..., description="Thinking content to summarize", min_length=1)
    model: str = Field(default="deepseek-v4-pro", description="Model to use")


# Chat SURFACE modes (distinct from the tool-pack modes above). The frontend
# sends one of these; legacy persisted turns may still send 'work'/'code'.
_VALID_CHAT_MODES = {"chat", "build", "design"}


def _normalize_chat_mode(value: Any) -> str:
    """Coerce an incoming chat SURFACE mode to a known surface.

    Legacy 'work'/'code' fold into 'build'; anything unknown also falls back to
    'build' (never crash, never drop the turn). 'chat' and 'design' pass through.
    """
    v = str(value or "").strip().lower()
    if v in _VALID_CHAT_MODES:
        return v
    return "build"


def _format_modes(modes: list[str]) -> str:
    """Render one-shot capability cards as a cache-safe tail system note."""
    from agent.mode_registry import MODES

    valid = [m for m in modes if m in MODES]
    if not valid:
        return ""
    entries = ", ".join(f"{m} ({MODES[m].title})" for m in valid)
    return (
        f"[本轮能力卡片 / Turn capability cards: {entries}]\n"
        "The user attached these capability cards to this turn. They are hints, not preloaded context. "
        f"Call load_mode with modes={[m for m in valid]!r} before using the associated gated tools, then continue the user's task. "
        "Do not call load_mode again for a mode already loaded during this run, and do not use every card mechanically when it is irrelevant."
    )


# Design-surface workspace tail-note rendering. The two section labels below are
# LOAD-BEARING: DESIGN_MODE_RULES in prompt_blocks.py references them verbatim, so
# they must stay byte-for-byte identical.
_DESIGN_PAGES_CAP = 30
_DESIGN_EVENTS_CAP = 10
_DESIGN_EVENT_MAX_CHARS = 300


def _design_float(value: Any) -> float:
    """Coerce a size-ish value to float, defaulting to 0.0 (never raises)."""
    if isinstance(value, bool):
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _design_rel_time(value: Any) -> str | None:
    """Render an ms-epoch timestamp as a relative Chinese time, or None if invalid.

    刚刚 (<1min) / N分钟前 / N小时前 / N天前. Bools, non-numbers and
    non-positive values are treated as missing → None (fragment omitted).
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value <= 0:
        return None
    # Millisecond epoch values lose a few sub-microseconds when converted to a
    # float. Keep exact minute/hour/day boundaries in the expected bucket.
    delta = time.time() - value / 1000.0 + 0.001
    if delta < 0:
        delta = 0.0
    if delta < 60:
        return "刚刚"
    if delta < 3600:
        return f"{int(delta // 60)}分钟前"
    if delta < 86400:
        return f"{int(delta // 3600)}小时前"
    return f"{int(delta // 86400)}天前"


def _design_revision(value: Any) -> int | None:
    """Coerce a page/active revision to a non-negative int, or None if invalid.

    Bools, non-numbers, non-integral floats and negatives are all treated as
    missing → None (the '修订 N' fragment is then omitted). Never raises.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float) and value.is_integer() and value >= 0:
        return int(value)
    return None


_DESIGN_SELECTION_TEXT_CAP = 80


def _design_active_block(active: Any) -> str | None:
    """Render the ActiveWorkspaceContext lines, or None for missing/malformed input.

    Shape (the caller prefixes the blank line when appending):
      当前主工作位置：页面「<title>」(id=<page_id>[, 修订 N])[ · 视图: <mode>]
      当前选中元素：<tag>[ [data-design-id=<id>]] · <dom_path> · 文本 "<text截80>"   (only when selection present)
      工作规则：除非用户明确要求跨页面对比、迁移或合并，所有修改默认只针对当前主工作位置的页面。

    A malformed active (non-dict, or missing/empty page_id) yields None so the
    whole block is skipped — never raises.
    """
    if not isinstance(active, dict):
        return None
    page_id = active.get("page_id")
    if page_id in (None, ""):
        return None

    title = str(active.get("title") or "")
    loc_segs = [f"id={page_id}"]
    revision = _design_revision(active.get("revision"))
    if revision is not None:
        loc_segs.append(f"修订 {revision}")
    loc_line = f"当前主工作位置：页面「{title}」(" + ", ".join(loc_segs) + ")"
    design_mode = active.get("design_mode")
    if isinstance(design_mode, str) and design_mode.strip():
        loc_line += f" · 视图: {design_mode.strip()}"

    lines: list[str] = [loc_line]

    selection = active.get("selection")
    if isinstance(selection, dict):
        tag = str(selection.get("tag") or "")
        dom_path = str(selection.get("dom_path") or "")
        text = str(selection.get("text") or "")
        design_id = selection.get("design_id")
        head = tag
        if design_id not in (None, ""):
            head = f"{tag} [data-design-id={design_id}]"
        lines.append(
            f'当前选中元素：{head} · {dom_path} · 文本 "{text[:_DESIGN_SELECTION_TEXT_CAP]}"'
        )

    lines.append(
        "工作规则：除非用户明确要求跨页面对比、迁移或合并，所有修改默认只针对当前主工作位置的页面。"
    )
    return "\n".join(lines)


def _design_context_note(ctx: dict | None) -> str | None:
    """Render the design-workspace snapshot into an ephemeral tail system note.

    Returns None for missing/empty/malformed input (never raises). Shape matches
    the shared contract: a [Design 工作区状态] page inventory plus an optional
    [工作区事件] section. Both labels are load-bearing (see the module comment).
    """
    if not isinstance(ctx, dict):
        return None

    raw_pages = ctx.get("pages")
    pages = (
        [p for p in raw_pages if isinstance(p, dict) and p.get("id") and p.get("title")]
        if isinstance(raw_pages, list)
        else []
    )

    active_raw = ctx.get("active_page_id")
    active_id = str(active_raw) if active_raw not in (None, "") else None

    # Active page sorts first (and only it gets the ▶ marker); others keep order.
    ordered = list(pages)
    if active_id is not None:
        for idx, page in enumerate(ordered):
            if str(page.get("id")) == active_id:
                ordered.insert(0, ordered.pop(idx))
                break

    total = len(ordered)
    shown = ordered[:_DESIGN_PAGES_CAP]

    raw_events = ctx.get("events")
    events: list[str] = []
    if isinstance(raw_events, list):
        for evt in raw_events:
            if isinstance(evt, str) and evt.strip():
                events.append(evt[:_DESIGN_EVENT_MAX_CHARS])
                if len(events) >= _DESIGN_EVENTS_CAP:
                    break

    if not shown and not events:
        return None

    lines: list[str] = ["[Design 工作区状态]", f"页面清单（共 {total} 页）："]
    for page in shown:
        pid = str(page.get("id"))
        title = str(page.get("title"))
        marker = "▶ " if (active_id is not None and pid == active_id) else ""
        if page.get("has_html"):
            size = f"有内容 ({_design_float(page.get('html_bytes')) / 1024.0:.1f}KB)"
        else:
            size = "空白"
        segs = [f"id={pid}", size]
        revision = _design_revision(page.get("revision"))
        if revision is not None:
            segs.append(f"修订 {revision}")
        rel = _design_rel_time(page.get("updated_at"))
        if rel:
            segs.append(f"更新于 {rel}")
        lines.append(f"- {marker}「{title}」 " + " · ".join(segs))
    if total > _DESIGN_PAGES_CAP:
        lines.append(f"…另有 {total - _DESIGN_PAGES_CAP} 页未列出")

    note = "\n".join(lines)
    active_block = _design_active_block(ctx.get("active"))
    if active_block:
        note += "\n\n" + active_block
    if events:
        note += "\n\n" + "\n".join(["[工作区事件]"] + [f"- {evt}" for evt in events])
    return note


def _format_references(refs: list[dict[str, Any]]) -> str:
    """Render user-selected workbench references into a text block for the model context."""
    if not refs:
        return ""
    lines = ["[用户选中的工作对象 / User-selected references]"]
    loc_keys = (
        "filePath", "lineStart", "lineEnd", "pageIndex", "sheetName",
        "cellRange", "slideIndex", "blockId", "blockType", "elementId", "cssPath",
    )
    for idx, ref in enumerate(refs, 1):
        title = str(ref.get("title") or ref.get("sourceType") or "reference")
        stype = str(ref.get("sourceType") or "")
        loc = ref.get("location") if isinstance(ref.get("location"), dict) else {}
        bits = [f"{k}={loc.get(k)}" for k in loc_keys if loc and loc.get(k) not in (None, "")]
        header = f"{idx}. ({stype}) {title}"
        if bits:
            header += "  [" + ", ".join(bits) + "]"
        lines.append(header)
        instruction = ref.get("instruction")
        if instruction:
            lines.append(f"   指令/instruction: {instruction}")
        preview = str(ref.get("preview") or "").strip()
        if preview:
            snippet = preview if len(preview) <= 4000 else preview[:4000] + "…"
            lines.append("   ---")
            for pline in (snippet.splitlines() or [snippet]):
                lines.append("   " + pline)
            lines.append("   ---")
        payload = ref.get("payload")
        if payload is not None:
            try:
                import json as _json

                payload_text = _json.dumps(payload, ensure_ascii=False, default=str)
            except Exception:
                payload_text = str(payload)
            if payload_text.strip():
                payload_text = payload_text[:3000] + ("…" if len(payload_text) > 3000 else "")
                lines.append(f"   payload: {payload_text}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Agent Loop Instance
# ---------------------------------------------------------------------------

_agent_loop: AgentLoop | None = None


def get_agent_loop() -> AgentLoop:
    """Get the global AgentLoop instance."""
    global _agent_loop
    if _agent_loop is None:
        _agent_loop = AgentLoop(config=AgentLoopConfig(max_rounds=40))
    return _agent_loop


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.post("/chat/{conversation_id}/stream")
async def chat_stream(
    conversation_id: str,
    request: ChatStreamRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """SSE streaming chat endpoint.

    Streams the AI response as Server-Sent Events.
    Supports thinking, tool calls, and multi-round agent loop.
    """
    from fastapi.responses import StreamingResponse

    agent_loop = get_agent_loop()
    provider = MODEL_CONFIGS.get(request.model).provider if request.model in MODEL_CONFIGS else ""
    conversation = await _require_chat_conversation(db, user, conversation_id)
    if request.workspace_id:
        await require_workspace_access(db, user, request.workspace_id)
    existing_run = _running_chat_run(conversation_id)
    if existing_run:
        return StreamingResponse(
            existing_run.stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )
    api_config = (
        await resolve_model_config(db, user.id, provider)
        if provider in ("deepseek", "kimi", "glm")
        else None
    )
    api_key_value = api_config.api_key if api_config else None
    api_base_value = api_config.api_base if api_config else None

    # Store user message to DB
    import asyncio as _asyncio
    import json as _json
    import time as _time
    import uuid as _uuid
    from db.models import Message as MessageModel

    conv_uuid = _uuid.UUID(conversation_id) if conversation_id != "test" else _uuid.uuid4()
    resource_refs: list[dict[str, Any]] = []
    for raw_resource in request.resources:
        if not isinstance(raw_resource, dict):
            continue
        resource = dict(raw_resource)
        if "uri" not in resource and resource.get("resourceUri"):
            resource["uri"] = resource.get("resourceUri")
        if "mime_type" not in resource and resource.get("mimeType"):
            resource["mime_type"] = resource.get("mimeType")
        resource_refs.append(resource)

    references_in = [r for r in request.references if isinstance(r, dict)]
    references_text = _format_references(references_in)
    effective_message = request.message
    if references_text:
        effective_message = (
            f"{request.message}\n\n{references_text}" if request.message.strip() else references_text
        )

    # Composer capability cards are one-shot hints. They never mutate loaded-mode
    # state here and never alter the cached system prompt. AgentLoop appends this
    # as an ephemeral system message at the model-message tail.
    from agent.mode_registry import MODES as _MODES

    active_modes = [m for m in (request.modes or []) if m in _MODES]
    modes_text = _format_modes(active_modes)

    # Design surface only: append the workspace-state snapshot (pages inventory +
    # events) as an ephemeral message-tail system note. This never touches the
    # cached system-prompt prefix. Non-design turns keep the exact prior behaviour.
    turn_system_note = modes_text or None
    if _normalize_chat_mode(request.chat_mode) == "design":
        # Surface preload: design conversations get the visual pack (image
        # search/fetch/prepare + text-to-image) from turn one — sticky per
        # conversation, idempotent, and prefix-stable from the first turn.
        from agent.mode_registry import SURFACE_PRELOADS, load_modes as _load_surface_modes

        _load_surface_modes(conversation_id, list(SURFACE_PRELOADS.get("design", ())))
        design_note = _design_context_note(request.design_context)
        turn_system_note = "\n\n".join(p for p in (modes_text, design_note) if p) or None

    user_content: list[dict[str, Any]] = [{"type": "text", "text": request.message}]
    if resource_refs:
        user_content.append({"type": "files", "files": resource_refs})
    if references_in:
        user_content.append({"type": "references", "references": references_in})
    if active_modes:
        user_content.append({"type": "modes", "modes": active_modes})

    selected_workspace_id = request.workspace_id or conversation_id
    workspace_path_override: str | None = None
    if conversation is not None:
        metadata = dict(conversation.metadata_ or {})
        conversation_workspace_ids = {
            conversation_id,
            str(metadata.get("workspace_id") or ""),
            str(metadata.get("project_id") or ""),
        }
        # Resolve only the binding persisted on this owned conversation.  A
        # transient client workspace id can never supply a host filesystem path.
        if selected_workspace_id in conversation_workspace_ids:
            from services.workspace_binding import resolve_conversation_workspace_path

            bound_workspace = resolve_conversation_workspace_path(conversation)
            if bound_workspace is not None:
                workspace_path_override = str(bound_workspace)
    user_turn_id: str | None = None
    if not request.internal_continue:
        user_msg = MessageModel(
            conversation_id=conv_uuid,
            role="user",
            content=user_content,
            model=request.model,
        )
        db.add(user_msg)
        await db.commit()
        user_turn_id = str(user_msg.id)
        try:
            from services.git_timeline_service import record_turn_start

            # Best-effort "before turn" git checkpoint (enables retry/rollback). Runs in the
            # BACKGROUND so it can never delay or wedge the streaming response — a slow
            # checkpoint (the workspace copy runs in a thread and can't be cancelled by a
            # timeout) must not block the user's answer. Retry degrades gracefully if the
            # checkpoint isn't ready yet.
            _ws_id, _turn = selected_workspace_id, user_turn_id
            _preview = request.message

            async def _bg_turn_start() -> None:
                try:
                    await record_turn_start(conversation_id, _ws_id, _turn, message_preview=_preview)
                except Exception as exc:  # noqa: BLE001
                    logger.warning(f"Turn start checkpoint failed: {exc}")

            _track_bg_task(_asyncio.create_task(_bg_turn_start()))
        except Exception as exc:
            logger.warning(f"Turn start checkpoint not scheduled: {exc}")
    else:
        # Continue turn (auto-resume OR the manual 继续任务 button — both send
        # internal_continue=true, so the marker wording stays neutral): no user
        # message is stored, which would leave an assistant->assistant gap in the
        # DB timeline. Persist a marker row so exports can show the resume.
        # Role "system_event" is deliberately NOT
        # "system": context_builder only replays system/user/assistant rows, so
        # this row is provably never sent to the LLM, and the GET messages
        # endpoint filters non-user/assistant roles so it never renders in chat.
        try:
            resume_marker = MessageModel(
                conversation_id=conv_uuid,
                role="system_event",
                content=[
                    {
                        "type": "text",
                        "text": "[继续执行] 上一回合中断，继续执行任务",
                    }
                ],
                model=request.model,
            )
            db.add(resume_marker)
            await db.commit()
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Auto-resume marker not persisted: {exc}")

    # Collect assistant response from SSE events
    assistant_parts: list[str] = []
    thinking_parts: list[str] = []
    assistant_segments: list[dict[str, Any]] = []
    tool_calls_by_id: dict[str, dict[str, Any]] = {}
    active_thinking_segment: dict[str, Any] | None = None
    active_text_segment: dict[str, Any] | None = None
    execution_segments_by_id: dict[str, dict[str, Any]] = {}
    active_execution_segment_id: str | None = None
    turn_final_status = "completed"
    durable_runtime_turn_id: str | None = None

    # Streaming XML tool-call filter state machine
    _xml_buf = ""       # buffered partial text for filtering
    _xml_suppress = 0   # >0 = inside tool_call XML, swallow text

    def _filter_text_chunk(raw: str) -> str:
        """Streaming filter: strip leaked <tool_calls>/<invoke> XML from text output."""
        nonlocal _xml_buf, _xml_suppress
        _xml_buf += raw
        clean = ""
        i = 0
        while i < len(_xml_buf):
            if _xml_suppress > 0:
                # Inside a tool_call XML block — swallow until matching >
                gt = _xml_buf.find(">", i)
                if gt == -1:
                    _xml_buf = _xml_buf[i:]
                    return clean
                # Check if this > closes the tool_call block
                tag_text = _xml_buf[i:gt+1]
                # Count nested < and > to track depth
                opens = tag_text.count("<") - tag_text.count("</")
                closes = tag_text.count("/>") + (1 if _xml_buf[gt-1:gt+1] == "/>" else 0)
                _xml_suppress += opens
                _xml_suppress -= 1  # this >
                if _xml_suppress <= 0:
                    _xml_suppress = 0
                i = gt + 1
                continue
            # Not suppressing — look for tool_call XML start
            lt = _xml_buf.find("<", i)
            if lt == -1:
                clean += _xml_buf[i:]
                _xml_buf = ""
                return clean
            if lt > i:
                clean += _xml_buf[i:lt]
            # Check if this is a tool_call or invoke tag
            tag_start = _xml_buf[lt:]
            if (tag_start.startswith("<tool_calls") or
                tag_start.startswith("</tool_calls") or
                tag_start.startswith("<invoke") or
                tag_start.startswith("</invoke") or
                tag_start.startswith("<parameter")):
                _xml_suppress = 1
                i = lt + 1  # start scanning from after <
            else:
                clean += _xml_buf[lt]
                i = lt + 1
        _xml_buf = ""
        return clean

    def _parse_sse_event(event_str: str) -> tuple[str | None, dict[str, Any]]:
        """Parse the single-event SSE payload emitted by the agent loop."""
        event_name: str | None = None
        data: dict[str, Any] = {}
        for line in event_str.strip().split("\n"):
            if line.startswith("event:"):
                event_name = line[6:].strip()
            elif line.startswith("data:"):
                try:
                    parsed = _json.loads(line[5:].strip())
                    if isinstance(parsed, dict):
                        data = parsed
                except Exception:
                    data = {}
        return event_name, data

    def _append_thinking_delta(delta: str) -> None:
        nonlocal active_thinking_segment, active_text_segment
        if not active_thinking_segment:
            active_thinking_segment = {
                "id": f"thinking-{len(assistant_segments) + 1}",
                "type": "thinking",
                "content": "",
                "summary": "Thinking",
                "status": "streaming",
            }
            assistant_segments.append(active_thinking_segment)
        active_text_segment = None
        active_thinking_segment["content"] = (
            str(active_thinking_segment.get("content", "")) + delta
        )

    def _finish_thinking() -> None:
        nonlocal active_thinking_segment
        if active_thinking_segment:
            active_thinking_segment["status"] = "complete"
        active_thinking_segment = None

    def _append_text_delta(delta: str) -> None:
        nonlocal active_text_segment, active_thinking_segment
        if not delta:
            return
        if not active_text_segment:
            active_text_segment = {
                "id": f"text-{len(assistant_segments) + 1}",
                "type": "text",
                "content": "",
            }
            assistant_segments.append(active_text_segment)
        active_thinking_segment = None
        active_text_segment["content"] = str(active_text_segment.get("content", "")) + delta

    def _start_tool_call(data: dict[str, Any]) -> None:
        nonlocal active_text_segment, active_thinking_segment
        call_id = str(data.get("call_id") or f"tool-{len(tool_calls_by_id) + 1}")
        arguments = data.get("arguments") if isinstance(data.get("arguments"), dict) else {}
        tool_call = {
            "id": call_id,
            "name": str(data.get("tool") or ""),
            "arguments": arguments,
            "status": "running",
            "startTime": int(_time.time() * 1000),
        }
        tool_calls_by_id[call_id] = tool_call
        assistant_segments.append(
            {
                "id": f"tool-{call_id}",
                "type": "tool",
                "tool": tool_call,
            }
        )
        active_text_segment = None
        active_thinking_segment = None

    def _finish_tool_call(data: dict[str, Any]) -> None:
        call_id = str(data.get("call_id") or "")
        if not call_id:
            return
        tool_call = tool_calls_by_id.get(call_id)
        if not tool_call:
            tool_call = {
                "id": call_id,
                "name": str(data.get("tool") or ""),
                "arguments": {},
                "status": "running",
                "startTime": int(_time.time() * 1000),
            }
            tool_calls_by_id[call_id] = tool_call
            assistant_segments.append(
                {
                    "id": f"tool-{call_id}",
                    "type": "tool",
                    "tool": tool_call,
                }
            )
        success = bool(data.get("success"))
        tool_call["status"] = "success" if success else "error"
        tool_call["result"] = data.get("result")
        if data.get("error") is not None:
            tool_call["error"] = str(data.get("error"))
        if data.get("duration_ms") is not None:
            tool_call["duration"] = data.get("duration_ms")

    def _segment_id(data: dict[str, Any]) -> str:
        return str(data.get("segmentId") or data.get("id") or "")

    def _step_id(data: dict[str, Any]) -> str:
        return str(data.get("stepId") or data.get("id") or "")

    def _start_execution_segment(data: dict[str, Any]) -> None:
        nonlocal active_execution_segment_id, active_text_segment, active_thinking_segment
        segment_id = _segment_id(data) or f"seg-{len(execution_segments_by_id) + 1}"
        execution = {
            "id": segment_id,
            "status": str(data.get("status") or "running"),
            "title": str(data.get("title") or "处理区间"),
            "goal": data.get("goal"),
            "startedAt": data.get("startedAt"),
            "endedAt": data.get("endedAt"),
            "durationMs": data.get("durationMs"),
            "thinkingCount": int(data.get("thinkingCount") or 0),
            "toolCallCount": int(data.get("toolCallCount") or 0),
            "commandCount": int(data.get("commandCount") or 0),
            "fileReadCount": int(data.get("fileReadCount") or 0),
            "fileWriteCount": int(data.get("fileWriteCount") or 0),
            "fileEditCount": int(data.get("fileEditCount") or 0),
            "webRequestCount": int(data.get("webRequestCount") or 0),
            "recallCount": int(data.get("recallCount") or 0),
            "errorCount": int(data.get("errorCount") or 0),
            "totalTokens": data.get("totalTokens"),
            "steps": [],
            "errors": [],
            "collapsible": bool(data.get("collapsible", True)),
            "defaultCollapsed": bool(data.get("defaultCollapsed", False)),
        }
        execution_segments_by_id[segment_id] = execution
        assistant_segments.append(
            {
                "id": f"execution-{segment_id}",
                "type": "execution",
                "execution": execution,
            }
        )
        active_execution_segment_id = segment_id
        active_text_segment = None
        active_thinking_segment = None

    def _current_execution(data: dict[str, Any]) -> dict[str, Any] | None:
        segment_id = _segment_id(data) or active_execution_segment_id
        if not segment_id:
            return None
        return execution_segments_by_id.get(segment_id)

    def _update_execution_segment(data: dict[str, Any]) -> None:
        segment = _current_execution(data)
        if not segment:
            return
        for key in (
            "status",
            "title",
            "goal",
            "startedAt",
            "endedAt",
            "durationMs",
            "thinkingCount",
            "toolCallCount",
            "commandCount",
            "fileReadCount",
            "fileWriteCount",
            "fileEditCount",
            "webRequestCount",
            "recallCount",
            "errorCount",
            "totalTokens",
            "summary",
            "collapsible",
            "defaultCollapsed",
        ):
            if key in data:
                segment[key] = data.get(key)

    def _end_execution_segment(data: dict[str, Any]) -> None:
        nonlocal active_execution_segment_id
        segment = _current_execution(data)
        if not segment:
            return
        _update_execution_segment(data)
        segment["status"] = str(data.get("status") or "completed")
        segment["defaultCollapsed"] = bool(data.get("defaultCollapsed", True))
        if active_execution_segment_id == segment.get("id"):
            active_execution_segment_id = None

    def _start_execution_step(data: dict[str, Any]) -> None:
        segment = _current_execution(data)
        if not segment:
            return
        step_id = _step_id(data) or f"step-{len(segment.get('steps', [])) + 1}"
        step = {
            "id": step_id,
            "segmentId": str(segment.get("id") or ""),
            "type": str(data.get("stepType") or data.get("type") or "tool_call"),
            "status": str(data.get("status") or "running"),
            "title": str(data.get("title") or "执行步骤"),
            "subtitle": data.get("subtitle"),
            "startedAt": data.get("startedAt"),
            "endedAt": data.get("endedAt"),
            "durationMs": data.get("durationMs"),
            "toolName": data.get("toolName"),
            "toolCallId": data.get("toolCallId"),
            "inputPreview": data.get("inputPreview"),
            "outputPreview": data.get("outputPreview"),
            "content": data.get("content") or "",
            "error": data.get("error"),
            "metadata": data.get("metadata"),
            "collapsible": bool(data.get("collapsible", True)),
            "defaultCollapsed": bool(data.get("defaultCollapsed", False)),
        }
        steps = segment.setdefault("steps", [])
        existing = next((idx for idx, item in enumerate(steps) if item.get("id") == step_id), None)
        if existing is None:
            steps.append(step)
        else:
            steps[existing].update(step)

    def _append_execution_step_delta(data: dict[str, Any]) -> None:
        segment = _current_execution(data)
        step_id = _step_id(data)
        if not segment or not step_id:
            return
        delta = str(data.get("delta") or data.get("content") or "")
        for step in segment.get("steps", []):
            if step.get("id") == step_id:
                step["content"] = str(step.get("content") or "") + delta
                return

    def _end_execution_step(data: dict[str, Any]) -> None:
        segment = _current_execution(data)
        step_id = _step_id(data)
        if not segment or not step_id:
            return
        for step in segment.get("steps", []):
            if step.get("id") == step_id:
                step["status"] = str(data.get("status") or "completed")
                for key in ("endedAt", "durationMs", "outputPreview", "error", "metadata"):
                    if key in data:
                        step[key] = data.get(key)
                step["defaultCollapsed"] = bool(data.get("defaultCollapsed", True))
                return

    def _workflow_error_payload(data: dict[str, Any], fallback_message: str = "处理流程异常中断。") -> dict[str, Any]:
        error_id = str(data.get("errorId") or data.get("id") or f"err-{len(assistant_segments) + 1}")
        return {
            "id": error_id,
            "segmentId": str(data.get("segmentId") or ""),
            "stepId": data.get("stepId"),
            "severity": str(data.get("severity") or "error"),
            "errorType": str(data.get("errorType") or data.get("code") or "workflow_error"),
            "title": str(data.get("title") or "工作流异常"),
            "message": str(data.get("message") or data.get("detail") or fallback_message),
            "recoverable": bool(data.get("recoverable", True)),
            "actions": data.get("actions") if isinstance(data.get("actions"), list) else [],
            "detailsRef": data.get("detailsRef"),
        }

    def _append_workflow_error(data: dict[str, Any]) -> None:
        segment = _current_execution(data)
        if not segment:
            _append_workflow_error_segment(data)
            return
        error = _workflow_error_payload({**data, "segmentId": str(segment.get("id") or "")})
        segment.setdefault("errors", []).append(error)
        segment["status"] = "failed"
        segment["errorCount"] = max(int(segment.get("errorCount") or 0), len(segment.get("errors", [])))
        segment.setdefault("steps", []).append(
            {
                "id": f"error-step-{error['id']}",
                "segmentId": str(segment.get("id") or ""),
                "type": "error_notice",
                "status": "failed",
                "title": error["title"],
                "subtitle": error["message"],
                "error": error["message"],
                "collapsible": True,
                "defaultCollapsed": False,
            }
        )
        _append_workflow_error_segment(data)

    def _append_workflow_error_segment(data: dict[str, Any], fallback_message: str = "处理流程异常中断。") -> None:
        error = _workflow_error_payload(data, fallback_message)
        assistant_segments.append(
            {
                "id": f"workflow-error-{error['id']}",
                "type": "workflow_error",
                "error": error,
                "retryPrompt": "继续执行当前任务，从上一次未完成的位置恢复。不要要求用户重复需求，不要重复已经完成的工作，直接继续完成任务。",
            }
        )

    def _append_artifact_segment(data: dict[str, Any]) -> None:
        artifact = data.get("artifact") if isinstance(data.get("artifact"), dict) else {}
        if not artifact:
            return
        path = str(artifact.get("path") or "")
        if not path:
            return
        assistant_segments.append(
            {
                "id": f"artifact-{data.get('call_id') or path}",
                "type": "artifact",
                "artifact": {
                    "id": str(artifact.get("id") or path),
                    "title": str(artifact.get("title") or path),
                    "path": path,
                    "workspaceId": artifact.get("workspaceId") or data.get("workspace_id"),
                    "mimeType": artifact.get("mimeType") or artifact.get("mime_type"),
                    "kind": artifact.get("kind"),
                    "size": artifact.get("size"),
                    "sourceToolCallId": artifact.get("sourceToolCallId") or data.get("call_id"),
                    "description": artifact.get("description"),
                },
            }
        )

    run_state = LiveChatRun(conversation_id, request.model)
    _chat_runs[conversation_id] = run_state

    async def _handle_produced_event(event_str: str) -> str:
        """Update persisted-turn buffers and return the frontend event string."""
        nonlocal turn_final_status, durable_runtime_turn_id
        event_name, event_data = _parse_sse_event(event_str)
        if "text_delta" in event_str or "markdown_delta" in event_str:
            try:
                _lines = event_str.strip().split("\n")
                filtered_lines: list[str] = []
                for _line in _lines:
                    if _line.startswith("data:"):
                        _data = _json.loads(_line[5:].strip())
                        _content = _data.get("content", "")
                        if _content:
                            filtered = _filter_text_chunk(str(_content))
                            if filtered:
                                assistant_parts.append(filtered)
                                _append_text_delta(filtered)
                            filtered_lines.append(
                                "data: "
                                + _json.dumps({"content": filtered}, ensure_ascii=False)
                            )
                        else:
                            filtered_lines.append(_line)
                    else:
                        filtered_lines.append(_line)
                return "\n".join(filtered_lines) + "\n\n"
            except Exception:
                return event_str
        if event_name == "runtime_turn_start":
            durable_runtime_turn_id = str(event_data.get("turn_id") or "") or None
        elif event_name == "segment_start":
            _start_execution_segment(event_data)
        elif event_name == "segment_update":
            _update_execution_segment(event_data)
        elif event_name == "segment_end":
            _end_execution_segment(event_data)
        elif event_name == "step_start":
            _start_execution_step(event_data)
        elif event_name == "step_delta":
            _append_execution_step_delta(event_data)
        elif event_name == "step_end":
            _end_execution_step(event_data)
        elif event_name == "workflow_error":
            turn_final_status = "failed"
            _append_workflow_error(event_data)
        elif event_name == "artifact_open":
            _append_artifact_segment(event_data)
        elif event_name == "thinking_start":
            if active_execution_segment_id is None:
                _append_thinking_delta("")
        elif event_name == "thinking_delta":
            try:
                _content = event_data.get("content", "")
                if _content:
                    delta = str(_content)
                    thinking_parts.append(delta)
                    if active_execution_segment_id is None:
                        _append_thinking_delta(delta)
            except Exception:
                pass
        elif event_name == "thinking_end":
            if active_execution_segment_id is None:
                _finish_thinking()
        elif event_name == "tool_call_start":
            if active_execution_segment_id is None:
                _start_tool_call(event_data)
        elif event_name == "tool_result":
            if active_execution_segment_id is None:
                _finish_tool_call(event_data)
        elif event_name == "error":
            turn_final_status = "failed"
            _finish_thinking()
            _append_workflow_error_segment(
                event_data,
                str(event_data.get("detail") or "工作流异常中断。"),
            )
        elif event_name == "aborted":
            turn_final_status = "cancelled"
            _finish_thinking()
            _append_workflow_error_segment(
                {
                    **event_data,
                    "title": "工作流已停止",
                    "severity": "warning",
                    "errorType": "aborted",
                    "message": f"生成已停止：{event_data.get('reason') or 'unknown'}",
                }
            )
        elif event_name == "message_end":
            _finish_thinking()
        return event_str

    async def _persist_assistant_turn() -> None:
        from db.session import get_session_maker

        _finish_thinking()
        full_content = "".join(assistant_parts)
        if not (full_content or assistant_segments or thinking_parts):
            return
        content_blocks: list[dict[str, Any]] = []
        if full_content:
            content_blocks.append({"type": "text", "text": full_content})
        if assistant_segments:
            content_blocks.append({"type": "segments", "segments": assistant_segments})
        if tool_calls_by_id:
            content_blocks.append(
                {"type": "tool_calls", "tool_calls": list(tool_calls_by_id.values())}
            )
        session_maker = get_session_maker()
        async with session_maker() as persist_db:
            assistant_msg = MessageModel(
                conversation_id=conv_uuid,
                role="assistant",
                content=content_blocks,
                thinking_content="".join(thinking_parts) if thinking_parts else None,
                model=request.model,
            )
            persist_db.add(assistant_msg)
            await persist_db.flush()
            # The assistant message and durable projection jobs commit
            # atomically. Network I/O remains outside the response path.
            if turn_final_status == "completed" and full_content:
                try:
                    from core.authz import user_uuid
                    from services.memory_projection import enqueue_completed_turn

                    await enqueue_completed_turn(
                        persist_db,
                        user_id=user_uuid(user),
                        conversation_id=conv_uuid,
                        assistant_message_id=assistant_msg.id,
                        user_text="" if request.internal_continue else request.message,
                        assistant_text=full_content,
                    )
                except Exception as exc:  # noqa: BLE001
                    # The local journal remains authoritative if an optional
                    # projection schema is temporarily unavailable.
                    logger.warning(
                        "TencentDB memory projection was not enqueued: %s",
                        type(exc).__name__,
                    )
            await persist_db.commit()
            if durable_runtime_turn_id:
                try:
                    from agent.runtime_v2.service import RuntimeService

                    await RuntimeService().bind_output_message_by_turn(
                        durable_runtime_turn_id, assistant_msg.id
                    )
                except Exception as exc:  # projection linkage is repairable
                    logger.warning("Runtime output-message linkage failed: %s", exc)

    async def _record_turn_end_async() -> None:
        if not user_turn_id:
            return
        try:
            from services.git_timeline_service import record_turn_end

            await record_turn_end(
                conversation_id,
                selected_workspace_id,
                user_turn_id,
                status=turn_final_status,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Turn end checkpoint failed: {exc}")

    async def _produce_events_background() -> None:
        run_error: str | None = None
        try:
            async for produced in agent_loop.run(
                conversation_id=conversation_id,
                user_input=effective_message or "Please continue with the capability card attached to this turn.",
                model_id=request.model,
                enable_thinking=True,
                api_key=api_key_value,
                api_base=api_base_value,
                context_profile=request.context_profile,
                resources=resource_refs,
                workspace_id=request.workspace_id,
                workspace_path=workspace_path_override,
                permission_mode=request.permission_mode,
                directory_access_mode=request.directory_access_mode,
                chat_mode=_normalize_chat_mode(request.chat_mode),
                turn_system_note=turn_system_note,
            ):
                await run_state.publish(await _handle_produced_event(produced))
        except Exception as exc:
            run_error = str(exc)
            logger.error(f"Chat background producer failed: {exc}")
            error_event = sse_event(
                "error", {"detail": run_error, "code": "STREAM_PRODUCER_ERROR"}
            )
            await run_state.publish(await _handle_produced_event(error_event))
        finally:
            try:
                await _persist_assistant_turn()
            except Exception as exc:  # noqa: BLE001
                run_error = run_error or str(exc)
                logger.error(f"Assistant turn persistence failed: {exc}")
            _track_bg_task(asyncio.create_task(_record_turn_end_async()))
            await run_state.close(turn_final_status, run_error)
            _track_bg_task(asyncio.create_task(_cleanup_chat_run_later(conversation_id)))

    run_state.task = asyncio.create_task(_produce_events_background())
    _track_bg_task(run_state.task)

    return StreamingResponse(
        run_state.stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/chat/{conversation_id}/status")
async def chat_run_status(
    conversation_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Return the backend-owned runtime status for a conversation."""
    await _require_chat_conversation(db, user, conversation_id)
    run = _chat_runs.get(conversation_id)
    if not settings.runtime_v2_enabled:
        return (
            run.summary()
            if run
            else {
                "conversation_id": conversation_id,
                "running": False,
                "status": "idle",
                "runtime_v2_enabled": False,
            }
        )
    if not run:
        from agent.runtime_v2.service import RuntimeService

        durable = await RuntimeService().get_status(conversation_id)
        return {"subscriber_count": 0, **durable}
    from agent.runtime_v2.service import RuntimeService

    durable = await RuntimeService().get_status(conversation_id)
    live = run.summary()
    return {
        **durable,
        "subscriber_count": live["subscriber_count"],
        "live": live,
    }


@router.get("/chat/{conversation_id}/events")
async def chat_run_events(
    conversation_id: str,
    after: int = 0,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Subscribe to an already-running backend chat run."""
    from fastapi.responses import StreamingResponse

    await _require_chat_conversation(db, user, conversation_id)
    run = _chat_runs.get(conversation_id)

    async def _idle() -> AsyncGenerator[str, None]:
        if not settings.runtime_v2_enabled:
            yield sse_event(
                "runtime_status",
                {
                    "conversation_id": conversation_id,
                    "running": False,
                    "status": "idle",
                    "runtime_v2_enabled": False,
                },
            )
            return
        from agent.runtime_v2.service import RuntimeService

        runtime = RuntimeService()
        events = await runtime.list_events(
            conversation_id, after_seq=max(0, after), limit=500
        )
        for item in events:
            yield sse_event("runtime_event", item)
        status = await runtime.get_status(conversation_id)
        yield sse_event(
            "runtime_status",
            status,
        )

    return StreamingResponse(
        (run.stream(after=after) if run else _idle()),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/chat/{conversation_id}/projections")
async def chat_runtime_projections(
    conversation_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Read all Runtime V2 projections at one durable event boundary."""

    await _require_chat_conversation(db, user, conversation_id)
    if not settings.runtime_v2_projection_reads_enabled:
        return {
            "conversation_id": conversation_id,
            "as_of_seq": 0,
            "views": {},
            "disabled": True,
        }
    from agent.runtime_v2.service import RuntimeService

    return await RuntimeService().get_projections(conversation_id)


@router.get("/chat/{conversation_id}/nodes")
async def chat_runtime_nodes(
    conversation_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Return stable conversation nodes with a generic fallback contract."""

    await _require_chat_conversation(db, user, conversation_id)
    if not settings.runtime_v2_projection_reads_enabled:
        return {
            "conversation_id": conversation_id,
            "as_of_seq": 0,
            "nodes": [],
            "disabled": True,
        }
    from agent.runtime_v2.service import RuntimeService

    return await RuntimeService().get_conversation_nodes(conversation_id)


@router.post("/chat/thinking-summary")
async def thinking_summary(
    request: ThinkingSummaryRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Summarize a raw thinking block into a short UI phrase."""
    from services.llm_summary_service import summarize_thinking_phrase

    summary = await summarize_thinking_phrase(
        db=db,
        user_id=user.id,
        model=DEFAULT_HELPER_MODEL_ID,
        thinking=request.content,
    )
    return {"summary": summary}


@router.post("/chat/{conversation_id}/stop")
async def chat_stop(
    conversation_id: str,
    request: StopRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Stop/interrupt an ongoing chat generation.

    Sends a stop signal to the running agent loop.
    """
    agent_loop = get_agent_loop()
    await get_owned_conversation(db, user, conversation_id)

    was_running = agent_loop.is_running(conversation_id)
    if was_running:
        await agent_loop.stop(conversation_id)

    archive_enqueued = False
    try:
        from core.authz import user_uuid
        from services.memory_projection import enqueue_skill_archive

        archive_enqueued = (
            await enqueue_skill_archive(
            db,
            user_id=user_uuid(user),
            conversation_id=UUID(conversation_id),
            reason=request.reason or "conversation stopped",
            )
            is not None
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Skill archive was not enqueued: %s", type(exc).__name__)

    logger.info(
        f"Chat stopped: {conversation_id}",
        extra={"reason": request.reason},
    )

    return {
        "status": "stopped" if was_running else "not_running",
        "conversation_id": conversation_id,
        "reason": request.reason,
        "skill_archive_enqueued": archive_enqueued,
    }


# ── Interaction Resume ────────────────────────────────────────────────────

class ResumeRequest(BaseModel):
    choice: str = Field(..., description="User's choice: approve / reject_revise / reject_exit / custom / option id")
    message: str | None = Field(default=None, description="Optional custom response text")


@router.post("/agent-runs/{conversation_id}/interactions/{interaction_id}/resume")
async def resume_interaction(
    conversation_id: str,
    interaction_id: str,
    request: ResumeRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Resume an agent run that is waiting for user interaction."""
    agent_loop = get_agent_loop()
    await get_owned_conversation(db, user, conversation_id)

    if not agent_loop.is_waiting(conversation_id):
        return {"status": "not_waiting", "conversation_id": conversation_id}

    # Handle reject_exit → cancel the run
    if request.choice == "reject_exit":
        agent_loop.cancel_interaction(conversation_id)
        logger.info(f"Interaction {interaction_id} cancelled by user (reject_exit)")
        return {"status": "cancelled", "conversation_id": conversation_id}

    await agent_loop.resume_from_interaction(conversation_id, {
        "choice": request.choice,
        "message": request.message,
    })
    logger.info(f"Interaction {interaction_id} resumed with choice: {request.choice}")
    return {"status": "resumed", "conversation_id": conversation_id}


# ── Polish Text ─────────────────────────────────────────────────────────────

class PolishRequest(BaseModel):
    text: str = Field(..., description="Text to polish", min_length=1)
    model: str = Field(default="deepseek-v4-pro")


@router.post("/chat/polish")
@router.post("/polish")
async def polish_text(
    request: PolishRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Polish user input: fix grammar, improve clarity, keep meaning intact."""
    try:
        import httpx

        helper_model = DEFAULT_HELPER_MODEL_ID
        provider = MODEL_CONFIGS.get(helper_model).provider if helper_model in MODEL_CONFIGS else ""
        if provider not in ("deepseek", "kimi", "glm"):
            raise ValueError(f"Unsupported polish model: {helper_model}")

        config = await resolve_model_config(db, user.id, provider)
        if not config or not config.api_key:
            raise ValueError(f"No API configuration found for provider: {provider}")

        # Wire id per provider.
        wire_model = {
            "deepseek-v4-pro": "deepseek-v4-pro",
            "kimi-k3": "kimi-k3",
            "glm-5.2": "glm-5.2",
        }.get(helper_model, helper_model)
        body: dict[str, Any] = {
            "model": wire_model,
            "messages": [
                {
                    "role": "user",
                    "content": (
                        "Polish the following text. Fix grammar, improve clarity and flow, "
                        "but keep the meaning, tone, and language exactly the same. "
                        "Do not add information or change technical terms. "
                        "Return ONLY the polished text, no explanations.\n\n"
                        f"Text: {request.text}"
                    ),
                }
            ],
            "max_tokens": 500,
            "stream": False,
        }
        # Per-provider thinking + sampling. Kimi K3 uses top-level
        # reasoning_effort and always thinks; fixed sampling parameters are omitted.
        if provider == "deepseek":
            body["thinking"] = {"type": "enabled", "reasoning_effort": "max"}
            body["temperature"] = 0.3
        elif provider == "glm":
            body["thinking"] = {"type": "enabled", "clear_thinking": False}
            body["reasoning_effort"] = "max"
            body["temperature"] = 0.3
        elif provider == "kimi":
            body["reasoning_effort"] = "max"
            # Thinking shares the output budget on Kimi K3; give it room or
            # the polished text can come back truncated/empty.
            body["max_tokens"] = 16000

        async with httpx.AsyncClient(timeout=60.0, trust_env=False) as client:
            response = await client.post(
                f"{config.api_base.rstrip('/')}/chat/completions",
                headers={
                    "Authorization": f"Bearer {config.api_key}",
                    "Content-Type": "application/json",
                },
                json=body,
            )
        if response.status_code >= 400:
            raise ValueError(f"Provider HTTP {response.status_code}: {response.text[:500]}")

        payload = response.json()
        polished = (
            payload.get("choices", [{}])[0]
            .get("message", {})
            .get("content", "")
            .strip()
        )
        if not polished:
            raise ValueError("Provider returned empty polished text")
        return {"polished": polished, "original": request.text}
    except Exception as e:
        logger.error(f"Polish failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))
