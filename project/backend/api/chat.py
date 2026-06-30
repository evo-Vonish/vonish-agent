"""SSE Streaming Chat API routes.

Provides:
- POST /api/chat/{conversation_id}/stream - SSE streaming chat
- POST /api/chat/{conversation_id}/stop - Interrupt generation
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from agent.agent_loop import AgentLoop, AgentLoopConfig
from core.auth import User, get_current_user
from core.authz import get_owned_conversation, require_workspace_access
from core.config import MODEL_CONFIGS
from core.logging import get_logger
from core.streaming import SSEStream, sse_event
from db.session import get_db
from services.api_config_service import get_default_api_config

logger = get_logger(__name__)

router = APIRouter(prefix="/api")

# Fire-and-forget background tasks (e.g. best-effort git checkpoints). Keep strong refs
# so they are not garbage-collected mid-flight.
_bg_tasks: set = set()


def _track_bg_task(task) -> None:
    _bg_tasks.add(task)
    task.add_done_callback(_bg_tasks.discard)


# ---------------------------------------------------------------------------
# Request/Response Models
# ---------------------------------------------------------------------------


class ChatStreamRequest(BaseModel):
    """Request body for streaming chat."""

    message: str = Field(default="", description="User message text")
    model: str = Field(default="deepseek-v4-pro", description="Model to use")
    context_profile: str = Field(default="balanced", description="Context profile to use")
    enable_thinking: bool = Field(default=True, description="Enable thinking/reasoning")
    internal_continue: bool = Field(
        default=False,
        description="Run a hidden recovery turn without storing a user message.",
    )
    workspace_id: str | None = Field(default=None, description="Selected workspace/project id")
    permission_mode: str = Field(default="default", description="default / auto_review / full_access")
    directory_access_mode: str = Field(default="locked_workspace", description="locked_workspace / request_external")
    chat_mode: str = Field(
        default="chat",
        description="UI surface the turn was sent from: 'chat' (result-first) / 'work' / 'code' (process-first)",
    )
    resources: list[dict[str, Any]] = Field(
        default_factory=list, description="Attached resource references"
    )
    references: list[dict[str, Any]] = Field(
        default_factory=list, description="User-selected workbench references"
    )


class StopRequest(BaseModel):
    """Request body for stopping generation."""

    reason: str = Field(default="user_request", description="Stop reason")


class ThinkingSummaryRequest(BaseModel):
    """Request body for summarizing a thinking block."""

    content: str = Field(..., description="Thinking content to summarize", min_length=1)
    model: str = Field(default="deepseek-v4-pro", description="Model to use")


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
    if conversation_id != "test":
        await get_owned_conversation(db, user, conversation_id)
    if request.workspace_id:
        await require_workspace_access(db, user, request.workspace_id)
    api_config = (
        await get_default_api_config(db, user.id, provider)
        if provider in ("deepseek", "kimi")
        else None
    )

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

    user_content: list[dict[str, Any]] = [{"type": "text", "text": request.message}]
    if resource_refs:
        user_content.append({"type": "files", "files": resource_refs})
    if references_in:
        user_content.append({"type": "references", "references": references_in})

    selected_workspace_id = request.workspace_id or conversation_id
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

    async def event_generator():
        """Generate SSE events from the agent loop and collect response."""
        nonlocal assistant_parts, thinking_parts, turn_final_status
        queue: _asyncio.Queue[str | None] = _asyncio.Queue()

        async def _produce_events() -> None:
            try:
                async for produced in agent_loop.run(
                    conversation_id=conversation_id,
                    user_input=effective_message or "Please review the referenced content.",
                    model_id=request.model,
                    enable_thinking=True,
                    api_key=api_config.api_key if api_config else None,
                    api_base=api_config.api_base if api_config else None,
                    context_profile=request.context_profile,
                    resources=resource_refs,
                    workspace_id=request.workspace_id,
                    permission_mode=request.permission_mode,
                    directory_access_mode=request.directory_access_mode,
                    chat_mode=request.chat_mode,
                ):
                    await queue.put(produced)
            except Exception as exc:
                logger.error(f"Chat stream producer failed: {exc}")
                await queue.put(
                    sse_event("error", {"detail": str(exc), "code": "STREAM_PRODUCER_ERROR"})
                )
            finally:
                await queue.put(None)

        producer = _asyncio.create_task(_produce_events())
        try:
            while True:
                try:
                    event_str = await _asyncio.wait_for(queue.get(), timeout=15.0)
                except _asyncio.TimeoutError:
                    # Keep the browser fetch stream alive while the model is
                    # thinking or a long-running tool is executing.
                    yield ": keepalive\n\n"
                    continue

                if event_str is None:
                    break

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
                                    if filtered or not _content:
                                        new_data = _json.dumps({"content": filtered}, ensure_ascii=False)
                                        filtered_lines.append(f"data: {new_data}")
                                    else:
                                    # Suppressed entirely — skip this line
                                        filtered_lines.append(f"data: {_json.dumps({'content': ''})}")
                                else:
                                    filtered_lines.append(_line)
                            else:
                                filtered_lines.append(_line)
                        yield "\n".join(filtered_lines) + "\n\n"
                    except Exception:
                        yield event_str
                    continue
                if event_name == "segment_start":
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
                yield event_str
        finally:
            if not producer.done():
                producer.cancel()
                try:
                    await producer
                except _asyncio.CancelledError:
                    pass

        # After streaming ends, store assistant response to DB
        _finish_thinking()
        full_content = "".join(assistant_parts)
        if full_content or assistant_segments or thinking_parts:
            content_blocks: list[dict[str, Any]] = []
            if full_content:
                content_blocks.append({"type": "text", "text": full_content})
            if assistant_segments:
                content_blocks.append({"type": "segments", "segments": assistant_segments})
            if tool_calls_by_id:
                content_blocks.append(
                    {"type": "tool_calls", "tool_calls": list(tool_calls_by_id.values())}
                )
            assistant_msg = MessageModel(
                conversation_id=conv_uuid,
                role="assistant",
                content=content_blocks,
                thinking_content="".join(thinking_parts) if thinking_parts else None,
                model=request.model,
            )
            db.add(assistant_msg)
            await db.commit()
        if user_turn_id:
            try:
                from services.git_timeline_service import record_turn_end

                # Background, best-effort: a stalled end-checkpoint must not keep the SSE
                # stream open (frontend would stay "streaming") or delay completion.
                _ws_id2, _turn2, _status2 = selected_workspace_id, user_turn_id, turn_final_status

                async def _bg_turn_end() -> None:
                    try:
                        await record_turn_end(conversation_id, _ws_id2, _turn2, status=_status2)
                    except Exception as exc:  # noqa: BLE001
                        logger.warning(f"Turn end checkpoint failed: {exc}")

                _track_bg_task(_asyncio.create_task(_bg_turn_end()))
            except Exception as exc:
                logger.warning(f"Turn end checkpoint not scheduled: {exc}")

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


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
        model=request.model,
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

    if not agent_loop.is_running(conversation_id):
        return {"status": "not_running", "conversation_id": conversation_id}

    await agent_loop.stop(conversation_id)

    logger.info(
        f"Chat stopped: {conversation_id}",
        extra={"reason": request.reason},
    )

    return {
        "status": "stopped",
        "conversation_id": conversation_id,
        "reason": request.reason,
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


@router.post("/polish")
async def polish_text(
    request: PolishRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Polish user input: fix grammar, improve clarity, keep meaning intact."""
    try:
        import httpx

        provider = MODEL_CONFIGS.get(request.model).provider if request.model in MODEL_CONFIGS else ""
        if provider not in ("deepseek", "kimi"):
            raise ValueError(f"Unsupported polish model: {request.model}")

        config = await get_default_api_config(db, user.id, provider)
        if not config or not config.api_key:
            raise ValueError(f"No API configuration found for provider: {provider}")

        body: dict[str, Any] = {
            "model": {
                "kimi-k2-7": "kimi-k2.7",
                "kimi-k2-6": "kimi-k2.6",
                "kimi-k2-5": "kimi-k2.5",
            }.get(request.model, request.model),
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
            "temperature": 0.3,
            "stream": False,
        }
        if provider == "deepseek":
            body["thinking"] = {"type": "enabled", "reasoning_effort": "max"}
        elif provider == "kimi":
            body["thinking"] = {"type": "enabled"}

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

