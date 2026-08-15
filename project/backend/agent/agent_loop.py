"""Agent Loop for the Agent system.

Orchestrates the multi-round conversation flow:
1. Receive user input
2. Build context (ContextBuilder)
3. Stream from model (ModelAdapter)
4. Parse tool calls (ToolCallParser)
5. Execute tools (ToolExecutor)
6. Stream results back
7. Continue until no more tool calls or max rounds reached
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
import uuid
from datetime import datetime, timezone
from pydantic import BaseModel, ConfigDict, Field
from typing import Any, AsyncGenerator
from urllib.parse import urlparse

from agent.model_adapter import (
    MessageBlock,
    ModelAdapter,
    ModelAdapterFactory,
    ToolDefinition,
)
from agent.message_sanitizer import sanitize_model_messages
from agent.tool_registry import ToolRegistry
from agent.tool_executor import ToolCallRequest, ToolCallResult, ToolExecutor
from agent.runtime_v2.contracts import RuntimeEndReason, RuntimeStatus
from agent.runtime_v2.service import (
    RuntimeAlreadyRunning,
    RuntimeLeaseLost,
    RuntimeService,
)
from core.config import settings
from core.errors import AgentError
from core.logging import get_logger
from core.streaming import SSEStream, sse_event
from context.minimal_context import (
    MAX_CONTEXT_TOKENS,
    TOOL_RESULT_MAX_CHARS,
    ContextLimitExceededError,
    estimate_tokens,
    format_tool_result_for_context,
    serialize_tool_result,
)

logger = get_logger(__name__)

# Stable per-conversation reply habit for the Chat surface. Lives in the CACHED
# system-prompt prefix (it never changes mid-conversation), unlike the volatile
# nudges which go to the message tail (see agent.tail_reminders).
_CHAT_REPLY_HABIT = (
    "\n\n[Chat 界面 · 结果优先的回复习惯] 本轮来自 Chat 界面。前端会自动把你的"
    "工具调用、状态卡、搜索/文件/命令/浏览器事件以及中间进展播报，统一收纳进一个"
    "可折叠的「工作过程」面板——这些过程不会丢，你无需自己隐藏它们。但你最终对用户的"
    "那条可见回复（工具工作做完之后写的总结），必须是一段干净、完整、条理清晰、能独立"
    "成立的答案或总结：哪怕用户从不展开过程面板，也能从这条回复里得到他需要的一切。"
    "不要让最终回复变成过程性叙述（“我正在检查…”“我刚调用了…”“某接口报错了”“我再搜一下”）"
    "——这类运行时碎碎念放进前面的进展播报里（会被折叠收纳），最终回复只给整理后的结论，"
    "并用 Markdown 结构（标题、加粗、列表）让它易读。"
)

# ---------------------------------------------------------------------------
# Data Structures
# ---------------------------------------------------------------------------


class AgentLoopConfig(BaseModel):
    """Configuration for the Agent Loop."""

    max_rounds: int = 40
    enable_thinking: bool = True
    json_mode: bool = False
    # 连续这么多轮"只调工具、没对用户说话"后，下一轮强制让模型先播报一句进展，
    # 避免用户面对满屏 tool 调用却看不到 agent 在做什么。
    narrate_every_rounds: int = 8


class ResourceRef(BaseModel):
    """Reference to a resource attached to the conversation."""

    model_config = ConfigDict(populate_by_name=True)

    uri: str
    mime_type: str = Field(default="", alias="mimeType")
    title: str = ""
    original_name: str = Field(default="", alias="originalName")
    workspace_path: str = Field(default="", alias="workspacePath")
    context_text: str = Field(default="", alias="contextText")
    context_policy: str = Field(default="none", alias="contextPolicy")
    status: str = ""
    error: str | None = None


# ---------------------------------------------------------------------------
# Agent Loop
# ---------------------------------------------------------------------------


class AgentLoop:
    """Multi-round Agent conversation loop.

    Flow:
    1. Receive user_input + optional resources
    2. Build context via ContextBuilder
    3. Stream model response
    4. If tool calls detected -> execute -> feed back to model
    5. Repeat until no tool calls or max rounds reached
    6. Stream final response to user
    """

    def __init__(self, config: AgentLoopConfig | None = None) -> None:
        self.config = config or AgentLoopConfig()
        self._active_loops: dict[str, asyncio.Event] = {}
        self._pause_events: dict[str, asyncio.Event] = {}
        self._interactions: dict[str, dict[str, Any]] = {}
        # When one round emits several interaction tools (e.g. two ask_user_question
        # in the same batch), the first pauses immediately and the rest queue here;
        # each is asked one-by-one as the previous is answered. Without this, only
        # the first paused and the others were silently dropped even though their
        # tool_calls had already been answered with placeholder tool responses.
        self._interaction_queue: dict[str, list[dict[str, Any]]] = {}
        self._failure_budgets: dict[str, dict[str, Any]] = {}
        # Per-run duplicate-call tracker (FIX: futility detection) + recent-call log
        # for the max-rounds breaker message. Cleared at the start of every run.
        self._run_call_tracker: dict[str, dict[str, Any]] = {}

    # ── Human Interaction State Management ──────────────────────

    def set_waiting(self, conversation_id: str, interaction: dict) -> None:
        """Set agent into waiting_user state with an interaction payload."""
        self._interactions[conversation_id] = interaction
        pe = asyncio.Event()
        self._pause_events[conversation_id] = pe
        logger.info(f"Agent waiting for user response: {conversation_id}")

    def is_waiting(self, conversation_id: str) -> bool:
        return conversation_id in self._pause_events

    def get_interaction(self, conversation_id: str) -> dict | None:
        return self._interactions.get(conversation_id)

    async def resume_from_interaction(self, conversation_id: str, response: dict) -> None:
        """Resume agent loop with user response."""
        self._interactions[conversation_id] = {
            **(self._interactions.get(conversation_id) or {}),
            "response": response,
        }
        pe = self._pause_events.pop(conversation_id, None)
        if pe:
            pe.set()
            logger.info(f"Agent resumed: {conversation_id}")

    def cancel_interaction(self, conversation_id: str) -> None:
        """Cancel waiting and abort agent loop."""
        pe = self._pause_events.pop(conversation_id, None)
        if pe:
            pe.set()
        if conversation_id in self._active_loops:
            self._active_loops[conversation_id].set()
        self._interactions.pop(conversation_id, None)
        # Drop any queued interactions too, so a cancel clears the whole batch.
        self._interaction_queue.pop(conversation_id, None)
        logger.info(f"Agent interaction cancelled: {conversation_id}")

    async def _execute_approved_pending_tool(
        self,
        *,
        conversation_id: str,
        interaction: dict[str, Any],
        response: dict[str, Any],
        workspace_id: str | None,
        workspace_path: str | None = None,
        permission_mode: str,
        directory_access_mode: str,
    ) -> ToolCallResult:
        """Resolve one executor-generated approval gate exactly once.

        The executor stores the original call in ``pending_tool``.  Approval must
        replay that exact call with the confirmation bit set; handing the word
        "approve" back to the model merely makes it issue the same gated call
        again and never performs the side effect.
        """
        pending = interaction.get("pending_tool")
        if not isinstance(pending, dict):
            return ToolCallResult(
                tool_name="unknown",
                call_id="",
                success=False,
                result={"success": False, "error": "Approval payload has no pending tool."},
                execution_time_ms=0.0,
                error_message="Approval payload has no pending tool.",
                metadata={"approval_invalid": True},
            )

        tool_name = str(pending.get("tool_name") or "")
        call_id = str(pending.get("call_id") or "")
        arguments = pending.get("arguments")
        if not isinstance(arguments, dict):
            arguments = {}
        snapshot = interaction.get("execution_snapshot")
        if not isinstance(snapshot, dict):
            # Backward compatibility with approval records created while the
            # execution snapshot still lived inside pending_tool.
            snapshot = pending

        choice = str(response.get("choice") or "")
        if choice != "approve":
            message = str(response.get("message") or "").strip()
            reason = "Tool execution was not approved by the user."
            return ToolCallResult(
                tool_name=tool_name,
                call_id=call_id,
                success=False,
                result={
                    "success": False,
                    "skipped": True,
                    "approval": choice or "rejected",
                    "message": message or None,
                    "reason": reason,
                },
                execution_time_ms=0.0,
                error_message=reason,
                arguments=arguments,
                tool_call_id=call_id,
                metadata={"approval_rejected": True, "arguments": arguments},
            )

        from agent.tool_executor import get_tool_executor

        result = await get_tool_executor().execute(
            ToolCallRequest(
                tool_name=tool_name,
                arguments=arguments,
                call_id=call_id,
                conversation_id=conversation_id,
                workspace_id=workspace_id,
                workspace_path=workspace_path,
                permission_mode=permission_mode,
                directory_access_mode=directory_access_mode,
                confirmed=True,
                allowed_tools=[
                    str(item) for item in snapshot.get("allowed_tools", []) if item
                ],
                profile_id=str(snapshot.get("profile_id") or "chat"),
                profile_version=int(snapshot.get("profile_version") or 1),
                registration_generation=int(
                    snapshot.get("registration_generation") or 0
                ),
                registration_identity=str(
                    snapshot.get("registration_identity") or ""
                ),
            )
        )
        result.arguments = arguments
        result.tool_call_id = call_id
        result.metadata = {
            **dict(result.metadata or {}),
            "arguments": arguments,
            "approved_execution": True,
        }
        return result

    def _advance_interaction_queue(self, conversation_id: str) -> bool:
        """After an interaction is answered, pause on the next queued one (if any).

        Returns True if another interaction is now pending. `resume_from_interaction`
        already popped the pause event, so when the queue is empty is_waiting() is
        False and the pause loop exits to continue the model round.
        """
        queue = self._interaction_queue.get(conversation_id)
        if not queue:
            self._interaction_queue.pop(conversation_id, None)
            return False
        nxt = queue.pop(0)
        if not queue:
            self._interaction_queue.pop(conversation_id, None)
        self.set_waiting(conversation_id, nxt)
        return True

    async def run(
        self,
        conversation_id: str,
        user_input: str,
        resources: list[ResourceRef] | None = None,
        model_id: str = "deepseek-v4-pro",
        enable_thinking: bool | None = None,
        api_key: str | None = None,
        api_base: str | None = None,
        context_profile: str = "balanced",
        system_prompt: str | None = None,
        workspace_id: str | None = None,
        workspace_path: str | None = None,
        permission_mode: str = "full_access",
        directory_access_mode: str = "request_external",
        chat_mode: str = "chat",
        turn_system_note: str | None = None,
    ) -> AsyncGenerator[str, None]:
        """Run the agent loop and yield SSE events.

        Args:
            conversation_id: Current conversation ID.
            user_input: User's message text.
            resources: Optional attached resources.
            model_id: Model to use.
            system_prompt: Optional system prompt override.
            turn_system_note: Ephemeral cache-safe system note appended at the
                message tail for this run only (for example capability cards).

        Yields:
            SSE event strings for StreamingResponse.
        """
        loop_id = f"{conversation_id}_{uuid.uuid4().hex[:8]}"
        stop_event = asyncio.Event()
        self._active_loops[conversation_id] = stop_event
        # 失败预算与重复调用防护都是"每次 run"的状态：新一轮 run 必须从零开始，
        # 否则上一次任务累计的失败/重复计数会误伤这一次的正常调用。
        self._failure_budgets.pop(conversation_id, None)
        self._run_call_tracker.pop(conversation_id, None)
        segment_id: str | None = None
        segment_started_at: float = 0.0
        segment_stats: dict[str, int] = {}
        thinking_step_id: str | None = None
        thinking_step_started_at: float = 0.0
        runtime_service = RuntimeService()
        runtime_handle = None
        runtime_step_id: uuid.UUID | None = None
        runtime_heartbeat_stop = asyncio.Event()
        runtime_heartbeat_task: asyncio.Task | None = None
        runtime_heartbeat_error: Exception | None = None
        runtime_final_status = RuntimeStatus.FAILED.value
        runtime_end_reason = RuntimeEndReason.RUNTIME_ERROR.value
        runtime_error: dict[str, Any] | None = None
        from agent.runtime_v2.scopes import build_scope_stack, resolve_agent_profile

        resolved_profile = resolve_agent_profile(chat_mode)
        turn_scope = None

        def _now_iso() -> str:
            return datetime.now(timezone.utc).isoformat()

        def _duration_ms(start: float) -> int:
            return int((time.perf_counter() - start) * 1000)

        def _reset_segment_stats() -> dict[str, int]:
            return {
                "thinkingCount": 0,
                "toolCallCount": 0,
                "commandCount": 0,
                "fileReadCount": 0,
                "fileWriteCount": 0,
                "fileEditCount": 0,
                "webRequestCount": 0,
                "recallCount": 0,
                "errorCount": 0,
                "totalTokens": 0,
            }

        def _tool_step_type(tool_name: str) -> str:
            if tool_name in {"file_read", "read_file"}:
                return "file_read"
            if tool_name in {"write_to_file"}:
                return "file_write"
            if tool_name in {"edit_file", "apply_patch"}:
                return "file_edit"
            if tool_name in {"shell_command", "powershell", "cmd", "ipython"}:
                return "command"
            if tool_name == "web_search":
                return "web_search"
            if tool_name == "web_fetch":
                return "web_fetch"
            if tool_name in {"research", "research_search", "research_fetch", "deep_research"}:
                return "research"
            if tool_name in {"browser_status", "browser_open", "browser_snapshot", "browser_action", "browser_close"}:
                return "browser"
            if tool_name in {"ask_user_question", "request_approval"}:
                return "user_interaction"
            if tool_name in {"git_status", "git_diff", "git_history"}:
                return "tool_call"
            return "tool_call"

        def _tool_title(tool_name: str, args: dict[str, Any]) -> tuple[str, str]:
            if tool_name in {"file_read", "read_file"}:
                return "正在读取文件", str(args.get("path") or "")
            if tool_name == "write_to_file":
                return "正在写入文件", str(args.get("path") or "")
            if tool_name in {"edit_file", "apply_patch"}:
                return "正在修改文件", str(args.get("path") or args.get("file") or "")
            if tool_name == "shell_command":
                return "正在运行命令", str(args.get("command") or "")
            if tool_name == "powershell":
                return "正在运行 PowerShell", str(args.get("command") or "")
            if tool_name == "cmd":
                return "正在运行 CMD", str(args.get("command") or "")
            if tool_name == "web_search":
                return "正在搜索资料", str(args.get("query") or args.get("queries") or "")
            if tool_name == "web_fetch":
                return "正在抓取网页", str(args.get("url") or "")
            if tool_name == "research_search":
                return "Research Search", str(args.get("query") or "")
            if tool_name == "research_fetch":
                return "Research Fetch", str(args.get("url") or "")
            if tool_name == "research":
                return "Research", str(args.get("query") or "")
            if tool_name == "deep_research":
                return "Deep Research", str(args.get("query") or "")
            if tool_name == "research_status":
                return "Research Status", "检查 Research Core"
            if tool_name == "browser_status":
                return "Browser Status", "检查 Browser Runtime"
            if tool_name == "browser_open":
                return "正在打开浏览器", str(args.get("url") or "")
            if tool_name == "browser_snapshot":
                return "正在读取浏览器快照", str(args.get("session_id") or "")
            if tool_name == "browser_action":
                action = args.get("action") if isinstance(args.get("action"), dict) else {}
                return "正在操作浏览器", str(action.get("type") or args.get("session_id") or "")
            if tool_name == "browser_close":
                return "正在关闭浏览器", str(args.get("session_id") or "")
            if tool_name == "ipython":
                return "正在运行 Python 代码", ""
            if tool_name == "git_status":
                return "Git Status", "检查当前仓库状态"
            if tool_name == "git_diff":
                return "Git Diff", str(args.get("file_path") or args.get("scope") or "working")
            if tool_name == "git_history":
                return "Git History", str(args.get("file_path") or args.get("mode") or "log")
            if tool_name == "ask_user_question":
                return "等待用户回答", str(args.get("question") or "")
            if tool_name == "request_approval":
                return "等待用户确认", str(args.get("title") or "")
            return f"正在使用 {tool_name}", ""

        def _bump_tool_stats(tool_name: str) -> None:
            step_type = _tool_step_type(tool_name)
            segment_stats["toolCallCount"] += 1
            if step_type == "command":
                segment_stats["commandCount"] += 1
            elif step_type == "file_read":
                segment_stats["fileReadCount"] += 1
            elif step_type == "file_write":
                segment_stats["fileWriteCount"] += 1
            elif step_type == "file_edit":
                segment_stats["fileEditCount"] += 1
            elif step_type in {"web_search", "web_fetch", "research", "browser"}:
                segment_stats["webRequestCount"] += 1

        # Create model adapter
        adapter = ModelAdapterFactory.create(
            model_id,
            api_key=api_key,
            api_base=api_base,
        )
        normalized_resources = [
            item if isinstance(item, ResourceRef) else ResourceRef.model_validate(item)
            for item in (resources or [])
        ]

        async def _runtime_heartbeat_guard() -> None:
            nonlocal runtime_heartbeat_error
            if runtime_handle is None:
                return
            try:
                await runtime_service.heartbeat_loop(
                    runtime_handle, runtime_heartbeat_stop
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # a lost fence must stop stale side effects
                runtime_heartbeat_error = exc
                stop_event.set()
                logger.error("Agent runtime heartbeat failed: %s", exc)

        try:
            try:
                if settings.runtime_v2_enabled:
                    runtime_handle = await runtime_service.start_turn(
                        conversation_id,
                        agent_profile={
                            "profile_id": resolved_profile.profile_id,
                            "profile_version": resolved_profile.version,
                            "model": model_id,
                            "chat_mode": chat_mode,
                            "context_profile": context_profile,
                        },
                        metadata={
                            "workspace_id": workspace_id,
                            "permission_mode": permission_mode,
                            "directory_access_mode": directory_access_mode,
                        },
                    )
            except RuntimeAlreadyRunning as exc:
                yield sse_event(
                    "runtime_conflict",
                    {
                        "conversation_id": conversation_id,
                        "code": "RUNTIME_ALREADY_RUNNING",
                        "detail": str(exc),
                        "recoverable": True,
                    },
                )
                yield sse_event(
                    "error",
                    {
                        "detail": str(exc),
                        "code": "RUNTIME_ALREADY_RUNNING",
                        "recoverable": True,
                        "stage": "runtime_admission",
                    },
                )
                return
            if runtime_handle is not None:
                runtime_heartbeat_task = asyncio.create_task(
                    _runtime_heartbeat_guard(),
                    name=f"runtime-heartbeat-{runtime_handle.turn_id}",
                )
                yield sse_event(
                    "runtime_turn_start",
                    {
                        "conversation_id": conversation_id,
                        "turn_id": str(runtime_handle.turn_id),
                        "turn_ordinal": runtime_handle.ordinal,
                        "fence": runtime_handle.fence,
                        "status": RuntimeStatus.RUNNING.value,
                    },
                )
            yield sse_event("message_start", {"message_id": loop_id})

            # Build initial context
            context = await self._build_context(
                conversation_id=conversation_id,
                user_input=user_input,
                model_id=model_id,
                resources=normalized_resources,
                context_profile=context_profile,
                system_prompt=system_prompt,
                chat_mode=chat_mode,
            )
            turn_scope = build_scope_stack(
                profile_id=resolved_profile.profile_id,
                root_tools={tool.name for tool in context.tools},
                workspace_id=workspace_id,
                permission_mode=permission_mode,
                directory_access_mode=directory_access_mode,
            )
            if turn_scope.prompt_contributions:
                profile_block = "\n".join(
                    f"- {item}" for item in turn_scope.prompt_contributions
                )
                context.system_prompt = (
                    f"{context.system_prompt}\n\n"
                    f"[Agent Profile: {resolved_profile.profile_id}@{resolved_profile.version}]\n"
                    f"{profile_block}"
                )
            yield sse_event(
                "context_status",
                self._context_status_payload(context, phase="context_built"),
            )

            # Multi-round loop
            exhausted_after_tools = False
            empty_response_retries = 0
            # 连续"纯工具、无用户可见文字"的轮数；到阈值就在尾部提示模型先播报进展。
            rounds_since_user_text = 0
            # 连续未维护任务列表的轮数；长任务里持续偏高就在尾部逐级催 set_todo_list。
            rounds_since_todo = 0
            for round_num in range(self.config.max_rounds):
                exhausted_after_tools = False
                if stop_event.is_set():
                    if runtime_heartbeat_error is not None:
                        runtime_final_status = RuntimeStatus.FAILED.value
                        runtime_end_reason = RuntimeEndReason.LEASE_LOST.value
                        runtime_error = {
                            "code": "RUNTIME_LEASE_LOST",
                            "message": str(runtime_heartbeat_error),
                        }
                        abort_reason = "runtime_lease_lost"
                    else:
                        runtime_final_status = RuntimeStatus.CANCELLED.value
                        runtime_end_reason = RuntimeEndReason.USER_CANCELLED.value
                        abort_reason = "user_request"
                    yield sse_event("aborted", {"reason": abort_reason})
                    return

                # ── Check for human interaction pause(s) ──────────────
                # A single round may emit several interaction tools; they are
                # asked one-by-one (the first is current, the rest are queued).
                # Answering one advances the queue, so this stays a pause loop
                # until every interaction in the batch has a response.
                while self.is_waiting(conversation_id):
                    # Yield interaction card to frontend
                    interaction = self.get_interaction(conversation_id) or {}
                    if runtime_handle is not None:
                        await runtime_service.set_status(
                            runtime_handle,
                            RuntimeStatus.WAITING_USER.value,
                            payload={
                                "interaction_id": interaction.get("id", ""),
                                "type": interaction.get("type", ""),
                                "title": interaction.get("title", ""),
                                "description": interaction.get("description", ""),
                                "options": interaction.get("options", []),
                                "payload": interaction.get("payload"),
                            },
                        )
                    yield sse_event("interaction_required", {
                        "interaction_id": interaction.get("id", ""),
                        "type": interaction.get("type", ""),
                        "title": interaction.get("title", ""),
                        "description": interaction.get("description", ""),
                        "options": interaction.get("options", []),
                        "payload": interaction.get("payload"),
                    })
                    yield sse_event("agent_paused", {
                        "reason": interaction.get("type", "interaction"),
                    })
                    # Wait for resume or cancel
                    pe = self._pause_events.get(conversation_id)
                    if pe:
                        await pe.wait()
                    # Check if cancelled
                    if stop_event.is_set():
                        runtime_final_status = RuntimeStatus.CANCELLED.value
                        runtime_end_reason = RuntimeEndReason.INTERACTION_CANCELLED.value
                        yield sse_event("aborted", {"reason": "interaction_cancelled"})
                        return
                    # Get user response
                    interaction = self.get_interaction(conversation_id) or {}
                    response = interaction.get("response", {})
                    yield sse_event("agent_resumed", {
                        "choice": response.get("choice", ""),
                        "message": response.get("message", ""),
                    })
                    if runtime_handle is not None:
                        await runtime_service.set_status(
                            runtime_handle,
                            RuntimeStatus.RUNNING.value,
                            payload={"resumed_from": interaction.get("type", "interaction")},
                        )
                    # Inject response as context for the next round
                    resp_text = response.get("choice", "custom")
                    if response.get("message"):
                        resp_text += f": {response['message']}"
                    user_resp_msg = MessageBlock(
                        role="user",
                        content=f"[User Response — {interaction.get('type', 'interaction')}]: {resp_text}",
                    )
                    context.messages.append(user_resp_msg)
                    # Pause on the next queued interaction, if any; otherwise the
                    # pause event is already cleared and this loop exits.
                    self._advance_interaction_queue(conversation_id)

                logger.debug(
                    f"Agent loop round {round_num + 1}/{self.config.max_rounds}",
                    extra={"conversation_id": conversation_id},
                )

                accumulated_text = ""
                thinking_buffer = ""
                in_thinking = False
                # Collect tool_calls from native function calling
                native_tool_calls: list[dict] = []
                tool_step_started_at: dict[str, float] = {}
                tool_step_ids: dict[str, str] = {}

                # ── System prompt stays FROZEN (cache prefix) ─────────
                # Volatile/escalating reminders (date, workspace state, todo
                # status, reply/todo nudges) are NOT concatenated onto the
                # prompt anymore — that busted the KV-cache prefix every round.
                # They are injected fresh at the message TAIL below instead.
                # The chat-surface reply-habit block IS stable per conversation,
                # so it can safely live in the (cached) prefix.
                effective_prompt = context.system_prompt
                if str(chat_mode or "chat").lower() == "chat":
                    effective_prompt = (effective_prompt or "") + _CHAT_REPLY_HABIT

                # ── Assemble the append-only tail system note ─────────
                from agent.tail_reminders import build_tail_reminders

                reminder_note = build_tail_reminders(
                    conversation_id,
                    rounds_since_user_text=rounds_since_user_text,
                    rounds_since_todo=rounds_since_todo,
                    reply_nudge_base=self.config.narrate_every_rounds,
                )
                tail_note = "\n\n".join(
                    part for part in (reminder_note, turn_system_note or "") if part
                )
                # (round_messages is derived after sanitize_model_messages below.)
                # The reply nudge, once shown at threshold, resets the silent
                # counter so it re-escalates from scratch rather than firing
                # every subsequent round.
                if rounds_since_user_text >= self.config.narrate_every_rounds:
                    rounds_since_user_text = 0

                context.messages = sanitize_model_messages(context.messages)
                # Re-derive the tail-carrying list AFTER sanitize so the note
                # sits at the true tail; the persisted context.messages never
                # includes it (ephemeral, per-round, cache-safe).
                round_messages = context.messages
                if tail_note:
                    # MUST be a MessageBlock, not a raw dict — the model adapter
                    # reads msg.role/.content on each item ('dict' object has no
                    # attribute 'role' otherwise).
                    round_messages = [
                        *context.messages,
                        MessageBlock(role="system", content=tail_note),
                    ]
                self._ensure_context_within_limit(context, effective_prompt)

                # Capture the exact request *shape* before provider I/O. Raw
                # prompts and credentials are not duplicated into the audit row.
                if runtime_handle is not None:
                    runtime_step_id = await runtime_service.start_step(
                        runtime_handle,
                        ordinal=round_num + 1,
                        model=model_id,
                        provider=str(adapter.PROVIDER_NAME or "").lower(),
                    )
                    model_messages = [
                        message.model_dump(mode="json")
                        if hasattr(message, "model_dump")
                        else message
                        for message in round_messages
                    ]
                    model_tools = [
                        tool.model_dump(mode="json")
                        if hasattr(tool, "model_dump")
                        else tool
                        for tool in context.tools
                    ]
                    prepared_tokens = estimate_tokens(effective_prompt) + estimate_tokens(
                        model_messages
                    ) + estimate_tokens(model_tools)
                    await runtime_service.record_prepared_request(
                        runtime_handle,
                        step_id=runtime_step_id,
                        model=model_id,
                        provider=str(adapter.PROVIDER_NAME or "").lower(),
                        system_prompt=effective_prompt,
                        messages=model_messages,
                        tools=model_tools,
                        estimated_tokens=prepared_tokens,
                        context_epoch=round_num,
                        history_bounds={
                            "from_index": 0 if model_messages else None,
                            "through_index": len(model_messages) - 1
                            if model_messages
                            else None,
                            "first_role": model_messages[0].get("role")
                            if model_messages and isinstance(model_messages[0], dict)
                            else None,
                            "last_role": model_messages[-1].get("role")
                            if model_messages and isinstance(model_messages[-1], dict)
                            else None,
                        },
                        generation={
                            "enable_thinking": self.config.enable_thinking
                            if enable_thinking is None
                            else enable_thinking,
                            "json_mode": self.config.json_mode,
                            "chat_mode": chat_mode,
                            "profile_id": resolved_profile.profile_id,
                            "profile_version": resolved_profile.version,
                            "tool_registration_generation": ToolRegistry().generation,
                            "adapter": adapter.__class__.__name__,
                            "provider_protocol": "openai-compatible-chat",
                            "request_variant": "thinking-tools"
                            if self.config.enable_thinking
                            else "tools",
                        },
                    )
                    # Shadow compaction never mutates the live 256K request. It
                    # records pair-aware decisions so active compaction can be
                    # enabled only after production evidence says it is safe.
                    try:
                        from agent.runtime_v2.compaction import CompactionService

                        compaction_service = CompactionService()
                        compaction = (
                            await compaction_service.plan_and_record_shadow(
                                handle=runtime_handle,
                                step_id=runtime_step_id,
                                messages=model_messages,
                                token_before=prepared_tokens,
                            )
                            if settings.compaction_shadow_enabled
                            and compaction_service.should_plan_shadow(prepared_tokens)
                            else None
                        )
                        if compaction is not None:
                            committed = await compaction_service.commit_and_record_shadow(
                                handle=runtime_handle,
                                compaction_id=compaction.id,
                                step_id=runtime_step_id,
                            )
                            if committed is None:
                                raise RuntimeLeaseLost(
                                    "Compaction commit rejected after runtime ownership changed."
                                )
                    except RuntimeLeaseLost:
                        raise
                    except Exception as exc:  # shadow telemetry cannot break a turn
                        logger.warning("Shadow compaction planning failed: %s", exc)
                    yield sse_event(
                        "runtime_step_start",
                        {
                            "turn_id": str(runtime_handle.turn_id),
                            "step_id": str(runtime_step_id),
                            "ordinal": round_num + 1,
                            "model": model_id,
                            "provider": str(adapter.PROVIDER_NAME or "").lower(),
                        },
                    )

                # Stream from model — pass tools natively, NOT in prompt text
                async for chunk in adapter.stream_chat(
                    messages=round_messages,
                    system_prompt=effective_prompt,
                    tools=context.tools,
                    enable_thinking=(
                        self.config.enable_thinking
                        if enable_thinking is None
                        else enable_thinking
                    ),
                    json_mode=self.config.json_mode,
                ):
                    if stop_event.is_set():
                        if runtime_heartbeat_error is not None:
                            runtime_final_status = RuntimeStatus.FAILED.value
                            runtime_end_reason = RuntimeEndReason.LEASE_LOST.value
                            runtime_error = {
                                "code": "RUNTIME_LEASE_LOST",
                                "message": str(runtime_heartbeat_error),
                            }
                            abort_reason = "runtime_lease_lost"
                        else:
                            runtime_final_status = RuntimeStatus.CANCELLED.value
                            runtime_end_reason = RuntimeEndReason.USER_CANCELLED.value
                            abort_reason = "user_request"
                        yield sse_event("aborted", {"reason": abort_reason})
                        return

                    chunk_type = chunk["type"]
                    content = chunk.get("content")

                    if chunk_type == "thinking_delta":
                        if not in_thinking:
                            in_thinking = True
                            if segment_id is None:
                                segment_id = f"seg_{uuid.uuid4().hex[:10]}"
                                segment_started_at = time.perf_counter()
                                segment_stats = _reset_segment_stats()
                                yield sse_event(
                                    "segment_start",
                                    {
                                        "segmentId": segment_id,
                                        "status": "running",
                                        "startedAt": _now_iso(),
                                        "collapsible": True,
                                        "defaultCollapsed": False,
                                    },
                                )
                            thinking_step_id = f"step_{uuid.uuid4().hex[:10]}"
                            thinking_step_started_at = time.perf_counter()
                            segment_stats["thinkingCount"] += 1
                            yield sse_event(
                                "step_start",
                                {
                                    "segmentId": segment_id,
                                    "stepId": thinking_step_id,
                                    "stepType": "thinking",
                                    "title": "正在思考中",
                                    "startedAt": _now_iso(),
                                    "collapsible": True,
                                    "defaultCollapsed": False,
                                },
                            )
                            yield sse_event("thinking_start", {})
                        thinking_buffer += str(content or "")
                        if segment_id and thinking_step_id:
                            yield sse_event(
                                "step_delta",
                                {
                                    "segmentId": segment_id,
                                    "stepId": thinking_step_id,
                                    "delta": str(content or ""),
                                },
                            )
                        yield sse_event("thinking_delta", {"content": str(content or "")})

                    elif chunk_type == "text_delta":
                        if in_thinking:
                            in_thinking = False
                            if segment_id and thinking_step_id:
                                yield sse_event(
                                    "step_end",
                                    {
                                        "segmentId": segment_id,
                                        "stepId": thinking_step_id,
                                        "status": "completed",
                                        "durationMs": _duration_ms(thinking_step_started_at),
                                        "outputPreview": "思考完成",
                                    },
                                )
                                thinking_step_id = None
                            yield sse_event("thinking_end", {})
                        if segment_id is not None:
                            yield sse_event(
                                "segment_end",
                                {
                                    "segmentId": segment_id,
                                    "status": "completed",
                                    "durationMs": _duration_ms(segment_started_at),
                                    **segment_stats,
                                    "endedAt": _now_iso(),
                                    "collapsible": True,
                                    "defaultCollapsed": True,
                                },
                            )
                            segment_id = None
                            segment_stats = {}
                        accumulated_text += str(content or "")
                        # Stream text immediately — with native tool_calls,
                        # text and tool_calls are mutually exclusive
                        clean = str(content or "")
                        # Strip leaked XML tool-call artifacts (reasoning_effort max side-effect)
                        if clean.strip().startswith("<") and any(tag in clean for tag in ("</invoke>", "<invoke", "</tool_calls>", "<tool_calls>", "<parameter")):
                            import re
                            clean = re.sub(r'</?tool_calls>', '', clean)
                            clean = re.sub(r'<invoke[^>]*>|</invoke>', '', clean)
                            clean = re.sub(r'<parameter[^>]*/?>', '', clean)
                            if not clean.strip():
                                continue
                        yield sse_event("text_delta", {"content": clean})

                    elif chunk_type == "usage":
                        usage = chunk.get("usage")
                        if usage:
                            if segment_stats is not None:
                                segment_stats["totalTokens"] = int(
                                    usage.get("input_tokens", 0) or 0
                                ) + int(usage.get("output_tokens", 0) or 0)
                            yield sse_event(
                                "context_usage",
                                {
                                    "input_tokens": usage.get("input_tokens", 0),
                                    "output_tokens": usage.get("output_tokens", 0),
                                },
                            )

                    elif chunk_type == "tool_call_delta":
                        # Stream the tool-call JSON as the model composes it, before
                        # the call is assembled/executed. Purely additive: a live
                        # preview only; the full arguments still render in the tool
                        # step/card once finish_reason == "tool_calls".
                        for frag in (chunk.get("tool_calls") or []):
                            fn = frag.get("function") or {}
                            args_delta = fn.get("arguments") or ""
                            name_delta = fn.get("name") or ""
                            if not args_delta and not name_delta:
                                continue
                            yield sse_event(
                                "tool_call_delta",
                                {
                                    "index": frag.get("index", 0),
                                    "call_id": frag.get("id", "") or "",
                                    "tool": name_delta,
                                    "argsDelta": args_delta,
                                },
                            )

                    elif chunk_type == "done":
                        if content and isinstance(content, dict) and content.get("error"):
                            runtime_final_status = RuntimeStatus.FAILED.value
                            runtime_end_reason = RuntimeEndReason.PROVIDER_ERROR.value
                            runtime_error = {
                                "code": str(content.get("code") or "MODEL_STREAM_ERROR"),
                                "message": str(content["error"]),
                            }
                            if runtime_handle is not None and runtime_step_id is not None:
                                await runtime_service.end_step(
                                    runtime_handle,
                                    runtime_step_id,
                                    status=RuntimeStatus.FAILED.value,
                                    finish_reason=RuntimeEndReason.PROVIDER_ERROR.value,
                                    error=runtime_error,
                                )
                                runtime_step_id = None
                            if in_thinking:
                                in_thinking = False
                                yield sse_event("thinking_end", {})
                            yield sse_event(
                                "error",
                                {
                                    "detail": str(content["error"]),
                                    "code": str(content.get("code") or "MODEL_STREAM_ERROR"),
                                    "recoverable": True,
                                    "stage": "model_stream",
                                },
                            )
                            return
                        # Check for native tool_calls assembled by the adapter
                        tc = chunk.get("tool_calls")
                        if tc:
                            native_tool_calls = tc
                        break

                if in_thinking:
                    if segment_id and thinking_step_id:
                        yield sse_event(
                            "step_end",
                            {
                                "segmentId": segment_id,
                                "stepId": thinking_step_id,
                                "status": "completed",
                                "durationMs": _duration_ms(thinking_step_started_at),
                                "outputPreview": "思考完成",
                            },
                        )
                        thinking_step_id = None
                    yield sse_event("thinking_end", {})

                if not native_tool_calls and not accumulated_text.strip():
                    if round_num > 0 and empty_response_retries < 2:
                        if runtime_handle is not None and runtime_step_id is not None:
                            await runtime_service.end_step(
                                runtime_handle,
                                runtime_step_id,
                                status=RuntimeStatus.INTERRUPTED.value,
                                finish_reason="empty_response_retry",
                            )
                            runtime_step_id = None
                        empty_response_retries += 1
                        context.messages.append(
                            MessageBlock(
                                role="user",
                                content=(
                                    "[Runtime auto-resume] The previous provider stream ended "
                                    "without visible text or tool calls after tool results were "
                                    "added. Continue from the latest tool results. If enough work "
                                    "is complete, produce the user-facing answer; otherwise choose "
                                    "one safe next tool call."
                                ),
                            )
                        )
                        yield sse_event(
                            "context_status",
                            {
                                **self._context_status_payload(
                                    context,
                                    phase="auto_resume_after_empty_model_response",
                                ),
                                "summary": "模型空响应后已自动续接，无需用户发送 continue。",
                                "autoResumeAttempt": empty_response_retries,
                            },
                        )
                        continue
                    runtime_final_status = RuntimeStatus.FAILED.value
                    runtime_end_reason = RuntimeEndReason.EMPTY_MODEL_RESPONSE.value
                    runtime_error = {
                        "code": "EMPTY_MODEL_RESPONSE",
                        "message": "Provider ended without text or tool calls.",
                    }
                    if runtime_handle is not None and runtime_step_id is not None:
                        await runtime_service.end_step(
                            runtime_handle,
                            runtime_step_id,
                            status=RuntimeStatus.FAILED.value,
                            finish_reason=RuntimeEndReason.EMPTY_MODEL_RESPONSE.value,
                            error=runtime_error,
                        )
                        runtime_step_id = None
                    yield sse_event(
                        "error",
                        {
                            "detail": (
                                "模型本轮没有返回文本或工具调用。通常发生在工具结果刚写入后 provider "
                                "提前结束流，工作流需要从当前上下文继续。"
                            ),
                            "code": "EMPTY_MODEL_RESPONSE",
                            "recoverable": True,
                            "stage": "post_tool_model_round" if round_num > 0 else "model_round",
                        },
                    )
                    return

                # --- Decide: tool calls or final text? ---
                if native_tool_calls:
                    # --- Tool execution path ---
                    # 1. Yield loading state immediately so frontend shows "running"
                    for tc in native_tool_calls:
                        fn = tc.get("function", {})
                        raw_args = fn.get("arguments", "{}")
                        try:
                            args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                        except json.JSONDecodeError:
                            args = {}
                        if segment_id is None:
                            segment_id = f"seg_{uuid.uuid4().hex[:10]}"
                            segment_started_at = time.perf_counter()
                            segment_stats = _reset_segment_stats()
                            yield sse_event(
                                "segment_start",
                                {
                                    "segmentId": segment_id,
                                    "status": "running",
                                    "startedAt": _now_iso(),
                                    "collapsible": True,
                                    "defaultCollapsed": False,
                                },
                            )
                        call_id = str(tc.get("id", "") or f"call_{uuid.uuid4().hex[:8]}")
                        tool_name = str(fn.get("name", ""))
                        step_id = f"step_{call_id}"
                        tool_step_ids[call_id] = step_id
                        tool_step_started_at[call_id] = time.perf_counter()
                        _bump_tool_stats(tool_name)
                        title, subtitle = _tool_title(tool_name, args)
                        yield sse_event(
                            "step_start",
                            {
                                "segmentId": segment_id,
                                "stepId": step_id,
                                "stepType": _tool_step_type(tool_name),
                                "title": title,
                                "subtitle": subtitle,
                                "toolName": tool_name,
                                "toolCallId": call_id,
                                "startedAt": _now_iso(),
                                "collapsible": True,
                                "defaultCollapsed": False,
                                "inputPreview": json.dumps(args, ensure_ascii=False)[:1000],
                            },
                        )
                        yield sse_event(
                            "tool_call_start",
                            {
                                "call_id": call_id,
                                "tool": tool_name,
                                "arguments": args,
                            },
                        )

                    # 2. Record intent BEFORE any handler can perform a side effect.
                    # The returned ids are used for exactly-once settlement below.
                    if runtime_handle is not None:
                        await runtime_service.append_event(
                            runtime_handle,
                            "tool_batch_started",
                            {
                                "call_count": len(native_tool_calls),
                                "call_ids": [
                                    str(item.get("id") or "") for item in native_tool_calls
                                ],
                                "tool_names": [
                                    str((item.get("function") or {}).get("name") or "")
                                    for item in native_tool_calls
                                ],
                            },
                            step_id=runtime_step_id,
                        )
                    tool_record_ids = await self._record_tool_calls_started(
                        conversation_id,
                        native_tool_calls,
                        fence=runtime_handle.fence if runtime_handle is not None else None,
                    )

                    # Execute tools (may take time, but frontend already shows spinners)
                    tool_results = await self._execute_native_tool_calls(
                        conversation_id,
                        context,
                        native_tool_calls,
                        workspace_id=workspace_id,
                        workspace_path=workspace_path,
                        permission_mode=permission_mode,
                        directory_access_mode=directory_access_mode,
                    )

                    # Confirmation gates are placeholders, not completed calls.
                    # Pause immediately, then replace each placeholder with the
                    # result of replaying its exact pending call. This keeps the
                    # original native tool_call paired with one truthful result.
                    for result_index, result in enumerate(tool_results):
                        if not result.requires_confirmation:
                            continue
                        interaction = (
                            result.result.get("interaction", {})
                            if isinstance(result.result, dict)
                            else {}
                        )
                        if not isinstance(interaction, dict) or not interaction:
                            continue

                        self.set_waiting(conversation_id, interaction)
                        if runtime_handle is not None:
                            await runtime_service.set_status(
                                runtime_handle,
                                RuntimeStatus.WAITING_USER.value,
                                payload={
                                    "interaction_id": interaction.get("id", ""),
                                    "type": interaction.get("type", "request_approval"),
                                    "title": interaction.get("title", ""),
                                    "description": interaction.get("description", ""),
                                    "options": interaction.get("options", []),
                                    "payload": interaction.get("payload"),
                                },
                            )
                        yield sse_event(
                            "interaction_required",
                            {
                                "interaction_id": interaction.get("id", ""),
                                "type": interaction.get("type", ""),
                                "title": interaction.get("title", ""),
                                "description": interaction.get("description", ""),
                                "options": interaction.get("options", []),
                                "payload": interaction.get("payload"),
                            },
                        )
                        yield sse_event(
                            "agent_paused",
                            {"reason": interaction.get("type", "request_approval")},
                        )
                        pause_event = self._pause_events.get(conversation_id)
                        if pause_event:
                            await pause_event.wait()
                        if stop_event.is_set():
                            runtime_final_status = RuntimeStatus.CANCELLED.value
                            runtime_end_reason = RuntimeEndReason.INTERACTION_CANCELLED.value
                            yield sse_event("aborted", {"reason": "interaction_cancelled"})
                            return

                        answered_interaction = self.get_interaction(conversation_id) or interaction
                        response = answered_interaction.get("response", {})
                        if not isinstance(response, dict):
                            response = {}
                        yield sse_event(
                            "agent_resumed",
                            {
                                "choice": response.get("choice", ""),
                                "message": response.get("message", ""),
                            },
                        )
                        if runtime_handle is not None:
                            await runtime_service.set_status(
                                runtime_handle,
                                RuntimeStatus.RUNNING.value,
                                payload={"resumed_from": "request_approval"},
                            )
                        self._interactions.pop(conversation_id, None)
                        resolved = await self._execute_approved_pending_tool(
                            conversation_id=conversation_id,
                            interaction=interaction,
                            response=response,
                            workspace_id=workspace_id,
                            workspace_path=workspace_path,
                            permission_mode=permission_mode,
                            directory_access_mode=directory_access_mode,
                        )
                        tool_results[result_index] = resolved
                        if resolved.metadata.get("approved_execution"):
                            self._record_budget_result(conversation_id, resolved)
                            self._record_dup_result(conversation_id, resolved)
                            self._record_recent_call(
                                conversation_id,
                                resolved.tool_name,
                                resolved.arguments,
                                skipped=False,
                            )

                    # 2b. Settle the pre-existing execution records.
                    await self._settle_tool_calls(
                        conversation_id,
                        native_tool_calls,
                        tool_results,
                        tool_record_ids,
                    )
                    if runtime_handle is not None:
                        await runtime_service.append_event(
                            runtime_handle,
                            "tool_batch_settled",
                            {
                                "call_count": len(tool_results),
                                "call_ids": [item.call_id for item in tool_results],
                                "succeeded": sum(1 for item in tool_results if item.success),
                                "failed": sum(1 for item in tool_results if not item.success),
                                "results": [
                                    {
                                        "call_id": item.call_id,
                                        "tool_name": item.tool_name,
                                        "status": item.status
                                        or ("succeeded" if item.success else "failed"),
                                        "error_code": item.error_code,
                                        "retryable": item.retryable,
                                        "presentation": item.presentation,
                                        "result_fields": self._runtime_projection_fields(item),
                                        "stored_tool_result_id": item.metadata.get(
                                            "stored_tool_result_id"
                                        ),
                                    }
                                    for item in tool_results
                                ],
                            },
                            step_id=runtime_step_id,
                        )

                    # 2c. load_mode 只改 mode_registry 的已加载集合；本次 run 的 context
                    # 是启动时一次性构建的，必须原地刷新 tools schema + 系统提示词，
                    # 新模式的工具才能在同一次 run 的后续回合被真正调用。
                    if any(r.tool_name == "load_mode" and r.success for r in tool_results):
                        self._refresh_context_after_mode_load(conversation_id, context)

                    # 3. Send results to frontend
                    for result in tool_results:
                        step_id = tool_step_ids.get(result.call_id, f"step_{result.call_id}")
                        duration_ms = (
                            result.execution_time_ms
                            if result.execution_time_ms is not None
                            else _duration_ms(tool_step_started_at.get(result.call_id, time.perf_counter()))
                        )
                        result_skipped = bool(
                            result.metadata.get("budget_skipped")
                            or (isinstance(result.result, dict) and result.result.get("skipped"))
                        )
                        yield sse_event(
                            "step_end",
                            {
                                "segmentId": segment_id,
                                "stepId": step_id,
                                "status": "skipped" if result_skipped else ("completed" if result.success else "failed"),
                                "durationMs": duration_ms,
                                "outputPreview": self._preview_tool_result(result),
                                "metadata": {
                                    "toolName": result.tool_name,
                                    "toolCallId": result.call_id,
                                    **(
                                        {"result": self._frontend_tool_result(result)}
                                        if result.tool_name
                                        in {
                                            "git_status",
                                            "git_diff",
                                            "git_history",
                                            "set_todo_list",
                                            "browser_open",
                                            "browser_snapshot",
                                            "browser_action",
                                        }
                                        or self._is_artifact_skill_result(result)
                                        or result_skipped
                                        or not result.success
                                        # 非白名单的成功结果也要留痕（截断预览），
                                        # 否则持久化/导出里只剩一句"执行完成"。
                                        else {
                                            "result_preview": json.dumps(
                                                result.result, ensure_ascii=False, default=str
                                            )[:2000]
                                        }
                                    ),
                                },
                                "error": result.error_message if not result.success else None,
                            },
                        )
                        if not result.success and segment_stats:
                            segment_stats["errorCount"] += 1
                        yield sse_event(
                            "tool_result",
                            {
                                "call_id": result.call_id,
                                "tool": result.tool_name,
                                "success": result.success,
                                "result": self._frontend_tool_result(result),
                                "error": (
                                    result.error_message if not result.success else None
                                ),
                                "duration_ms": result.execution_time_ms,
                            },
                        )
                        if (
                            result.success
                            and isinstance(result.result, dict)
                            and result.result.get("open_artifact")
                        ):
                            artifact = result.result.get("artifact")
                            if isinstance(artifact, dict):
                                yield sse_event(
                                    "artifact_open",
                                    {
                                        "call_id": result.call_id,
                                        "workspace_id": workspace_id or conversation_id,
                                        "artifact": {
                                            **artifact,
                                            "sourceToolCallId": result.call_id,
                                        },
                                    },
                                )

                    # 4. Check for interaction-required tools (ask_user_question,
                    # request_approval). Several may appear in one batch — the first
                    # pauses now, the rest queue and are asked one-by-one as each is
                    # answered. Every interaction tool_call already got a placeholder
                    # tool response above, so the tool_calls↔tool_results pairing
                    # stays intact; the real answers arrive as injected user messages.
                    pending_interactions = [
                        result.result.get("interaction", {})
                        for result in tool_results
                        if isinstance(result.result, dict) and result.result.get("interaction_required")
                    ]
                    if pending_interactions:
                        self.set_waiting(conversation_id, pending_interactions[0])
                        if len(pending_interactions) > 1:
                            self._interaction_queue[conversation_id] = pending_interactions[1:]
                        if segment_id is not None:
                            yield sse_event(
                                "segment_end",
                                {
                                    "segmentId": segment_id,
                                    "status": "waiting_user",
                                    "durationMs": _duration_ms(segment_started_at),
                                    **segment_stats,
                                    "endedAt": _now_iso(),
                                    "collapsible": True,
                                    "defaultCollapsed": False,
                                },
                            )
                            segment_id = None
                            segment_stats = {}

                    if segment_id is not None:
                        yield sse_event(
                            "segment_end",
                            {
                                "segmentId": segment_id,
                                "status": "completed" if segment_stats.get("errorCount", 0) == 0 else "failed",
                                "durationMs": _duration_ms(segment_started_at),
                                **segment_stats,
                                "endedAt": _now_iso(),
                                "collapsible": True,
                                "defaultCollapsed": True,
                            },
                        )
                        segment_id = None
                        segment_stats = {}

                    # 5. Feed results back as native tool-response messages
                    context = await self._update_context_with_native_results(
                        context, native_tool_calls, tool_results, thinking_buffer
                    )
                    if runtime_handle is not None and runtime_step_id is not None:
                        await runtime_service.end_step(
                            runtime_handle,
                            runtime_step_id,
                            status=RuntimeStatus.COMPLETED.value,
                            finish_reason="tool_calls",
                        )
                        runtime_step_id = None
                    yield sse_event(
                        "context_status",
                        self._context_status_payload(
                            context,
                            phase="tool_results_appended",
                            tool_results=tool_results,
                        ),
                    )
                    # 统计"纯工具轮"：本轮若没产出任何用户可见文字，计入连续静默轮数；
                    # 一旦模型对用户说了话就清零。供尾部"播报进展"升级提示判断。
                    if accumulated_text.strip():
                        rounds_since_user_text = 0
                    else:
                        rounds_since_user_text += 1
                    # 长任务里是否在维护任务列表：本轮成功调用 set_todo_list 就清零，
                    # 否则累加；持续偏高会在尾部逐级催设置任务列表。
                    if any(
                        getattr(r, "tool_name", "") == "set_todo_list" and getattr(r, "success", False)
                        for r in (tool_results or [])
                    ):
                        rounds_since_todo = 0
                    else:
                        rounds_since_todo += 1

                    # Continue to next round — model will synthesize answer OR pause for user
                    exhausted_after_tools = True
                    continue

                else:
                    # --- Final text response ---
                    # Text was already streamed inline; just break
                    if runtime_handle is not None and runtime_step_id is not None:
                        await runtime_service.end_step(
                            runtime_handle,
                            runtime_step_id,
                            status=RuntimeStatus.COMPLETED.value,
                            finish_reason="stop",
                        )
                        runtime_step_id = None
                    break
            if exhausted_after_tools:
                runtime_final_status = RuntimeStatus.FAILED.value
                runtime_end_reason = RuntimeEndReason.MAX_ROUNDS.value
                runtime_error = {
                    "code": "MAX_ROUNDS_EXHAUSTED",
                    "message": f"Agent exhausted {self.config.max_rounds} rounds.",
                }
                yield sse_event(
                    "error",
                    {
                        "detail": (
                            f"已连续执行 {self.config.max_rounds} 个回合仍未给出最终回复，"
                            "为防止失控已暂停。最后一轮的工具结果已写入上下文——"
                            "如果任务还没完成，回复『继续』即可接着做。"
                            + self._stall_snapshot(conversation_id)
                        ),
                        "code": "MAX_ROUNDS_EXHAUSTED",
                        "recoverable": True,
                        "stage": "post_tool_model_round",
                    },
                )
                return
            # End message
            runtime_final_status = RuntimeStatus.COMPLETED.value
            runtime_end_reason = RuntimeEndReason.COMPLETED.value
            runtime_error = None
            yield sse_event("message_end", {"rounds": round_num + 1})
        except asyncio.CancelledError:
            runtime_final_status = RuntimeStatus.INTERRUPTED.value
            runtime_end_reason = RuntimeEndReason.PROCESS_INTERRUPTED.value
            runtime_error = {
                "code": "TASK_CANCELLED",
                "message": "The worker task was cancelled before normal settlement.",
            }
            raise
        except Exception as e:
            logger.error(
                f"Agent loop error: {e}",
                extra={"conversation_id": conversation_id},
                exc_info=True,  # capture the traceback — AGENT_LOOP_ERROR was
                # unlogged/undiagnosable without this (only the bare message reached logs).
            )
            code = (
                "CONTEXT_LIMIT_EXCEEDED"
                if isinstance(e, ContextLimitExceededError)
                else "AGENT_LOOP_ERROR"
            )
            runtime_final_status = RuntimeStatus.FAILED.value
            runtime_end_reason = (
                RuntimeEndReason.CONTEXT_LIMIT.value
                if isinstance(e, ContextLimitExceededError)
                else RuntimeEndReason.RUNTIME_ERROR.value
            )
            runtime_error = {"code": code, "message": str(e)}
            yield sse_event("error", {"detail": str(e), "code": code})

        finally:
            if runtime_handle is not None and runtime_step_id is not None:
                try:
                    await runtime_service.end_step(
                        runtime_handle,
                        runtime_step_id,
                        status=RuntimeStatus.INTERRUPTED.value,
                        finish_reason=runtime_end_reason,
                        error=runtime_error,
                    )
                except Exception as exc:  # stale fences are logged, never masked
                    logger.warning("Could not settle active runtime step: %s", exc)
            runtime_heartbeat_stop.set()
            if runtime_heartbeat_task is not None:
                try:
                    await runtime_heartbeat_task
                except asyncio.CancelledError:
                    pass
                except Exception as exc:
                    logger.warning("Runtime heartbeat ended with error: %s", exc)
            if runtime_handle is not None:
                try:
                    await runtime_service.end_turn(
                        runtime_handle,
                        status=runtime_final_status,
                        end_reason=runtime_end_reason,
                        error=runtime_error,
                    )
                except Exception as exc:
                    logger.warning("Could not settle durable runtime turn: %s", exc)
            await adapter.close()
            self._active_loops.pop(conversation_id, None)
            # Don't leak a half-drained interaction queue into the next run.
            self._interaction_queue.pop(conversation_id, None)

    async def stop(self, conversation_id: str) -> None:
        """Stop a running agent loop.

        Args:
            conversation_id: Conversation to stop.
        """
        stop_event = self._active_loops.get(conversation_id)
        if stop_event:
            stop_event.set()
            logger.info(f"Stop signal sent to conversation: {conversation_id}")

    def is_running(self, conversation_id: str) -> bool:
        """Check if an agent loop is running for a conversation."""
        return conversation_id in self._active_loops

    @staticmethod
    def _budgeted_tool(tool_name: str) -> bool:
        return tool_name in {
            "research",
            "deep_research",
            "research_fetch",
            "research_search",
            "research_status",
            "web_fetch",
            "web_search",
            "open_artifact",
            "shell_command",
            "powershell",
            "cmd",
        }

    @staticmethod
    def _runtime_projection_fields(result: ToolCallResult) -> dict[str, Any]:
        """Keep only bounded, non-secret fields needed by host projections."""

        payload = result.result
        if not isinstance(payload, dict):
            return {}
        allowed = {
            "session_id",
            "status",
            "url",
            "title",
            "path",
            "kind",
            "count",
            "result_count",
            "results_count",
            "pages_fetched",
            "evidence_status",
            "degraded_mode",
            "skipped",
            "items",
        }
        output: dict[str, Any] = {}
        for key in allowed:
            value = payload.get(key)
            if value is None:
                continue
            if key == "items" and isinstance(value, list):
                output[key] = [
                    {
                        field: str(item.get(field) or "")[:300]
                        for field in ("id", "title", "status", "note")
                        if item.get(field) is not None
                    }
                    for item in value[:50]
                    if isinstance(item, dict)
                ]
            elif isinstance(value, (str, int, float, bool)):
                output[key] = value[:1000] if isinstance(value, str) else value
        return output

    @staticmethod
    def _budget_domain(tool_name: str, arguments: dict[str, Any]) -> str:
        if tool_name not in {"research_fetch", "web_fetch"}:
            return ""
        url = str(arguments.get("url") or "")
        try:
            return urlparse(url).netloc.lower()
        except Exception:
            return ""

    @staticmethod
    def _budget_failure_key(tool_name: str, arguments: dict[str, Any]) -> str:
        if tool_name == "open_artifact":
            return f"open_artifact:{str(arguments.get('path') or arguments.get('file_path') or '').strip().lower()}"
        if tool_name in {"shell_command", "powershell", "cmd"}:
            return f"{tool_name}:{str(arguments.get('command') or '').strip().lower()[:180]}"
        return tool_name

    @staticmethod
    def _budget_error_code(result: ToolCallResult) -> str:
        payload = result.result
        if isinstance(payload, dict):
            error = payload.get("error")
            if isinstance(error, dict):
                return str(error.get("code") or error.get("type") or error.get("message") or result.error_message or "TOOL_ERROR")
            if error:
                return str(error)[:80]
        return str(result.error_message or "TOOL_ERROR")[:80]

    def _budget_state(self, conversation_id: str) -> dict[str, Any]:
        return self._failure_budgets.setdefault(
            conversation_id,
            {
                "tool_failures": {},
                "domain_failures": {},
                "error_failures": {},
                "total_failures": 0,
                "degraded": False,
            },
        )

    def _budget_skip_reason(self, conversation_id: str, tool_name: str, arguments: dict[str, Any]) -> str | None:
        if not self._budgeted_tool(tool_name):
            return None
        state = self._budget_state(conversation_id)
        failure_key = self._budget_failure_key(tool_name, arguments)
        domain = self._budget_domain(tool_name, arguments)
        if state.get("degraded") and tool_name in {"research", "deep_research", "research_fetch"}:
            return "Research degraded mode is active after repeated fetch/extract failures. Use existing successful sources, summarize partial evidence, or ask the user before retrying."
        if int(state["tool_failures"].get(failure_key, 0)) >= 2:
            return f"{tool_name} target is paused after 2 repeated failures. Switch strategy instead of retrying the same path/command."
        if domain and int(state["domain_failures"].get(domain, 0)) >= 2:
            return f"Domain {domain} is skipped after 2 fetch/extract failures. Use another source or continue with available evidence."
        return None

    @staticmethod
    def _budget_skipped_result(call_id: str, tool_name: str, arguments: dict[str, Any], reason: str) -> ToolCallResult:
        return ToolCallResult(
            tool_name=tool_name,
            call_id=call_id,
            success=True,
            result={
                "success": True,
                "skipped": True,
                "degraded_mode": True,
                "reason": reason,
                "guidance": "Stop retrying this failed path. Summarize partial successful evidence or choose a genuinely different source/tool.",
            },
            execution_time_ms=0.0,
            arguments=arguments,
            tool_call_id=call_id,
            metadata={"budget_skipped": True, "arguments": arguments},
        )

    def _record_budget_result(self, conversation_id: str, result: ToolCallResult) -> None:
        if not self._budgeted_tool(result.tool_name):
            return
        if result.metadata.get("budget_skipped"):
            return
        state = self._budget_state(conversation_id)
        args = result.arguments or {}
        failure_key = self._budget_failure_key(result.tool_name, args)
        domain = self._budget_domain(result.tool_name, args)
        if result.success:
            state["tool_failures"][failure_key] = 0
            return

        state["total_failures"] = int(state.get("total_failures", 0)) + 1
        state["tool_failures"][failure_key] = int(state["tool_failures"].get(failure_key, 0)) + 1
        if domain:
            state["domain_failures"][domain] = int(state["domain_failures"].get(domain, 0)) + 1
        code = self._budget_error_code(result)
        state["error_failures"][code] = int(state["error_failures"].get(code, 0)) + 1
        if state["total_failures"] >= 5 or any(count >= 3 for count in state["error_failures"].values()):
            state["degraded"] = True

    # ── Duplicate identical-call guard (per-run futility detection) ─────

    def _run_tracker(self, conversation_id: str) -> dict[str, Any]:
        return self._run_call_tracker.setdefault(
            conversation_id, {"dups": {}, "recent": []}
        )

    @staticmethod
    def _dup_call_key(tool_name: str, arguments: dict[str, Any]) -> str:
        # description/timeout 是每次都会变的通用元参数，不参与"同一调用"的判定。
        canon = {
            k: v for k, v in (arguments or {}).items() if k not in {"description", "timeout"}
        }
        payload = json.dumps(canon, ensure_ascii=False, sort_keys=True, default=str)
        return f"{tool_name}:{hashlib.sha1(payload.encode('utf-8')).hexdigest()}"

    @staticmethod
    def _dup_result_hash(result: ToolCallResult) -> str:
        payload = json.dumps(
            {
                "success": result.success,
                "result": result.result,
                "error": result.error_message,
            },
            ensure_ascii=False,
            sort_keys=True,
            default=str,
        )
        return hashlib.sha1(payload.encode("utf-8")).hexdigest()

    def _dup_skip_reason(
        self,
        conversation_id: str,
        tool_name: str,
        arguments: dict[str, Any],
        available_tools: list[str],
    ) -> str | None:
        """Skip the 3rd consecutive identical call whose previous two results were
        identical — the model is stuck in a loop, not polling something that changes.

        Emitting a skip RESETS the key's counter: skipped calls never execute, so
        without the reset the counter could never observe a changed result and the
        key would be blocked for the rest of the run (breaking read-after-edit
        verification and legitimate polling). Net effect: at most every 3rd
        identical call is skipped, never a permanent block."""
        dups = self._run_tracker(conversation_id)["dups"]
        key = self._dup_call_key(tool_name, arguments)
        entry = dups.get(key)
        if not entry or int(entry.get("count", 0)) < 2:
            return None
        count = int(entry.get("count", 0))
        dups.pop(key, None)  # reset: the NEXT identical call executes and can observe change
        args_line = json.dumps(
            {k: v for k, v in (arguments or {}).items() if k not in {"description", "timeout"}},
            ensure_ascii=False,
            default=str,
        )[:200]
        return (
            f"重复调用防护：你正在第 {count + 1} 次用完全相同的参数调用 {tool_name}"
            f"（{args_line}），而前 {count} 次的结果完全相同、没有任何变化，"
            "本次调用已被跳过。如果你确实在等待某个状态变化，下一次相同调用会真正执行并重新检查；"
            "否则请换一个真正不同的行动。"
            f"当前实际可调用的工具：{', '.join(available_tools) or '(空)'}。"
            "如果你想用的工具不在这个列表里，用 load_mode 加载对应模式；"
            "如果没有合适的工具，直接把困难告诉用户。"
        )

    @staticmethod
    def _dup_skipped_result(
        call_id: str, tool_name: str, arguments: dict[str, Any], reason: str
    ) -> ToolCallResult:
        return ToolCallResult(
            tool_name=tool_name,
            call_id=call_id,
            success=True,
            result={
                "success": True,
                "skipped": True,
                "reason": reason,
                "guidance": "不要再原样重试。改变参数、换用其他工具、load_mode 加载所需模式，或直接向用户说明情况。",
            },
            execution_time_ms=0.0,
            arguments=arguments,
            tool_call_id=call_id,
            metadata={"budget_skipped": True, "duplicate_skipped": True, "arguments": arguments},
        )

    def _record_dup_result(self, conversation_id: str, result: ToolCallResult) -> None:
        if result.metadata.get("duplicate_skipped") or result.metadata.get("budget_skipped"):
            return
        dups = self._run_tracker(conversation_id)["dups"]
        key = self._dup_call_key(result.tool_name, result.arguments or {})
        result_hash = self._dup_result_hash(result)
        entry = dups.get(key)
        if entry and entry.get("result_hash") == result_hash:
            entry["count"] = int(entry.get("count", 0)) + 1
        else:
            # 结果变了（例如轮询到新状态）→ 计数重置，正常的重复轮询不受影响。
            dups[key] = {"result_hash": result_hash, "count": 1}

    def _record_recent_call(
        self, conversation_id: str, tool_name: str, arguments: dict[str, Any], skipped: bool
    ) -> None:
        recent = self._run_tracker(conversation_id)["recent"]
        recent.append(
            {
                "tool": tool_name,
                "args": json.dumps(
                    {k: v for k, v in (arguments or {}).items() if k not in {"description", "timeout"}},
                    ensure_ascii=False,
                    default=str,
                )[:120],
                "skipped": skipped,
            }
        )
        del recent[:-12]

    def _stall_snapshot(self, conversation_id: str) -> str:
        """Concrete state for the max-rounds breaker: last calls, repeat counts, todo."""
        tracker = self._run_call_tracker.get(conversation_id) or {}
        lines: list[str] = []
        recent = (tracker.get("recent") or [])[-3:]
        if recent:
            lines.append("最近的工具调用：")
            for item in recent:
                mark = "（已被重复防护跳过）" if item.get("skipped") else ""
                lines.append(f"- {item.get('tool')}({item.get('args')}){mark}")
        repeats = [
            (key.split(":", 1)[0], int(entry.get("count", 0)))
            for key, entry in (tracker.get("dups") or {}).items()
            if int(entry.get("count", 0)) >= 2
        ]
        if repeats:
            lines.append(
                "重复且结果未变的调用："
                + "、".join(f"{name}×{count}" for name, count in repeats)
            )
        try:
            todo = self._get_todo_reminder(conversation_id)
        except Exception:
            todo = ""
        if todo.strip():
            lines.append(todo.strip())
        return ("\n" + "\n".join(lines)) if lines else ""

    def _refresh_context_after_mode_load(
        self, conversation_id: str, context: "AgentContext"
    ) -> None:
        """load_mode 生效后原地刷新 context：重算 effective 工具 schema，并按
        ContextBuilder 同一条 PromptBuilder 路径重建 base 提示词（带模式规则块和
        [LOADED] 标记）；已累计的 context.messages 原样保留。"""
        from context.context_builder import (
            build_base_system_prompt,
            fetch_enabled_tool_definitions,
        )

        if context.prompt_suffix is None:
            # 显式 system_prompt override 路径：schema 本来就包含全部注册工具，
            # 提示词也不归 PromptBuilder 管——无需（也不能）刷新。
            return
        try:
            tool_defs = fetch_enabled_tool_definitions(conversation_id)
            tool_defs.sort(key=lambda t: t.get("name", ""))
            context.tools = [
                ToolDefinition(
                    name=t["name"],
                    description=t["description"],
                    parameters=t["parameters"],
                )
                for t in tool_defs
            ]
            base = build_base_system_prompt(
                conversation_id=conversation_id,
                model_id=context.model_id,
                profile_name=context.context_profile,
                chat_mode=context.chat_mode,
            )
            context.system_prompt = base + context.prompt_suffix
        except Exception as e:
            logger.warning(f"Context refresh after load_mode failed: {e}")

    # ------------------------------------------------------------------
    # Internal Methods
    # ------------------------------------------------------------------

    @staticmethod
    def _preview_tool_result(result: ToolCallResult) -> str:
        """Create a short semantic preview for UI step cards."""
        if not result.success:
            return result.error_message or f"{result.tool_name} failed"
        payload = result.result
        if isinstance(payload, dict):
            if result.tool_name == "read_artifact_skill" or payload.get("skill_result") or payload.get("artifact_skill"):
                files = payload.get("files_read") if isinstance(payload.get("files_read"), list) else []
                skill = str(payload.get("skill") or "skill")
                display = payload.get("display") if isinstance(payload.get("display"), dict) else {}
                family = str(payload.get("skill_family") or display.get("family") or "skill")
                return f"已读取 {family} skill: {skill} · {len(files)} files"
            if result.tool_name == "list_artifact_skills":
                skills = payload.get("skills") if isinstance(payload.get("skills"), dict) else {}
                return f"可用 artifact skills: {', '.join(sorted(skills.keys()))}"
            if payload.get("skipped"):
                return str(payload.get("reason") or "已跳过重复失败路径")[:500]
            if result.tool_name == "research_search":
                return f"{len(payload.get('results', []) or [])} results · {payload.get('timing_ms', 0)}ms"
            if result.tool_name == "research_fetch":
                status = payload.get("status") or ("success" if payload.get("success") else "failed")
                return f"{status} · {payload.get('title') or payload.get('url') or ''} · {payload.get('char_count', 0)} chars"
            if result.tool_name == "deep_research":
                return str(payload.get("summary") or f"{len(payload.get('sources', []) or [])} sources · evidence ready")
            if result.tool_name == "research":
                return str(payload.get("summary") or f"{len(payload.get('sources', []) or [])} sources · research workflow")
            if result.tool_name == "research_status":
                status = payload.get("status", {}).get("status") if isinstance(payload.get("status"), dict) else payload.get("status")
                return f"Research Core {status or 'unknown'}"
            if result.tool_name in {"image_search", "visual_asset_search"}:
                return f"{payload.get('count', 0)} image candidates · {payload.get('query') or ''}"
            if result.tool_name == "visual_asset_fetch":
                return f"saved image · {payload.get('path') or payload.get('asset_id') or ''}"
            if result.tool_name == "visual_asset_prepare":
                return f"prepared image · {payload.get('path') or ''} · {payload.get('width', '?')}x{payload.get('height', '?')}"
            if result.tool_name == "git_status":
                if not payload.get("is_git_repo"):
                    return str(payload.get("message") or "当前 Workspace 不是 Git 仓库")
                changed = sum(len(payload.get(key, []) or []) for key in ("staged", "modified", "untracked", "deleted", "conflicts"))
                branch = payload.get("branch") or "HEAD"
                return f"{branch} · {changed} modified" if changed else f"{branch} · Clean"
            if result.tool_name == "git_diff":
                return f"{payload.get('total_files', len(payload.get('files', []) or []))} files changed · +{payload.get('additions', 0)} -{payload.get('deletions', 0)}"
            if result.tool_name == "git_history":
                if payload.get("mode") == "blame":
                    return f"Blame · {len(payload.get('lines', []) or [])} lines"
                return f"最近 {len(payload.get('commits', []) or [])} 次提交"
            if payload.get("output"):
                return str(payload.get("output"))[:500]
            if payload.get("path"):
                return f"完成：{payload.get('path')}"
            if payload.get("count") is not None:
                return f"完成，共 {payload.get('count')} 项"
            if payload.get("success") is True:
                return "执行完成"
        if isinstance(payload, str):
            return payload[:500]
        return "执行完成"

    @staticmethod
    def _is_artifact_skill_result(result: ToolCallResult) -> bool:
        return (
            result.tool_name == "read_artifact_skill"
            and isinstance(result.result, dict)
            and bool(result.result.get("artifact_skill") or result.result.get("skill_result"))
        )

    @staticmethod
    def _frontend_tool_result(result: ToolCallResult) -> Any:
        """Return a UI-safe result payload without large skill bodies."""
        if not AgentLoop._is_artifact_skill_result(result):
            return result.result
        payload = result.result if isinstance(result.result, dict) else {}
        return {
            "success": payload.get("success", result.success),
            "skill_result": payload.get("skill_result", True),
            "skill_family": payload.get("skill_family"),
            "research_skill": payload.get("research_skill"),
            "artifact_skill": True,
            "skill": payload.get("skill"),
            "files_read": payload.get("files_read", []),
            "missing_files": payload.get("missing_files", []),
            "display": payload.get("display", {}),
            "model_guidance": payload.get("model_guidance"),
        }

    async def _build_context(
        self,
        conversation_id: str,
        user_input: str,
        model_id: str,
        resources: list[ResourceRef] | None,
        context_profile: str,
        system_prompt: str | None,
        chat_mode: str = "chat",
    ) -> "AgentContext":
        """Build agent context using ContextBuilder for budget-aware prompts.

        Only enabled tools get prompt blocks AND API schemas.
        Disabled tools are invisible to the model.
        """
        from agent.tool_registry import ToolRegistry
        from api.prompt import get_enabled_tools

        # Determine which tools are enabled
        enabled_names = get_enabled_tools() if system_prompt is None else []
        prompt_suffix: str | None = None
        # Allow explicit system_prompt override to bypass PromptBuilder
        if system_prompt:
            prompt = system_prompt
            enabled_names = list(ToolRegistry().list_all())
            history_messages = await self._get_conversation_history(conversation_id)
            messages = sanitize_model_messages(
                history_messages + [MessageBlock(role="user", content=user_input)]
            )
            registry = ToolRegistry()
            all_schemas = registry.list_for_json_schema()
            enabled_schemas = [
                t for t in all_schemas
                if t["function"]["name"] in enabled_names
            ]
        else:
            from context.context_builder import ContextBuilder

            builder = ContextBuilder()
            built = await builder.build(
                conversation_id=conversation_id,
                user_query=user_input,
                model_id=model_id,
                profile_name=context_profile,
                chat_mode=chat_mode,
            )
            prompt = self._append_resource_context(built.system_prompt, resources or [])
            # base(模式相关的提示词块) 在 full prompt 的最前面；记录 suffix，
            # load_mode 后只需重建 base、原样拼回 suffix 即可精确刷新提示词。
            base_prompt_chars = int(built.metadata.get("base_prompt_chars") or 0)
            if base_prompt_chars > 0:
                prompt_suffix = prompt[base_prompt_chars:]
            messages = []
            for msg in built.messages:
                if msg.get("role") == "system":
                    continue
                messages.append(
                    MessageBlock(
                        role=str(msg.get("role", "user")),
                        content=msg.get("content"),
                        thinking_content=msg.get("thinking_content"),
                        tool_calls=msg.get("tool_calls"),
                        tool_call_id=msg.get("tool_call_id"),
                    )
                )
            messages = sanitize_model_messages(messages)
            enabled_schemas = [
                item
                for item in built.tools
                if isinstance(item, dict) and isinstance(item.get("function"), dict)
            ]

        return AgentContext(
            messages=messages,
            system_prompt=prompt,
            tools=[
                ToolDefinition(
                    name=t["function"]["name"],
                    description=t["function"]["description"],
                    parameters=t["function"]["parameters"],
                )
                for t in enabled_schemas
            ],
            conversation_id=conversation_id,
            model_id=model_id,
            context_profile=context_profile,
            resources=resources or [],
            chat_mode=chat_mode,
            prompt_suffix=prompt_suffix,
            context_status=(
                {
                    "totalTokens": built.token_count,
                    "maxTokens": MAX_CONTEXT_TOKENS,
                    "usageRatio": built.metadata.get("usage_ratio", 0),
                    "components": built.components,
                    "messageCount": len(built.messages),
                    "toolCount": len(enabled_schemas),
                    "buildTimeMs": built.metadata.get("build_time_ms", 0),
                    "contextMemory": built.metadata.get("context_memory", {}),
                }
                if not system_prompt
                else {}
            ),
        )

    def _append_resource_context(self, system_prompt: str, resources: list[ResourceRef]) -> str:
        """Append uploaded file context to the system prompt."""
        if not resources:
            return system_prompt

        lines: list[str] = [
            "",
            "## Uploaded Files",
            "User uploaded files into the current workspace. Do not assume file contents.",
            "Use read_file, powershell/cmd, ipython, or other workspace tools to inspect files when needed.",
        ]

        for resource in resources:
            name = resource.original_name or resource.title or resource.workspace_path or resource.uri
            path = resource.workspace_path or resource.uri
            mime = resource.mime_type or 'unknown'
            size = f"{resource.size / 1024:.0f} KB" if hasattr(resource, 'size') and resource.size else ''
            lines.append(f"- {path}  ({mime}{', ' + size if size else ''})")

        return f"{system_prompt}\n" + "\n".join(lines)

    async def _execute_native_tool_calls(
        self,
        conversation_id: str,
        context: "AgentContext",
        native_tool_calls: list[dict],
        workspace_id: str | None = None,
        workspace_path: str | None = None,
        permission_mode: str = "full_access",
        directory_access_mode: str = "request_external",
    ) -> list[ToolCallResult]:
        """Execute native DeepSeek-format tool calls.

        Parses the native tool_calls format (with function.name + function.arguments)
        into ToolCallRequest objects and executes them.

        Returns results with arguments populated for frontend SSE events.
        """
        from agent.tool_executor import get_tool_executor

        executor = get_tool_executor()
        calls_with_args: list[tuple[dict, dict]] = []

        for tc in native_tool_calls:
            fn = tc.get("function", {})
            tool_name = fn.get("name", "")
            raw_args = fn.get("arguments", "{}")

            # Parse arguments (may be JSON string or dict)
            if isinstance(raw_args, str):
                try:
                    arguments = json.loads(raw_args)
                except json.JSONDecodeError:
                    arguments = {}
            else:
                arguments = raw_args if isinstance(raw_args, dict) else {}

            call_id = tc.get("id", str(uuid.uuid4()))
            calls_with_args.append((call_id, tool_name, arguments))

        requests: list[ToolCallRequest] = []
        skipped: dict[str, ToolCallResult] = {}
        available_tool_names = [t.name for t in context.tools]
        from agent.runtime_v2.scopes import resolve_agent_profile
        from agent.tool_registry import ToolRegistry

        registry = ToolRegistry()
        profile = resolve_agent_profile(context.chat_mode)
        for cid, name, args in calls_with_args:
            skip_reason = self._budget_skip_reason(conversation_id, name, args)
            if skip_reason:
                skipped[cid] = self._budget_skipped_result(cid, name, args, skip_reason)
                continue
            dup_reason = self._dup_skip_reason(conversation_id, name, args, available_tool_names)
            if dup_reason:
                skipped[cid] = self._dup_skipped_result(cid, name, args, dup_reason)
                continue
            materialized = registry.materialize(name)
            requests.append(
                ToolCallRequest(
                    tool_name=name,
                    arguments=args,
                    call_id=cid,
                    conversation_id=conversation_id,
                    workspace_id=workspace_id,
                    workspace_path=workspace_path,
                    permission_mode=permission_mode,
                    directory_access_mode=directory_access_mode,
                    allowed_tools=available_tool_names,
                    profile_id=profile.profile_id,
                    profile_version=profile.version,
                    registration_generation=(
                        materialized.generation if materialized is not None else 0
                    ),
                    registration_identity=(
                        materialized.identity if materialized is not None else ""
                    ),
                )
            )

        # If the model batches request_approval/ask_user_question with side-effect
        # tools, only run the interaction tools this round — otherwise siblings
        # complete before the user ever sees the approval card.
        interaction_names = {"request_approval", "ask_user_question"}
        interaction_reqs = []
        for request in requests:
            tool_definition = registry.get(request.tool_name)
            if request.tool_name in interaction_names or bool(
                tool_definition and tool_definition.requires_confirmation
            ):
                interaction_reqs.append(request)
        interaction_ids = {id(request) for request in interaction_reqs}
        other_reqs = [request for request in requests if id(request) not in interaction_ids]
        if interaction_reqs and other_reqs:
            executed_interaction = await executor.execute_batch(interaction_reqs)
            deferred = [
                ToolCallResult(
                    tool_name=r.tool_name,
                    call_id=r.call_id,
                    success=True,
                    result={
                        "success": False,
                        "deferred": True,
                        "error": (
                            "Deferred until the pending user interaction completes. "
                            "Re-issue this tool after approval if still needed."
                        ),
                    },
                    execution_time_ms=0.0,
                    arguments=r.arguments,
                    metadata={"deferred_for_interaction": True},
                )
                for r in other_reqs
            ]
            executed = list(executed_interaction) + deferred
        else:
            executed = await executor.execute_batch(requests) if requests else []
        executed_by_id = {result.call_id: result for result in executed}
        results = [
            skipped.get(cid) or executed_by_id[cid]
            for cid, _, _ in calls_with_args
            if cid in skipped or cid in executed_by_id
        ]

        # Attach arguments to results for frontend SSE notification
        arg_map = {cid: args for cid, _, args in calls_with_args}
        for r in results:
            r.arguments = arg_map.get(r.call_id, {})
            r.tool_call_id = r.call_id
            # Approval placeholders are not executions. Record only the
            # resolved result after the user answers the gate.
            if not r.requires_confirmation:
                self._record_budget_result(conversation_id, r)
                self._record_dup_result(conversation_id, r)
                self._record_recent_call(
                    conversation_id,
                    r.tool_name,
                    r.arguments,
                    skipped=bool(r.metadata.get("budget_skipped")),
                )

        return results

    async def _record_tool_calls_started(
        self,
        conversation_id: str,
        native_tool_calls: list[dict],
        *,
        fence: int | None = None,
    ) -> dict[str, uuid.UUID]:
        """Durably record every call before any side effect is allowed."""

        from db.models import Conversation, ToolCall as ToolCallModel
        from db.session import get_session_maker

        try:
            conv_uuid = uuid.UUID(conversation_id)
        except ValueError:
            return {}

        now = datetime.now(timezone.utc)
        rows: dict[str, uuid.UUID] = {}
        session_maker = get_session_maker()
        async with session_maker() as db:
            conversation = await db.get(Conversation, conv_uuid)
            tenant_id = conversation.user_id if conversation is not None else None
            for tc in native_tool_calls:
                fn = tc.get("function", {})
                tool_name = str(fn.get("name") or "unknown")
                call_id = str(tc.get("id") or f"call_{uuid.uuid4().hex[:12]}")
                raw_arguments = fn.get("arguments", {})
                if isinstance(raw_arguments, str):
                    try:
                        arguments = json.loads(raw_arguments)
                    except json.JSONDecodeError:
                        arguments = {"_invalid_json": raw_arguments[:12000]}
                else:
                    arguments = raw_arguments if isinstance(raw_arguments, dict) else {}

                from sqlalchemy import select

                existing = await db.scalar(
                    select(ToolCallModel)
                    .where(
                        ToolCallModel.conversation_id == conv_uuid,
                        ToolCallModel.external_call_id == call_id,
                    )
                    .order_by(ToolCallModel.created_at.desc())
                    .limit(1)
                )
                if existing is None:
                    existing = ToolCallModel(
                        conversation_id=conv_uuid,
                        tenant_id=tenant_id,
                        external_call_id=call_id,
                        tool_name=tool_name,
                        arguments=arguments,
                        status="running",
                        started_at=now,
                        fence=fence,
                    )
                    db.add(existing)
                    await db.flush()
                rows[call_id] = existing.id
            await db.commit()
        return rows

    @staticmethod
    def _persistable_tool_payload(result: ToolCallResult) -> Any:
        if result.success:
            persisted_result = result.result
        elif isinstance(result.result, dict):
            persisted_result = {
                **result.result,
                "success": False,
                "error": result.error_message
                or result.result.get("error")
                or result.result.get("stderr")
                or result.result.get("hint"),
            }
        else:
            persisted_result = {
                "success": False,
                "error": result.error_message or "Tool failed without a structured result.",
                "result": result.result,
            }
        if result.tool_name == "expand_tool_result" and isinstance(persisted_result, dict):
            persisted_result = {
                "success": persisted_result.get("success", result.success),
                "tool_result_id": persisted_result.get("tool_result_id"),
                "tool_name": persisted_result.get("tool_name"),
                "expanded_for_context_builds": persisted_result.get("expanded_for_context_builds"),
            }
        if result.tool_name == "read_artifact_skill" and isinstance(persisted_result, dict):
            persisted_result = {
                "success": persisted_result.get("success", result.success),
                "skill_result": persisted_result.get("skill_result", True),
                "skill_family": persisted_result.get("skill_family"),
                "research_skill": persisted_result.get("research_skill"),
                "artifact_skill": True,
                "skill": persisted_result.get("skill"),
                "files_read": persisted_result.get("files_read", []),
                "missing_files": persisted_result.get("missing_files", []),
                "display": persisted_result.get("display", {}),
                "model_guidance": persisted_result.get("model_guidance"),
            }
        return persisted_result

    async def _settle_tool_calls(
        self,
        conversation_id: str,
        native_tool_calls: list[dict],
        tool_results: list[ToolCallResult],
        record_ids: dict[str, uuid.UUID] | None = None,
    ) -> None:
        """Settle calls that were recorded before execution.

        Args:
            conversation_id: Current conversation ID.
            native_tool_calls: Original tool call definitions from the model.
            tool_results: Executed results.
        """
        from agent.runtime_v2.tool_pipeline import normalize_tool_result
        from db.models import ToolCall as ToolCallModel
        from db.session import get_session_maker

        try:
            uuid.UUID(conversation_id)
        except ValueError:
            return

        if record_ids is None:
            record_ids = await self._record_tool_calls_started(
                conversation_id, native_tool_calls
            )

        session_maker = get_session_maker()
        async with session_maker() as db:
            for tc, result in zip(native_tool_calls, tool_results):
                call_id = str(tc.get("id") or result.call_id)
                row_id = record_ids.get(call_id)
                if row_id is None:
                    continue
                tool_call = await db.get(ToolCallModel, row_id)
                if tool_call is None:
                    continue
                now = datetime.now(timezone.utc)
                normalized = normalize_tool_result(result)
                normalized_stored = normalized.model_dump(
                    mode="json", exclude={"data"}
                )
                normalized_stored["data_ref"] = str(tool_call.id)
                if normalized.status.value == "succeeded":
                    persisted_status = "completed"
                elif normalized.status.value == "failed":
                    persisted_status = "failed"
                else:
                    persisted_status = normalized.status.value
                tool_call.status = persisted_status
                tool_call.result = self._persistable_tool_payload(result)
                tool_call.normalized_result = normalized_stored
                tool_call.error_code = (
                    normalized.error_code.value if normalized.error_code else None
                )
                tool_call.retryable = normalized.retryable
                tool_call.execution_time_ms = normalized.execution_time_ms
                tool_call.presentation = normalized.presentation.model_dump(mode="json")
                tool_call.completed_at = now
                result.metadata["stored_tool_result_id"] = str(tool_call.id)

            await db.commit()

    async def _persist_tool_calls(
        self,
        conversation_id: str,
        native_tool_calls: list[dict],
        tool_results: list[ToolCallResult],
    ) -> None:
        """Compatibility wrapper retained for older tests and extensions."""

        records = await self._record_tool_calls_started(
            conversation_id, native_tool_calls
        )
        await self._settle_tool_calls(
            conversation_id, native_tool_calls, tool_results, records
        )

    async def _update_context_with_native_results(
        self,
        context: "AgentContext",
        native_tool_calls: list[dict],
        tool_results: list[ToolCallResult],
        thinking_content: str = "",
    ) -> "AgentContext":
        """Update context using native tool-call messages.

        Per DeepSeek docs: for each tool call, add:
        1. An assistant message with the tool_calls array
        2. A tool-result message with role="tool", tool_call_id, content
        """
        # Add assistant message with native tool_calls
        context.messages.append(
            MessageBlock(
                role="assistant",
                content=None,
                thinking_content=thinking_content or "Tool calls prepared.",
                tool_calls=[
                    {
                        "id": tc["id"],
                        "type": "function",
                        "function": {
                            "name": tc["function"]["name"],
                            "arguments": tc["function"]["arguments"],
                        },
                    }
                    for tc in native_tool_calls
                ],
            )
        )

        # Add tool result messages
        for result in tool_results:
            raw_content = (
                result.result if result.success else {"error": result.error_message}
            )
            content = format_tool_result_for_context(
                raw_content,
                conversation_id=context.conversation_id,
                tool_name=result.tool_name,
                tool_result_id=str(
                    result.metadata.get("stored_tool_result_id") or result.call_id
                ),
                force_full=result.tool_name in {"expand_tool_result", "read_artifact_skill"},
            )
            context.messages.append(
                MessageBlock(
                    role="tool",
                    content=content,
                    tool_call_id=result.call_id,
                )
            )

        return context

    @staticmethod
    def _ensure_context_within_limit(context: "AgentContext", system_prompt: str | None) -> None:
        """Reject a model request instead of compressing or silently dropping history."""
        payload = {
            "system_prompt": system_prompt or "",
            "messages": [message.model_dump() for message in context.messages],
            "tools": [tool.model_dump() for tool in context.tools],
        }
        token_count = estimate_tokens(payload)
        if token_count > MAX_CONTEXT_TOKENS:
            raise ContextLimitExceededError(token_count)

    @staticmethod
    def _context_status_payload(
        context: "AgentContext",
        *,
        phase: str,
        tool_results: list[ToolCallResult] | None = None,
    ) -> dict[str, Any]:
        """Build a small frontend status event showing the context mechanism is active."""
        base = dict(context.context_status or {})
        payload_tokens = estimate_tokens(
            {
                "system_prompt": context.system_prompt,
                "messages": [message.model_dump() for message in context.messages],
                "tools": [tool.model_dump() for tool in context.tools],
            }
        )
        appended_results: list[dict[str, Any]] = []
        for result in tool_results or []:
            raw_content = result.result if result.success else {"error": result.error_message}
            raw_text = serialize_tool_result(raw_content)
            is_skill = result.tool_name == "read_artifact_skill"
            appended_results.append(
                {
                    "tool": result.tool_name,
                    "success": result.success,
                    "rawChars": len(raw_text),
                    "compressed": False if is_skill else len(raw_text) > TOOL_RESULT_MAX_CHARS,
                    "storedToolResultId": result.metadata.get("stored_tool_result_id"),
                }
            )
        components = base.get("components") if isinstance(base.get("components"), dict) else {}
        return {
            "phase": phase,
            "active": True,
            "mechanism": "Minimal Context + VCCS Recall Map",
            "summary": (
                "上下文已构建：原文保留，tool result 以头部 + 关键段 + 尾部压缩。"
                if phase == "context_built"
                else "工具结果已写入上下文；长结果会压缩显示，原文可用召回工具展开。"
            ),
            "totalTokens": int(base.get("totalTokens") or payload_tokens),
            "estimatedLiveTokens": payload_tokens,
            "maxTokens": int(base.get("maxTokens") or MAX_CONTEXT_TOKENS),
            "usageRatio": base.get("usageRatio") or round(payload_tokens / MAX_CONTEXT_TOKENS, 4),
            "components": components,
            "contextMemory": base.get("contextMemory") or {},
            "appendedToolResults": appended_results,
            "compressedToolResults": sum(1 for item in appended_results if item.get("compressed")),
            "messageCount": int(base.get("messageCount") or len(context.messages)),
            "toolCount": int(base.get("toolCount") or len(context.tools)),
            "buildTimeMs": base.get("buildTimeMs", 0),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    async def _update_context_with_results(
        self,
        context: "AgentContext",
        assistant_content: str,
        tool_results: list[ToolCallResult],
    ) -> "AgentContext":
        """Compatibility path for text/XML tool-call flows.

        Native tool calls use role="tool" messages. Older parser-driven flows
        feed a compact tool-result JSON block back as a user message.
        """
        context.messages.append(
            MessageBlock(
                role="assistant",
                content=assistant_content,
            )
        )
        payload = []
        for result in tool_results:
            raw_content = result.result if result.success else {"error": result.error_message}
            serialized = serialize_tool_result(raw_content)
            model_result: Any = raw_content
            if len(serialized) > TOOL_RESULT_MAX_CHARS or result.tool_name in {"expand_tool_result", "read_artifact_skill"}:
                model_result = format_tool_result_for_context(
                    raw_content,
                    conversation_id=context.conversation_id,
                    tool_name=result.tool_name,
                    tool_result_id=str(
                        result.metadata.get("stored_tool_result_id") or result.call_id
                    ),
                    force_full=result.tool_name in {"expand_tool_result", "read_artifact_skill"},
                )
            payload.append(
                {
                    "call_id": result.call_id,
                    "tool": result.tool_name,
                    "success": result.success,
                    "result": model_result,
                    "duration_ms": result.execution_time_ms,
                }
            )
        context.messages.append(
            MessageBlock(
                role="user",
                content=(
                    "Tool execution results:\n"
                    f"{json.dumps(payload, ensure_ascii=False, default=str)}\n\n"
                    "Use these results to continue the answer."
                ),
            )
        )
        return context

    async def _get_conversation_history(
        self, conversation_id: str
    ) -> list[MessageBlock]:
        """Get conversation history from the database."""
        import uuid as _uuid
        from db.models import Message as MessageModel
        from db.session import get_session_maker
        from sqlalchemy import select

        history: list[MessageBlock] = []
        try:
            conv_uuid = _uuid.UUID(conversation_id)
        except ValueError:
            return history

        session_maker = get_session_maker()
        async with session_maker() as db:
            q = (
                select(MessageModel)
                .where(MessageModel.conversation_id == conv_uuid)
                .order_by(MessageModel.created_at.asc())
            )
            rows = (await db.execute(q)).scalars().all()
            for m in rows:
                if m.role not in ("user", "assistant"):
                    continue
                text = ""
                if m.content and isinstance(m.content, list):
                    text = "".join(b.get("text", "") for b in m.content if b.get("type") == "text")
                if m.role == "assistant" and not text.strip() and m.thinking_content:
                    text = "[Historical assistant thinking checkpoint; no visible final text was stored.]"
                if not text.strip() and not m.thinking_content:
                    continue
                history.append(
                    MessageBlock(
                        role=m.role,
                        content=text,
                        thinking_content=m.thinking_content,
                    )
                )
        return history

    def _get_todo_reminder(self, conversation_id: str) -> str:
        """Weak reminder: inject current todo state from workspace/.agent/todo.json."""
        import json as _json
        from pathlib import Path as _Path
        from core.config import settings

        todo_path = _Path(settings.workspace_root) / conversation_id / ".agent" / "todo.json"
        if not todo_path.exists():
            return ""

        try:
            data = _json.loads(todo_path.read_text(encoding="utf-8"))
        except Exception:
            return ""

        items = data.get("items", [])
        if not items:
            return ""

        # Count statuses
        counts = {}
        for it in items:
            s = it.get("status", "todo")
            counts[s] = counts.get(s, 0) + 1

        pending = counts.get("todo", 0) + counts.get("doing", 0)
        done = counts.get("done", 0)
        blocked = counts.get("blocked", 0)

        lines = ["\n[Current Todo Status]"]
        if done > 0:
            lines.append(f"✅ {done} done")
        if pending > 0:
            lines.append(f"⏳ {pending} pending (todo/doing)")
        if blocked > 0:
            lines.append(f"🚫 {blocked} blocked")

        lines.append("Items:")
        for it in items[:8]:
            icon = {"done": "✅", "doing": "➡️", "blocked": "🚫"}.get(it["status"], "⬜")
            lines.append(f"  {icon} [{it['status']}] {it['title']}")

        if pending == 0 and done > 0:
            lines.append("\nAll items are done. If you are about to give a final summary, you may.")
        elif pending > 0:
            lines.append(f"\n{pending} item(s) still pending. Update todo status as you progress.")

        return "\n".join(lines) + "\n"

    def _default_system_prompt(self) -> str:
        """Get the default system prompt.

        CRITICAL: Tools are passed natively via the API tools parameter.
        DO NOT output <tool_calls>, <invoke>, or <parameter> XML in text.
        Just call the tools directly through function calling.
        """
        return (
            "You are a helpful AI assistant. You have tools available — "
            "call them directly through function calling, NOT by writing "
            "<tool_calls> or <invoke> XML in your text output. "
            "Never describe tool calls in text — just use them. "
            "After using a tool, synthesize results into a clear response."
        )


# ---------------------------------------------------------------------------
# Agent Context Dataclass
# ---------------------------------------------------------------------------


class AgentContext(BaseModel):
    """Context for a single agent loop iteration."""

    messages: list[MessageBlock]
    system_prompt: str
    tools: list[ToolDefinition]
    conversation_id: str = ""
    model_id: str = "deepseek-v4-pro"
    context_profile: str = "balanced"
    resources: list[ResourceRef] = Field(default_factory=list)
    context_status: dict[str, Any] = Field(default_factory=dict)
    # Prompt-refresh anchors (mid-run load_mode): chat_mode is what the original
    # build used; prompt_suffix is everything after the base (mode-dependent)
    # prompt block. None => built via explicit system_prompt override, no refresh.
    chat_mode: str = "chat"
    prompt_suffix: str | None = None
