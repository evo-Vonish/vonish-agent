"""Context Builder for Context OS v2.

Core assembly logic that constructs the complete LLM context each turn.

Assembly order (fixed):
    1. System Prompt (hash-deduplicated, stable)
    2. User Memory (recall, structured)
    3. Conversation Memory / Cycle Briefing
    4. Workspace File References (resource:// URI)
    5. Tool Definitions (alphabetically sorted)
    6. Recent Messages (Sacred Window — append-only)
    7. Current Query

Immutable message principle:
    - Messages are NEVER modified after creation.
    - We only APPEND new messages to the list.
    - Old messages may be DROPPED (e.g. in cycle advancement),
      but their content is never rewritten in-place.

Cache stability:
    - System Prompt: SHA-256 hash, only updated on real change
    - Tool Definitions: alphabetically sorted, stable positions
    - Messages: append-only, preserving prefix-cache alignment
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from typing import Any

from pydantic import BaseModel, Field

from core.logging import get_logger
from context.minimal_context import (
    MAX_CONTEXT_TOKENS,
    THINKING_RETENTION_TURNS,
    ContextLimitExceededError,
    apply_image_lifecycle,
    consume_expansion_build,
    estimate_tokens,
    format_tool_result_for_context,
)

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# ContextState — internal mutable state passed between build phases
# ---------------------------------------------------------------------------


class ContextState:
    """Mutable internal state for a single context build.

    This is NOT a Pydantic model because it is mutated heavily during
    the build pipeline. It is private to the builder.
    """

    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = []
        self.tool_results: list[dict[str, Any]] = []
        self.workspace_files: list[str] = []
        self.system_prompt_blocks: list[str] = []
        self.user_memory_text: str = ""
        self.cycle_briefing_text: str = ""
        self.workspace_refs_text: str = ""
        self.workspace_status_text: str = ""
        self.vccs_context_text: str = ""
        self.tool_defs_text: str = ""
        self.current_query: str = ""
        self.warnings: list[str] = []

    def to_dict(self) -> dict[str, Any]:
        return {
            "message_count": len(self.messages),
            "tool_result_count": len(self.tool_results),
            "workspace_file_count": len(self.workspace_files),
            "workspace_status": self.workspace_status_text,
        }


# ---------------------------------------------------------------------------
# BuiltContext — immutable output of the build process
# ---------------------------------------------------------------------------


class BuiltContext(BaseModel):
    """Result of building context for model input.

    This is the **immutable** output of ContextBuilder.build().
    All fields are derived; no mutable references escape.
    """

    messages: list[dict[str, Any]] = Field(
        default_factory=list,
        description="OpenAI-compatible message list (system + history + current query)",
    )
    system_prompt: str = Field(
        default="",
        description="Complete system prompt string",
    )
    system_prompt_hash: str = Field(
        default="",
        description="SHA-256 hash of the system prompt (for cache dedup)",
    )
    token_count: int = Field(
        default=0,
        description="Total estimated input token count",
    )
    components: dict[str, int] = Field(
        default_factory=dict,
        description="Per-component token usage {name: tokens}",
    )
    tools: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Active tool definitions (alphabetically sorted)",
    )
    profile_name: str = Field(default="balanced")
    model_id: str = Field(default="")
    warnings: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for logging and API responses."""
        return {
            "message_count": len(self.messages),
            "system_prompt_length": len(self.system_prompt),
            "system_prompt_hash": self.system_prompt_hash,
            "token_count": self.token_count,
            "components": self.components,
            "tool_count": len(self.tools),
            "profile": self.profile_name,
            "model_id": self.model_id,
            "warnings": self.warnings,
            "metadata": self.metadata,
        }


# ---------------------------------------------------------------------------
# ContextBuilder
# ---------------------------------------------------------------------------


class ContextBuilder:
    """Builds the complete model context from multiple sources.

    Implements the minimal context assembly pipeline:
        1. resolve_model_capability(model_id)
        2. select_context_profile(profile_name, model)
        3. Assemble blocks in fixed order
        4. Keep the full immutable conversation history
        5. Reduce only tool-result views
        6. Reject requests above the fixed 256k limit

    Message immutability:
        - We only APPEND to the messages list.
        - We NEVER rewrite existing message content in-place.
    """

    # Component priority for compression decisions (higher = keep longer)
    COMPONENT_PRIORITY: dict[str, int] = {
        "system_prompt": 100,
        "current_query": 95,
        "tool_definitions": 90,
        "recent_messages": 70,
        "user_memory": 60,
        "cycle_briefing": 55,
        "workspace_refs": 50,
        "workspace_chunks": 45,
        "tool_results": 40,
    }

    def __init__(self) -> None:
        """Initialize context builder with sub-components."""
        self._system_prompt_hash: str = ""
        self._cached_system_prompt: str = ""

    # ===================================================================
    # Main Build Method
    # ===================================================================

    async def build(
        self,
        conversation_id: str,
        user_query: str,
        model_id: str,
        profile_name: str = "balanced",
        chat_mode: str = "chat",
    ) -> BuiltContext:
        """Build complete context for model input.

        Pipeline:
            1. Resolve model capability
            2. Select context profile
            3. Calculate token usage
            4. Build each context block
            5. Reject context above the fixed limit
            6. Assemble final messages and return BuiltContext

        Args:
            conversation_id: Current conversation ID.
            user_query: User's current message text.
            model_id: Model identifier (e.g. 'deepseek-v4-pro').
            profile_name: Context profile name ('cheap', 'balanced', 'max').

        Returns:
            BuiltContext with assembled messages, system prompt, tools, and metadata.

        Raises:
            ValueError: If conversation_id or model_id is invalid.
        """
        t_start = time.perf_counter()

        if not conversation_id:
            raise ValueError("conversation_id is required")
        if not model_id:
            raise ValueError("model_id is required")

        # Step 1: Resolve model capability
        model = self._resolve_model_capability(model_id)

        # Step 2: Select profile + auto-scale for model
        profile = self._select_profile(profile_name, model)

        # Step 3: Calculate token budget
        from context.token_budget import calculate_token_budget

        budget = calculate_token_budget(profile, model)

        # Step 4: Build context blocks
        ctx = ContextState()
        ctx.current_query = user_query

        # 4a: System Prompt
        system_prompt = self._build_system_prompt(
            profile, model, conversation_id, chat_mode
        )
        ctx.system_prompt_blocks = [system_prompt]
        sys_tokens = self._estimate_tokens(system_prompt)
        budget.add_usage(sys_tokens)

        # 4b-4f: Build the independent context blocks CONCURRENTLY.
        # Each helper opens its own DB session / hits filesystem|git|recall and has
        # its own try/except (never raises), so gather is safe. This collapses six
        # sequential round-trips — whose SUM was the bulk of the pre-first-token
        # latency the user feels after sending a message — into a single slowest one.
        import asyncio

        (
            user_memory_text,
            briefing_text,
            ws_refs_text,
            workspace_status_text,
            vccs_context_text,
            recent_messages,
        ) = await asyncio.gather(
            self._build_user_memory(conversation_id, user_query, profile),
            self._build_cycle_briefing(conversation_id),
            self._build_workspace_refs(conversation_id, profile),
            self._build_workspace_status(conversation_id),
            self._build_vccs_context(conversation_id),
            self._fetch_recent_messages(conversation_id, profile),
        )

        # Token accounting (sync, cheap). add_usage is additive — order is irrelevant.
        ctx.user_memory_text = user_memory_text
        mem_tokens = self._estimate_tokens(user_memory_text)
        budget.add_usage(mem_tokens)

        ctx.cycle_briefing_text = briefing_text
        brief_tokens = self._estimate_tokens(briefing_text)
        budget.add_usage(brief_tokens)

        ctx.workspace_refs_text = ws_refs_text
        ws_tokens = self._estimate_tokens(ws_refs_text)
        budget.add_usage(ws_tokens)

        ctx.workspace_status_text = workspace_status_text
        workspace_status_tokens = self._estimate_tokens(workspace_status_text)
        budget.add_usage(workspace_status_tokens)

        ctx.vccs_context_text = vccs_context_text
        vccs_tokens = self._estimate_tokens(vccs_context_text)
        budget.add_usage(vccs_tokens)

        # 4e: Tool Definitions (sync, alphabetically sorted for cache stability)
        tool_defs = self._fetch_tool_definitions(conversation_id)
        tool_defs.sort(key=lambda t: t.get("name", ""))  # Stable alphabetical order
        ctx.tools = tool_defs
        tool_defs_text = self._format_tool_definitions(tool_defs)
        ctx.tool_defs_text = tool_defs_text
        tool_tokens = self._estimate_tokens(
            json.dumps(tool_defs, ensure_ascii=False, default=str)
        )
        budget.add_usage(tool_tokens)

        # 4f: Recent Messages (Sacred Window — append-only); fetched in the gather above.
        if recent_messages and recent_messages[-1].get("role") == "user":
            # chat_stream stores the user message before AgentLoop starts; the
            # current query is appended separately below, so drop that duplicate.
            if self._get_msg_content(recent_messages[-1]).strip() == user_query.strip():
                recent_messages = recent_messages[:-1]
        ctx.messages = recent_messages
        msg_tokens = sum(self._estimate_message_tokens(m) for m in recent_messages)
        budget.add_usage(msg_tokens)

        # 4g: Current Query
        query_tokens = self._estimate_tokens(user_query)
        budget.add_usage(query_tokens)

        # Step 5: Fixed-limit check. No message compression is performed.
        components: dict[str, int] = {
            "system_prompt": sys_tokens,
            "user_memory": mem_tokens,
            "cycle_briefing": brief_tokens,
            "workspace_refs": ws_tokens,
            "workspace_status": workspace_status_tokens,
            "context_memory_map": vccs_tokens,
            "tool_definitions": tool_tokens,
            "recent_messages": msg_tokens,
            "current_query": query_tokens,
        }

        budget_status = budget.check_budget()
        warnings: list[str] = []

        # Step 6: Final assembly
        # System prompt: deduplicate via hash
        full_system = self._assemble_system_prompt(
            base=system_prompt,
            user_memory=user_memory_text,
            cycle_briefing=briefing_text,
            workspace_refs=ws_refs_text,
            workspace_status=workspace_status_text,
            context_memory=vccs_context_text,
        )
        sys_hash = self._compute_hash(full_system)

        # Build final messages list: system prompt + recent messages + current query
        # IMPORTANT: we create NEW message dicts, never mutate the fetched ones
        final_messages: list[dict[str, Any]] = []

        # System prompt as first message
        if full_system:
            final_messages.append({"role": "system", "content": full_system})

        # Append recent messages (immutable, never modified in-place)
        for msg in ctx.messages:
            final_messages.append(dict(msg))  # Shallow copy for safety

        # Append current user query
        final_messages.append({"role": "user", "content": user_query})

        # Recalculate total tokens
        total_tokens = (
            self._estimate_tokens(full_system)
            + components["recent_messages"]
            + components["current_query"]
            + components["tool_definitions"]
        )
        if total_tokens > MAX_CONTEXT_TOKENS:
            raise ContextLimitExceededError(total_tokens)

        # Ensure tools are in stable alphabetical order
        tools_for_model = [{"type": "function", "function": t} for t in ctx.tools]

        t_end = time.perf_counter()
        build_time_ms = (t_end - t_start) * 1000

        metadata = {
            "conversation_id": conversation_id,
            "profile": profile.name,
            "model_id": model_id,
            "context_window": MAX_CONTEXT_TOKENS,
            "scaled": profile.name != profile_name,  # True if auto-scaling was applied
            "compression_level": "none",
            "build_time_ms": round(build_time_ms, 2),
            # full_system starts with the base block; AgentLoop uses this length to
            # split base from suffix when refreshing the prompt after load_mode.
            "base_prompt_chars": len(system_prompt),
            "message_count": len(final_messages),
            "sacred_window_messages": len(ctx.messages),
            "tool_count": len(tools_for_model),
            "usage_ratio": round(budget_status.usage_ratio, 4),
            "context_memory": {
                "active": bool(vccs_context_text.strip()),
                "tokens": vccs_tokens,
                "preview": "\n".join(
                    line.strip()
                    for line in vccs_context_text.splitlines()
                    if line.strip()
                )[:900],
                "policy": "raw_preserved_tool_results_head_key_tail",
                "thinking_retention_turns": THINKING_RETENTION_TURNS,
            },
        }

        logger.info(
            "Context built successfully",
            extra={
                "conversation_id": conversation_id,
                "total_tokens": total_tokens,
                "model_id": model_id,
                "profile": profile.name,
                "compression_level": "none",
                "build_time_ms": round(build_time_ms, 2),
            },
        )

        return BuiltContext(
            messages=final_messages,
            system_prompt=full_system,
            system_prompt_hash=sys_hash,
            token_count=total_tokens,
            components=components,
            tools=tools_for_model,
            profile_name=profile.name,
            model_id=model_id,
            warnings=warnings,
            metadata=metadata,
        )

    # ===================================================================
    # Profile & Model Resolution
    # ===================================================================

    def _resolve_model_capability(self, model_id: str):
        """Resolve model_id to ModelCapability via the global registry."""
        from context.model_capability import resolve_model_capability

        return resolve_model_capability(model_id)

    def _select_profile(self, profile_name: str, model):
        """Select a profile without model-aware trimming or compression."""
        from context.context_profile import get_profile

        return get_profile(profile_name)

    # ===================================================================
    # System Prompt (hash-deduplicated)
    # ===================================================================

    def _build_system_prompt(
        self, profile, model, conversation_id: str = "", chat_mode: str = "chat"
    ) -> str:
        """Build the system prompt block.

        Uses hash deduplication: if the prompt hasn't changed since
        the last build, the cached version is returned.

        Args:
            profile: ContextProfile.
            model: ModelCapability.

        Returns:
            System prompt string.
        """
        from agent.mode_registry import get_loaded_modes, effective_tools

        loaded = get_loaded_modes(conversation_id)
        try:
            from api.prompt import get_enabled_tools
            from prompt.prompt_builder import PromptBuilder

            enabled = effective_tools(loaded, set(get_enabled_tools()))
            prompt = PromptBuilder().build(
                enabled_tools=enabled,
                model_id=model.model_id,
                loaded_modes=loaded,
                chat_mode=chat_mode,
            ).content
        except Exception:
            prompt = (
                "You are an AI assistant with access to tools. "
                "Your goal is to help the user accomplish their tasks efficiently."
            )

        budget_guide = "\n".join(
            [
                "",
                "## Context Budget",
                f"- Profile: {profile.name}",
                f"- Model: {model.model_id} (fixed ctx: {MAX_CONTEXT_TOKENS:,})",
                f"- Max input tokens: {MAX_CONTEXT_TOKENS:,}",
                "- Conversation messages are not compressed or summarized.",
                f"- Thinking is retained for the latest {THINKING_RETENTION_TURNS} assistant turns.",
                "- Tool results are compressed by default as: head + selected key sections + tail.",
                "- read_artifact_skill results are skill instructions and stay fully visible to the model; the UI only shows a compact read summary.",
                "- The key sections are chosen from errors, evidence, summaries, paths, URLs, headings, citations, and query-relevant paragraphs.",
                "- The Context Memory Map is a structured recall map, not the full source text.",
                "- Use context_map before broad recall when you need to know what can be recalled.",
                "- Use custom_context_recall for exact tool results, chat messages, files, file ranges, grep results, shell output, diffs, constraints, plans, or artifacts.",
                "- custom_context_recall injects recalled content into active_recalled_context for its configured turns; use it before relying on hidden exact details.",
                "- Use focus_tool_results to expand specific stored outputs by id, tool name, status, latest count, or grep/query text.",
                "- Use expand_tool_result only when one exact complete stored result is required.",
                "- Use recall_maximum when constraints, chat, plans, and tool evidence should be broadly rebuilt; use CRAZY_for_tool_results only when all stored tool outputs must be fully visible.",
                "- Expansion windows expire after their configured context-build count; renew them only when full recall remains necessary.",
                "",
                "## Context Compression Awareness",
                "- Compressed summaries and indexes are maps. They do not replace raw source text.",
                "- Do not pretend you have read hidden raw content. Do not cite compressed summaries as sources.",
                "- Before code edits, recall exact file content or relevant file ranges.",
                "- Before final reports or factual claims, recall original evidence and source URLs.",
                "- Before complex debugging, recall detailed logs, relevant code, and prior failed tool results.",
                "",
                "## Tool Failure Recovery",
                "- A failed tool call is usually recoverable information, not a workflow failure.",
                "- After a tool fails, read its error, stderr, hint, path, status, and metadata; then choose a different concrete action.",
                "- Do not retry the same research URL/domain, artifact path, or shell command more than once unless new evidence changed the situation.",
                "- If a research pipeline is degraded, summarize successful partial evidence and clearly state limitations instead of repeatedly fetching failing pages.",
                "- If open_artifact says a file is missing, inspect the workspace/output directory and resolve the real filename before opening.",
                "- On Windows shell_command, use PowerShell-compatible commands. Prefer create_directories or Python pathlib for filesystem operations.",
                "- If enough work is already complete after tool results, produce the user-facing answer instead of waiting for the user to send continue.",
                "",
                "## Content-Type Recall Policy",
                "- user_constraints: highest priority. Obey pinned constraints even if other history is compressed.",
                "- tool_result_index: enough for orientation; recall exact output when details matter.",
                "- code/file indexes: structure is useful, but exact code is mandatory before edits.",
                "- shell/test/build summaries: enough for status; recall raw logs for root-cause analysis.",
                "- decision_log/task_state: use as working memory, not as proof of raw user wording.",
                "",
                "## Phase-Based Recall",
                "- Research phase: recall search evidence, source pages, browser snapshots, and research notes.",
                "- Coding phase: recall file reads, diffs, errors, shell outputs, and active files.",
                "- Validation phase: recall test results, build logs, and validation artifacts.",
                "- Writing/report phase: recall all supporting evidence; consider recall_maximum.",
                "- Delivery phase: recall user constraints and validation results.",
            ]
        )
        # The full recall/compression lecture is only useful once the recall tools
        # exist — gate it behind the `recall` mode; otherwise keep a slim note.
        if "recall" not in loaded:
            budget_guide = "\n".join(
                [
                    "",
                    "## Context Budget",
                    f"- Profile: {profile.name}",
                    f"- Model: {model.model_id} (fixed ctx: {MAX_CONTEXT_TOKENS:,})",
                    "- Conversation messages are not compressed or summarized.",
                    f"- Thinking is retained for the latest {THINKING_RETENTION_TURNS} assistant turns.",
                    "- Tool results are compressed by default as: head + selected key sections + tail.",
                    "- read_artifact_skill results stay fully visible to the model.",
                    "- For deep context recall (context_map, custom_context_recall, focus_tool_results, "
                    "expand_tool_result, recall_maximum), load the `recall` mode.",
                    "",
                    "## Tool Failure Recovery",
                    "- A failed tool call is usually recoverable information, not a workflow failure.",
                    "- After a tool fails, read its error, stderr, hint, path, status, and metadata; then choose a different concrete action.",
                    "- Do not retry the same research URL/domain, artifact path, or shell command more than once unless new evidence changed the situation.",
                    "- If a research pipeline is degraded, summarize successful partial evidence and clearly state limitations instead of repeatedly fetching failing pages.",
                    "- If open_artifact says a file is missing, inspect the workspace/output directory and resolve the real filename before opening.",
                    "- On Windows shell_command, use PowerShell-compatible commands. Prefer create_directories or Python pathlib for filesystem operations.",
                    "- If enough work is already complete after tool results, produce the user-facing answer instead of waiting for the user to send continue.",
                ]
            )
        # Dynamic runtime block: model identity / environment / conversation /
        # workspace, auto-detected. Probes are process-cached and the content is
        # byte-stable within a conversation (date is day-granular), so provider
        # prefix caching keeps hitting. Flows through the mid-run refresh path too.
        try:
            from prompt.runtime_context import build_runtime_context

            runtime_block = build_runtime_context(model, conversation_id, chat_mode)
        except Exception:
            runtime_block = ""

        prompt = f"{prompt}\n{runtime_block}\n{budget_guide}" if runtime_block else f"{prompt}\n{budget_guide}"

        # Hash deduplication
        prompt_hash = self._compute_hash(prompt)
        if prompt_hash == self._system_prompt_hash and self._cached_system_prompt:
            return self._cached_system_prompt

        self._system_prompt_hash = prompt_hash
        self._cached_system_prompt = prompt
        return prompt

    @staticmethod
    def _compute_hash(text: str) -> str:
        """Compute a 16-char SHA-256 hash for cache deduplication."""
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]

    # ===================================================================
    # Context Block Builders
    # ===================================================================

    async def _build_user_memory(self, conversation_id: str, query: str, profile) -> str:
        """Build user memory block via MemorySelector.recall().

        Args:
            conversation_id: Conversation ID.
            query: Current user query for relevance.
            profile: ContextProfile with memory_top_k.

        Returns:
            Formatted user memory text for system prompt.
        """
        try:
            from context.memory_selector import get_memory_selector

            selector = get_memory_selector()

            # Get user_id from conversation (simplified — in production, query DB)
            user_id = await self._get_conversation_user_id(conversation_id)
            if not user_id:
                return ""

            result = await selector.recall(
                user_id=user_id,
                query=query,
                profile=profile,
            )

            return result.format_for_context()

        except Exception as e:
            logger.warning(f"User memory recall failed: {e}")
            return ""

    async def _build_cycle_briefing(self, conversation_id: str) -> str:
        """Build cycle briefing if the conversation has advanced cycles.

        Args:
            conversation_id: Conversation ID.

        Returns:
            Briefing text or empty string if no cycle advancement.
        """
        # In production: query DB for cycle state, generate briefing
        # For now: return empty (no cycle advancement by default)
        return ""

    async def _build_workspace_refs(self, conversation_id: str, profile) -> str:
        """Build workspace file references for context injection.

        Args:
            conversation_id: Conversation ID.
            profile: ContextProfile with workspace_chunk_top_k.

        Returns:
            Formatted workspace references text.
        """
        try:
            from context.workspace_context import get_workspace_context

            ws_ctx = get_workspace_context()
            return ws_ctx.build_workspace_refs(conversation_id, profile)

        except Exception as e:
            logger.warning(f"Workspace refs build failed: {e}")
            return ""

    async def _build_workspace_status(self, conversation_id: str) -> str:
        """Build a compact current workspace status block for the system prompt."""
        try:
            from pathlib import Path

            from services.git_service import git_status, workspace_root

            root = workspace_root(conversation_id)
            status = await git_status(conversation_id)
            file_count = 0
            if root.exists():
                # Bounded walk: prune heavy/infra dirs (never descend) and cap the
                # count. The old rglob("*") traversed the ENTIRE tree — node_modules,
                # caches, .extracted images — on every single message.
                import os

                _SKIP_DIRS = {".git", ".workspace", "node_modules", "__pycache__",
                              ".venv", ".extracted", ".cache"}
                _FILE_CAP = 5000
                for _dirpath, _dirnames, _filenames in os.walk(root):
                    _dirnames[:] = [d for d in _dirnames if d not in _SKIP_DIRS]
                    file_count += len(_filenames)
                    if file_count >= _FILE_CAP:
                        break

            dirty_count = sum(
                len(status.get(key, []) or [])
                for key in ("staged", "modified", "untracked", "deleted", "conflicts")
            )
            git_line = "not a git repository"
            if status.get("is_git_repo"):
                branch = status.get("branch") or "HEAD"
                git_line = f"{branch}, {dirty_count} changed" if dirty_count else f"{branch}, clean"

            return "\n".join(
                [
                    "## Current Workspace",
                    f"- Name: {Path(root).name}",
                    f"- Root: {root}",
                    f"- Git: {git_line}",
                    f"- Files: {file_count}",
                    "- File tree is intentionally not included; use workspace tools when file inspection is needed.",
                ]
            )
        except Exception as e:
            logger.debug(f"Workspace status build failed: {e}")
            return ""

    async def _build_vccs_context(self, conversation_id: str) -> str:
        """Build a compact recall-aware memory map for the system prompt."""
        try:
            from context.context_memory import build_vccs_context

            return await build_vccs_context(conversation_id)
        except Exception as e:
            logger.warning(f"Context memory map build failed: {e}")
            return ""

    def _fetch_tool_definitions(self, conversation_id: str = "") -> list[dict[str, Any]]:
        """Fetch active tool definitions.

        Returns:
            List of tool definition dicts.
        """
        return fetch_enabled_tool_definitions(conversation_id)

    def _format_tool_definitions(self, tool_defs: list[dict[str, Any]]) -> str:
        """Format tool definitions as text for token estimation.

        Args:
            tool_defs: List of tool definition dicts.

        Returns:
            Formatted text.
        """
        if not tool_defs:
            return ""
        lines = ["## Available Tools"]
        for t in tool_defs:
            lines.append(f"- {t.get('name', 'unknown')}: {t.get('description', '')}")
        return "\n".join(lines)

    async def _fetch_recent_messages(self, conversation_id: str, profile) -> list[dict[str, Any]]:
        """Fetch the complete immutable conversation history.

        User and assistant messages are never dropped or rewritten. Thinking
        content is attached to the latest retained assistant turns. Historical
        tool calls are reconstructed from their database records, with full
        results preserved in storage and a bounded head/tail view sent to the
        model unless the model requested a temporary expansion.

        Args:
            conversation_id: Conversation ID.
            profile: Retained for API compatibility; it does not trim history.

        Returns:
            List of model-facing message dictionaries.
        """
        try:
            import uuid as _uuid
            from sqlalchemy import select

            from db.models import Message as MessageModel, ToolCall
            from db.session import get_session_maker

            conv_uuid = _uuid.UUID(conversation_id)
            session_maker = get_session_maker()
            async with session_maker() as db:
                message_query = (
                    select(MessageModel)
                    .where(MessageModel.conversation_id == conv_uuid)
                    .order_by(MessageModel.created_at.asc())
                )
                tool_query = (
                    select(ToolCall)
                    .where(ToolCall.conversation_id == conv_uuid)
                    .order_by(ToolCall.created_at.asc())
                )
                message_rows = list((await db.execute(message_query)).scalars().all())
                tool_rows = list((await db.execute(tool_query)).scalars().all())

            assistant_rows = [row for row in message_rows if row.role == "assistant"]
            thinking_ids = {
                row.id for row in assistant_rows[-THINKING_RETENTION_TURNS:]
            }

            events: list[tuple[Any, int, list[dict[str, Any]]]] = []
            for row in message_rows:
                if row.role not in {"system", "user", "assistant"}:
                    continue
                content = self._extract_message_text(row.content)
                thinking_content = (
                    row.thinking_content
                    if row.role == "assistant" and row.id in thinking_ids
                    else None
                )
                if row.role == "assistant" and thinking_content and not content:
                    content = "[Historical assistant thinking checkpoint; no visible final text was stored.]"
                if not content and not thinking_content:
                    continue
                message: dict[str, Any] = {"role": row.role, "content": content or None}
                if thinking_content:
                    message["thinking_content"] = thinking_content
                events.append((row.created_at, 1, [message]))

            for row in tool_rows:
                result_id = str(row.id)
                tool_name = str(row.tool_name)
                content = format_tool_result_for_context(
                    row.result if row.result is not None else {"error": "No result stored"},
                    conversation_id=conversation_id,
                    tool_name=tool_name,
                    tool_result_id=result_id,
                )
                call_id = f"history_{result_id}"
                tool_messages = [
                    {
                        "role": "assistant",
                        "content": None,
                        "thinking_content": "Historical tool call restored from conversation history.",
                        "tool_calls": [
                            {
                                "id": call_id,
                                "type": "function",
                                "function": {
                                    "name": tool_name,
                                    "arguments": json.dumps(
                                        row.arguments or {},
                                        ensure_ascii=False,
                                        default=str,
                                    ),
                                },
                            }
                        ],
                    },
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "content": content,
                    },
                ]
                events.append((row.created_at, 0, tool_messages))

            events.sort(key=lambda event: (event[0], event[1]))
            messages = [
                message
                for _, _, event_messages in events
                for message in event_messages
            ]
            # Multimodal image lifecycle: keep full image blocks only for the
            # most recent rounds (default 2) and up to max_live (default 3)
            # images; degrade older/excess images to caption + content_ref text.
            # No-op when no message carries an image block (pure-text path).
            try:
                from core.config import settings as _settings

                messages = apply_image_lifecycle(
                    messages,
                    rounds=_settings.image_context_rounds,
                    max_live=_settings.image_context_max_live,
                )
            except Exception as e:  # never break the text path on lifecycle errors
                logger.debug(f"Image lifecycle skipped: {e}")
            consume_expansion_build(conversation_id)
            try:
                from context.context_memory import consume_context_recall_turn

                consume_context_recall_turn(conversation_id)
            except Exception:
                pass
            return messages
        except Exception as e:
            logger.warning(f"Recent messages fetch failed: {e}")
            return []

    async def _get_conversation_user_id(self, conversation_id: str) -> str | None:
        """Get the user_id associated with a conversation.

        Args:
            conversation_id: Conversation ID.

        Returns:
            User ID string or None.
        """
        try:
            import uuid as _uuid
            from sqlalchemy import select

            from db.models import Conversation
            from db.session import get_session_maker

            conv_uuid = _uuid.UUID(conversation_id)
            session_maker = get_session_maker()
            async with session_maker() as db:
                q = select(Conversation.user_id).where(Conversation.id == conv_uuid)
                user_id = (await db.execute(q)).scalar()
            return str(user_id) if user_id else None
        except Exception as e:
            logger.debug(f"Conversation user lookup failed: {e}")
            return None

    def _assemble_system_prompt(
        self,
        base: str,
        user_memory: str,
        cycle_briefing: str,
        workspace_refs: str,
        workspace_status: str = "",
        context_memory: str = "",
    ) -> str:
        """Assemble the complete system prompt from all blocks.

        Args:
            base: Base system prompt.
            user_memory: User memory text.
            cycle_briefing: Cycle briefing text.
            workspace_refs: Workspace references text.

        Returns:
            Complete system prompt string.
        """
        parts = [base]

        if user_memory:
            parts.extend(["", user_memory])

        if cycle_briefing:
            parts.extend(["", cycle_briefing])

        if workspace_refs:
            parts.extend(["", workspace_refs])

        if workspace_status:
            parts.extend(["", workspace_status])

        if context_memory:
            parts.extend(["", "## Context Memory Map", context_memory])

        return "\n".join(parts)

    # ===================================================================
    # Token Estimation
    # ===================================================================

    @staticmethod
    def _estimate_tokens(text: str) -> int:
        """Estimate token count: ~4 chars/token.

        Args:
            text: Text to estimate.

        Returns:
            Estimated token count.
        """
        if not text:
            return 0
        return max(1, len(str(text)) // 4)

    @staticmethod
    def _estimate_message_tokens(msg: dict[str, Any]) -> int:
        """Estimate all model-facing fields of one message."""
        if not isinstance(msg, dict):
            return estimate_tokens(str(msg))
        return estimate_tokens(
            {
                "role": msg.get("role"),
                "content": msg.get("content"),
                "thinking_content": msg.get("thinking_content"),
                "tool_calls": msg.get("tool_calls"),
                "tool_call_id": msg.get("tool_call_id"),
            }
        )

    @staticmethod
    def _get_msg_content(msg: dict[str, Any]) -> str:
        """Extract content string from a message dict.

        Args:
            msg: Message dictionary.

        Returns:
            Content string.
        """
        if not isinstance(msg, dict):
            return str(msg)
        content = msg.get("content", "")
        if isinstance(content, str):
            return content
        elif isinstance(content, list):
            return json.dumps(content, ensure_ascii=False)
        return str(content)

    @staticmethod
    def _extract_message_text(content: list[dict[str, Any]] | str | None) -> str:
        """Extract model-facing text from stored DB content blocks."""
        if content is None:
            return ""
        if isinstance(content, str):
            return content
        if not isinstance(content, list):
            return str(content)

        texts: list[str] = []
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text" and block.get("text"):
                texts.append(str(block.get("text")))
            elif block.get("type") == "files" and isinstance(block.get("files"), list):
                for file in block["files"]:
                    if not isinstance(file, dict):
                        continue
                    name = file.get("originalName") or file.get("title") or file.get("workspacePath") or "file"
                    path = file.get("workspacePath") or file.get("uri") or ""
                    mime = file.get("mime_type") or file.get("mimeType") or "unknown"
                    status = file.get("status") or ""
                    texts.append(
                        "\n".join(
                            part
                            for part in [
                                "[用户上传文件 / User uploaded file]",
                                f"name: {name}",
                                f"path: {path}",
                                f"mime: {mime}",
                                f"status: {status}",
                                "Do not assume contents. Use read_file, shell_command, ipython, or document-aware tools to inspect it when needed.",
                            ]
                            if part
                        )
                    )
            elif block.get("type") == "references" and isinstance(block.get("references"), list):
                for ref in block["references"]:
                    if not isinstance(ref, dict):
                        continue
                    title = ref.get("title") or ref.get("sourceType") or "reference"
                    stype = ref.get("sourceType") or ""
                    instruction = str(ref.get("instruction") or "").strip()
                    preview = str(ref.get("preview") or "").strip()
                    loc = ref.get("location") if isinstance(ref.get("location"), dict) else {}
                    loc_text = json.dumps(loc, ensure_ascii=False, default=str) if loc else ""
                    texts.append(
                        "\n".join(
                            part
                            for part in [
                                "[用户引用 / User selected reference]",
                                f"type: {stype}",
                                f"title: {title}",
                                f"location: {loc_text}" if loc_text else "",
                                f"instruction: {instruction}" if instruction else "",
                                preview,
                            ]
                            if part
                        )
                    )
            elif block.get("type") == "segments" and isinstance(block.get("segments"), list):
                for segment in block["segments"]:
                    if not isinstance(segment, dict):
                        continue
                    if segment.get("type") == "text" and segment.get("content"):
                        texts.append(str(segment.get("content")))
                    elif segment.get("type") == "artifact" and isinstance(segment.get("artifact"), dict):
                        artifact = segment["artifact"]
                        texts.append(
                            "\n".join(
                                part
                                for part in [
                                    "[Agent 交付产物 / Agent artifact]",
                                    f"title: {artifact.get('title') or artifact.get('path') or 'artifact'}",
                                    f"path: {artifact.get('path') or ''}",
                                    f"workspace: {artifact.get('workspaceId') or artifact.get('workspace_id') or ''}",
                                    f"description: {artifact.get('description') or ''}",
                                ]
                                if part
                            )
                        )
        return "\n".join(text for text in texts if text.strip()).strip()


# ---------------------------------------------------------------------------
# Reusable helpers (also used by AgentLoop to refresh a live context after
# load_mode — the schema/prompt must be recomputed mid-run, not only at build)
# ---------------------------------------------------------------------------


def fetch_enabled_tool_definitions(conversation_id: str = "") -> list[dict[str, Any]]:
    """Tool definitions actually exposed to the model right now:
    registry ∩ (core + loaded modes) ∩ globally-enabled, with universal params injected.
    """
    try:
        from api.prompt import get_enabled_tools
        from agent.tool_registry import ToolRegistry, with_universal_params

        registry = ToolRegistry()
        if not registry.list_all():
            from agent.tool_registry import register_default_tools

            register_default_tools()
        from agent.mode_registry import get_loaded_modes, effective_tools

        enabled = set(effective_tools(get_loaded_modes(conversation_id), set(get_enabled_tools())))
        defs = registry.list_for_context()
        return [
            {
                "name": d.name,
                "description": d.description,
                "parameters": with_universal_params(d.parameters),
            }
            for d in defs
            if d.name in enabled
        ]
    except Exception as e:
        logger.warning(f"Tool definitions fetch failed: {e}")
        return []


def build_base_system_prompt(
    conversation_id: str,
    model_id: str,
    profile_name: str = "balanced",
    chat_mode: str = "chat",
) -> str:
    """Rebuild ONLY the base (mode/tool-dependent) system prompt block via the same
    PromptBuilder path ContextBuilder.build uses. Used to refresh a live prompt after
    load_mode so mode rule blocks and [LOADED] markers appear mid-run."""
    builder = ContextBuilder()
    model = builder._resolve_model_capability(model_id)
    profile = builder._select_profile(profile_name, model)
    return builder._build_system_prompt(profile, model, conversation_id, chat_mode)


# ---------------------------------------------------------------------------
# Context Usage helper
# ---------------------------------------------------------------------------


class ContextUsage(BaseModel):
    """Token usage statistics for a conversation."""

    total_tokens: int
    max_tokens: int
    profile: str
    recent_turns: int
    memory_items: int
    workspace_refs: int
    tool_defs: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_tokens": self.total_tokens,
            "max_tokens": self.max_tokens,
            "profile": self.profile,
            "recent_turns": self.recent_turns,
            "memory_items": self.memory_items,
            "workspace_refs": self.workspace_refs,
            "tool_defs": self.tool_defs,
        }


async def get_context_usage(conversation_id: str) -> ContextUsage:
    """Get token usage statistics for a conversation.

    Args:
        conversation_id: Conversation ID.

    Returns:
        ContextUsage with usage breakdown.
    """
    from context.context_profile import get_profile

    # Simplified — in production, query DB for actual counts
    profile = get_profile("balanced")

    return ContextUsage(
        total_tokens=0,
        max_tokens=profile.max_input_tokens,
        profile=profile.name,
        recent_turns=0,
        memory_items=0,
        workspace_refs=0,
        tool_defs=0,
    )
