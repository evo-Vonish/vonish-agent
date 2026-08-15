"""Transactional, pair-aware context compaction planning.

The current product keeps its fixed 256K no-summary behavior.  This module runs
in shadow mode so compaction decisions are observable and testable before any
history is replaced.  Tool results use the same semantic head/key/tail pruner
as the live context path.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from context.minimal_context import (
    MAX_CONTEXT_TOKENS,
    TOOL_RESULT_MAX_CHARS,
    estimate_tokens,
    truncate_tool_result,
)
from db.models import AgentCompaction, AgentRuntimeState
from db.session import get_session_maker


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _field(message: Any, name: str, default: Any = None) -> Any:
    if isinstance(message, dict):
        return message.get(name, default)
    return getattr(message, name, default)


def _content(message: Any) -> str:
    value = _field(message, "content", "")
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, default=str)


def _message_id(message: Any, index: int) -> str:
    return str(_field(message, "id", "") or f"surface:{index}")


@dataclass(frozen=True, slots=True)
class CompactionPlan:
    surface_bounds: dict[str, Any]
    protected_pairs: list[dict[str, Any]]
    shadowed_message_ids: list[str]
    token_before: int
    token_after_estimate: int
    plan: dict[str, Any]


def build_compaction_plan(
    messages: list[Any],
    *,
    token_before: int,
    retain_user_turns: int = 5,
) -> CompactionPlan:
    """Build a deterministic plan that never separates tool-call/result pairs."""

    if not messages:
        return CompactionPlan({}, [], [], max(0, token_before), max(0, token_before), {})

    last_user_indices = [
        index for index, message in enumerate(messages) if str(_field(message, "role", "")) == "user"
    ][-max(1, int(retain_user_turns)) :]
    protected_from = last_user_indices[0] if last_user_indices else max(0, len(messages) - 2)
    protected_indices = set(range(protected_from, len(messages)))
    protected_pairs: list[dict[str, Any]] = []

    # Pair native assistant tool calls with every following tool response until
    # the next non-tool message.  An incomplete pair is always protected.
    for index, message in enumerate(messages):
        if str(_field(message, "role", "")) != "assistant":
            continue
        tool_calls = _field(message, "tool_calls", None) or []
        call_ids = {
            str((call or {}).get("id") or "")
            for call in tool_calls
            if isinstance(call, dict) and (call or {}).get("id")
        }
        if not call_ids:
            continue
        result_indices: list[int] = []
        resolved_ids: set[str] = set()
        cursor = index + 1
        while cursor < len(messages) and str(_field(messages[cursor], "role", "")) == "tool":
            result_indices.append(cursor)
            tool_call_id = str(_field(messages[cursor], "tool_call_id", "") or "")
            if tool_call_id:
                resolved_ids.add(tool_call_id)
            cursor += 1
        complete = call_ids <= resolved_ids
        if index in protected_indices or any(item in protected_indices for item in result_indices) or not complete:
            protected_indices.add(index)
            protected_indices.update(result_indices)
        protected_pairs.append(
            {
                "assistant_message_id": _message_id(message, index),
                "tool_call_ids": sorted(call_ids),
                "tool_result_message_ids": [
                    _message_id(messages[item], item) for item in result_indices
                ],
                "complete": complete,
                "protected": index in protected_indices,
            }
        )

    shadowed_message_ids: list[str] = []
    reductions: list[dict[str, Any]] = []
    saved_tokens = 0
    for index, message in enumerate(messages):
        if index in protected_indices:
            continue
        role = str(_field(message, "role", ""))
        content = _content(message)
        message_id = _message_id(message, index)
        if role == "tool" and len(content) > TOOL_RESULT_MAX_CHARS:
            tool_name = str(_field(message, "name", "tool") or "tool")
            result_id = str(_field(message, "tool_call_id", message_id) or message_id)
            compacted = truncate_tool_result(
                content,
                tool_name=tool_name,
                tool_result_id=result_id,
            )
            before = estimate_tokens(content)
            after = estimate_tokens(compacted)
            saved_tokens += max(0, before - after)
            reductions.append(
                {
                    "message_id": message_id,
                    "kind": "semantic_tool_result_prune",
                    "tokens_before": before,
                    "tokens_after": after,
                }
            )
        elif role in {"user", "assistant", "system"}:
            shadowed_message_ids.append(message_id)

    after_estimate = max(0, int(token_before) - saved_tokens)
    return CompactionPlan(
        surface_bounds={
            "first_message_id": _message_id(messages[0], 0),
            "last_message_id": _message_id(messages[-1], len(messages) - 1),
            "message_count": len(messages),
            "protected_from_index": protected_from,
        },
        protected_pairs=protected_pairs,
        shadowed_message_ids=shadowed_message_ids,
        token_before=max(0, int(token_before)),
        token_after_estimate=after_estimate,
        plan={
            "mode": "shadow",
            "retained_recent_user_turns": max(1, int(retain_user_turns)),
            "protected_message_count": len(protected_indices),
            "candidate_summary_message_count": len(shadowed_message_ids),
            "tool_result_reductions": reductions,
            "estimated_tokens_saved": saved_tokens,
        },
    )


class CompactionService:
    def __init__(self) -> None:
        self._session_maker = get_session_maker()

    async def plan_and_record_shadow(
        self,
        *,
        handle: Any,
        step_id: uuid.UUID | None,
        messages: list[Any],
        token_before: int,
        reason: str = "context_pressure",
    ) -> AgentCompaction:
        """Atomically persist a plan and its durable planned event."""

        from agent.runtime_v2.service import RuntimeLeaseLost, RuntimeService

        plan = build_compaction_plan(messages, token_before=token_before)
        async with self._session_maker() as session:
            async with session.begin():
                state = await session.scalar(
                    select(AgentRuntimeState)
                    .where(AgentRuntimeState.conversation_id == handle.conversation_id)
                    .with_for_update()
                )
                if state is None:
                    raise RuntimeLeaseLost("Runtime state no longer exists")
                RuntimeService._assert_fence(state, handle)
                existing = None
                if step_id is not None:
                    existing = await session.scalar(
                        select(AgentCompaction).where(AgentCompaction.step_id == step_id)
                    )
                if existing is not None:
                    if int(existing.fence) != int(handle.fence):
                        raise RuntimeLeaseLost("Compaction plan belongs to a stale runtime fence")
                    return existing
                row = AgentCompaction(
                    conversation_id=handle.conversation_id,
                    tenant_id=handle.tenant_id,
                    turn_id=handle.turn_id,
                    step_id=step_id,
                    fence=int(handle.fence),
                    status="planned",
                    mode="shadow",
                    reason=reason,
                    source_as_of_seq=max(0, int(state.next_seq or 1) - 1),
                    token_before=plan.token_before,
                    token_after_estimate=plan.token_after_estimate,
                    surface_bounds=plan.surface_bounds,
                    protected_pairs=plan.protected_pairs,
                    shadowed_message_ids=plan.shadowed_message_ids,
                    plan=plan.plan,
                )
                session.add(row)
                await session.flush()
                await RuntimeService._append_event_in_session(
                    session,
                    state,
                    event_type="compaction_shadow_planned",
                    turn_id=handle.turn_id,
                    step_id=step_id,
                    payload={
                        "compaction_id": str(row.id),
                        "token_before": int(row.token_before),
                        "mode": "shadow",
                    },
                )
                return row

    async def commit_and_record_shadow(
        self,
        *,
        handle: Any,
        compaction_id: uuid.UUID,
        step_id: uuid.UUID | None,
    ) -> AgentCompaction | None:
        """Atomically commit a plan and append its durable committed event."""

        from agent.runtime_v2.service import RuntimeLeaseLost, RuntimeService

        async with self._session_maker() as session:
            async with session.begin():
                state = await session.scalar(
                    select(AgentRuntimeState)
                    .where(AgentRuntimeState.conversation_id == handle.conversation_id)
                    .with_for_update()
                )
                if state is None:
                    raise RuntimeLeaseLost("Runtime state no longer exists")
                RuntimeService._assert_fence(state, handle)
                row = await session.scalar(
                    select(AgentCompaction)
                    .where(AgentCompaction.id == compaction_id)
                    .with_for_update()
                )
                if row is None or int(row.fence) != int(handle.fence):
                    raise RuntimeLeaseLost("Compaction commit belongs to a stale runtime fence")
                if row.status == "committed":
                    return row
                if row.status != "planned":
                    return None
                row.status = "committed"
                row.committed_at = _utc_now()
                await RuntimeService._append_event_in_session(
                    session,
                    state,
                    event_type="compaction_shadow_committed",
                    turn_id=handle.turn_id,
                    step_id=step_id,
                    payload={
                        "compaction_id": str(row.id),
                        "token_before": int(row.token_before),
                        "token_after_estimate": int(row.token_after_estimate),
                        "mode": "shadow",
                    },
                )
                return row

    async def plan_shadow(
        self,
        *,
        conversation_id: uuid.UUID,
        turn_id: uuid.UUID | None,
        step_id: uuid.UUID | None,
        fence: int,
        messages: list[Any],
        token_before: int,
        reason: str = "context_pressure",
    ) -> AgentCompaction:
        plan = build_compaction_plan(messages, token_before=token_before)
        async with self._session_maker() as session:
            if step_id is not None:
                existing = await session.scalar(
                    select(AgentCompaction).where(AgentCompaction.step_id == step_id)
                )
                if existing is not None:
                    return existing
            state = await session.get(AgentRuntimeState, conversation_id)
            row = AgentCompaction(
                conversation_id=conversation_id,
                tenant_id=state.tenant_id if state else None,
                turn_id=turn_id,
                step_id=step_id,
                fence=int(fence),
                status="planned",
                mode="shadow",
                reason=reason,
                source_as_of_seq=max(0, int(state.next_seq or 1) - 1) if state else 0,
                token_before=plan.token_before,
                token_after_estimate=plan.token_after_estimate,
                surface_bounds=plan.surface_bounds,
                protected_pairs=plan.protected_pairs,
                shadowed_message_ids=plan.shadowed_message_ids,
                plan=plan.plan,
            )
            session.add(row)
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()
                if step_id is None:
                    raise
                existing = await session.scalar(
                    select(AgentCompaction).where(AgentCompaction.step_id == step_id)
                )
                if existing is None:
                    raise
                return existing
            await session.refresh(row)
            return row

    async def commit(
        self,
        compaction_id: uuid.UUID,
        *,
        fence: int,
        summary_text: str | None = None,
        summary_model: str | None = None,
        summary_message_id: uuid.UUID | None = None,
    ) -> bool:
        async with self._session_maker() as session:
            async with session.begin():
                row = await session.scalar(
                    select(AgentCompaction)
                    .where(AgentCompaction.id == compaction_id)
                    .with_for_update()
                )
                if row is None or row.status != "planned" or int(row.fence) != int(fence):
                    return False
                state = await session.get(AgentRuntimeState, row.conversation_id)
                if state is not None and int(state.fence or 0) != int(fence):
                    row.status = "abandoned"
                    row.error = {"code": "STALE_FENCE", "message": "Runtime ownership changed."}
                    return False
                row.status = "committed"
                row.summary_model = summary_model
                row.summary_message_id = summary_message_id
                row.summary_hash = (
                    hashlib.sha256(summary_text.encode("utf-8")).hexdigest()
                    if summary_text is not None
                    else None
                )
                row.committed_at = _utc_now()
                return True

    async def abandon(
        self,
        compaction_id: uuid.UUID,
        *,
        code: str,
        message: str,
    ) -> None:
        async with self._session_maker() as session:
            async with session.begin():
                row = await session.get(AgentCompaction, compaction_id)
                if row is not None and row.status == "planned":
                    row.status = "abandoned"
                    row.error = {"code": code, "message": message}

    async def maybe_record_shadow(
        self,
        *,
        conversation_id: uuid.UUID,
        turn_id: uuid.UUID | None,
        step_id: uuid.UUID | None,
        fence: int,
        messages: list[Any],
        token_before: int,
        threshold_ratio: float = 0.80,
    ) -> AgentCompaction | None:
        if not self.should_plan_shadow(token_before, threshold_ratio=threshold_ratio):
            return None
        row = await self.plan_shadow(
            conversation_id=conversation_id,
            turn_id=turn_id,
            step_id=step_id,
            fence=fence,
            messages=messages,
            token_before=token_before,
        )
        if not await self.commit(row.id, fence=fence):
            return None
        async with self._session_maker() as session:
            return await session.get(AgentCompaction, row.id)

    @staticmethod
    def should_plan_shadow(
        token_before: int,
        *,
        threshold_ratio: float = 0.80,
    ) -> bool:
        return int(token_before) >= int(MAX_CONTEXT_TOKENS * float(threshold_ratio))

    async def repair_orphans(self, older_than_minutes: int = 10) -> int:
        cutoff = _utc_now() - timedelta(minutes=max(1, int(older_than_minutes)))
        repaired = 0
        async with self._session_maker() as session:
            async with session.begin():
                rows = (
                    await session.scalars(
                        select(AgentCompaction).where(
                            AgentCompaction.status == "planned",
                            AgentCompaction.planned_at < cutoff,
                        )
                    )
                ).all()
                from agent.runtime_v2.service import RuntimeService

                for row in rows:
                    row.status = "abandoned"
                    row.error = {
                        "code": "ORPHANED_PLAN",
                        "message": "Compaction plan was not committed before worker interruption.",
                    }
                    state = await session.scalar(
                        select(AgentRuntimeState)
                        .where(AgentRuntimeState.conversation_id == row.conversation_id)
                        .with_for_update()
                    )
                    if state is not None:
                        await RuntimeService._append_event_in_session(
                            session,
                            state,
                            event_type="compaction_shadow_abandoned",
                            turn_id=row.turn_id,
                            step_id=row.step_id,
                            payload={
                                "compaction_id": str(row.id),
                                "code": "ORPHANED_PLAN",
                                "mode": row.mode,
                            },
                        )
                    repaired += 1
        return repaired
