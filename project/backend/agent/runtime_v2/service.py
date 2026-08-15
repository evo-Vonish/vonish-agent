"""Database-backed Agent runtime authority.

The service owns admission, leases/fencing, Turn/Step transitions, prepared
request manifests, lifecycle events, and rebuildable projections. It is kept
independent from FastAPI so the same contract can drive local, cloud, worker,
and test execution.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import socket
import uuid
import weakref
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from agent.runtime_v2.contracts import RuntimeEndReason, RuntimeStatus
from core.logging import get_logger
from db.models import (
    AgentPreparedRequest,
    AgentRuntimeEvent,
    AgentRuntimeProjection,
    AgentRuntimeState,
    AgentRuntimeStep,
    AgentRuntimeTurn,
    Conversation,
    ToolCall,
)
from db.session import get_session_maker

logger = get_logger(__name__)

_ACTIVE_STATUSES = {RuntimeStatus.RUNNING.value, RuntimeStatus.WAITING_USER.value}
_TERMINAL_TURN_STATUSES = {
    RuntimeStatus.COMPLETED.value,
    RuntimeStatus.FAILED.value,
    RuntimeStatus.CANCELLED.value,
    RuntimeStatus.INTERRUPTED.value,
}
_ADMISSION_LOCKS: weakref.WeakValueDictionary[uuid.UUID, asyncio.Lock] = (
    weakref.WeakValueDictionary()
)


def _admission_lock(conversation_id: uuid.UUID) -> asyncio.Lock:
    lock = _ADMISSION_LOCKS.get(conversation_id)
    if lock is None:
        lock = asyncio.Lock()
        _ADMISSION_LOCKS[conversation_id] = lock
    return lock


class RuntimeAlreadyRunning(RuntimeError):
    pass


class RuntimeLeaseLost(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class RuntimeTurnHandle:
    conversation_id: uuid.UUID
    turn_id: uuid.UUID
    owner_id: str
    fence: int
    ordinal: int
    tenant_id: uuid.UUID | None = None


def default_owner_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:10]}"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _is_expired(value: datetime | None, now: datetime) -> bool:
    if value is None:
        return True
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value <= now


def _jsonable(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _stable_hash(value: Any) -> str:
    encoded = json.dumps(
        _jsonable(value), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class RuntimeService:
    def __init__(self, *, lease_seconds: int = 90) -> None:
        self.lease_seconds = max(30, int(lease_seconds))
        self._session_maker = get_session_maker()

    @staticmethod
    def parse_conversation_id(conversation_id: str | uuid.UUID) -> uuid.UUID | None:
        if isinstance(conversation_id, uuid.UUID):
            return conversation_id
        try:
            return uuid.UUID(str(conversation_id))
        except (TypeError, ValueError):
            return None

    async def _ensure_state(self, conversation_id: uuid.UUID) -> None:
        async with self._session_maker() as session:
            existing = await session.get(AgentRuntimeState, conversation_id)
            conversation = await session.get(Conversation, conversation_id)
            tenant_id = conversation.user_id if conversation is not None else None
            if existing is not None:
                if existing.tenant_id != tenant_id:
                    existing.tenant_id = tenant_id
                    await session.commit()
                return
            session.add(
                AgentRuntimeState(
                    conversation_id=conversation_id,
                    tenant_id=tenant_id,
                )
            )
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()

    @staticmethod
    def _assert_fence(state: AgentRuntimeState, handle: RuntimeTurnHandle) -> None:
        if state.fence != handle.fence or state.owner_id != handle.owner_id:
            raise RuntimeLeaseLost(
                f"Runtime lease lost for {handle.conversation_id}; "
                f"expected fence={handle.fence}."
            )

    @staticmethod
    async def _append_event_in_session(
        session,
        state: AgentRuntimeState,
        *,
        event_type: str,
        turn_id: uuid.UUID | None,
        step_id: uuid.UUID | None = None,
        payload: dict[str, Any] | None = None,
    ) -> AgentRuntimeEvent:
        seq = int(state.next_seq or 1)
        state.next_seq = seq + 1
        state.updated_at = _utc_now()
        created_at = _utc_now()
        event = AgentRuntimeEvent(
            conversation_id=state.conversation_id,
            tenant_id=state.tenant_id,
            seq=seq,
            event_type=event_type,
            turn_id=turn_id,
            step_id=step_id,
            fence=int(state.fence),
            payload=_jsonable(payload or {}),
            created_at=created_at,
        )
        session.add(event)
        # Fold every registered projection inside the same transaction as the
        # canonical event. Projectors are pure and perform no external I/O.
        from agent.runtime_v2.projections import ProjectionEvent, registry

        projection_event = ProjectionEvent(
            seq=seq,
            event_type=event_type,
            turn_id=str(turn_id) if turn_id else None,
            step_id=str(step_id) if step_id else None,
            fence=int(state.fence),
            payload=_jsonable(payload or {}),
            created_at=created_at.isoformat(),
        )
        definitions = registry.definitions()
        projection_rows = (
            await session.scalars(
                select(AgentRuntimeProjection).where(
                    AgentRuntimeProjection.conversation_id == state.conversation_id,
                    AgentRuntimeProjection.projection_key.in_(
                        [definition.key for definition in definitions]
                    ),
                )
            )
        ).all()
        projections_by_key = {
            projection.projection_key: projection for projection in projection_rows
        }
        historical_events: list[ProjectionEvent] | None = None

        async def _history() -> list[ProjectionEvent]:
            nonlocal historical_events
            if historical_events is None:
                rows = (
                    await session.scalars(
                        select(AgentRuntimeEvent)
                        .where(
                            AgentRuntimeEvent.conversation_id == state.conversation_id,
                            AgentRuntimeEvent.seq < seq,
                        )
                        .order_by(AgentRuntimeEvent.seq.asc())
                    )
                ).all()
                historical_events = [
                    ProjectionEvent(
                        seq=int(row.seq),
                        event_type=row.event_type,
                        turn_id=str(row.turn_id) if row.turn_id else None,
                        step_id=str(row.step_id) if row.step_id else None,
                        fence=int(row.fence),
                        payload=dict(row.payload or {}),
                        created_at=row.created_at.isoformat(),
                    )
                    for row in rows
                ]
            return historical_events

        for definition in definitions:
            projection = projections_by_key.get(definition.key)
            rebuilding = False
            if projection is None:
                projection = AgentRuntimeProjection(
                    conversation_id=state.conversation_id,
                    tenant_id=state.tenant_id,
                    projection_key=definition.key,
                    schema_version=definition.state_version,
                    state=definition.init(),
                    value=definition.view(definition.init()),
                )
                session.add(projection)
                projections_by_key[definition.key] = projection
                current_state = definition.init()
                if seq > 1:
                    rebuilding = True
                    current_state, _ = registry.fold(
                        definition,
                        await _history(),
                        initial=current_state,
                    )
            elif projection.schema_version != definition.state_version:
                rebuilding = True
                projection.schema_version = definition.state_version
                current_state = definition.init()
                if seq > 1:
                    current_state, _ = registry.fold(
                        definition,
                        await _history(),
                        initial=current_state,
                    )
            else:
                current_state = dict(projection.state or definition.init())
            next_state = definition.apply(current_state, projection_event)
            if next_state is current_state and projection.as_of_seq and not rebuilding:
                continue
            projection.state = _jsonable(next_state)
            projection.value = _jsonable(definition.view(next_state))
            projection.as_of_seq = seq
            projection.updated_at = created_at
        await session.flush()
        return event

    @staticmethod
    async def _upsert_projection_in_session(
        session,
        state: AgentRuntimeState,
        *,
        key: str,
        value: dict[str, Any],
        as_of_seq: int | None = None,
    ) -> None:
        projection = await session.scalar(
            select(AgentRuntimeProjection).where(
                AgentRuntimeProjection.conversation_id == state.conversation_id,
                AgentRuntimeProjection.projection_key == key,
            )
        )
        if projection is None:
            projection = AgentRuntimeProjection(
                conversation_id=state.conversation_id,
                tenant_id=state.tenant_id,
                projection_key=key,
                schema_version=1,
            )
            session.add(projection)
        projection.as_of_seq = int(as_of_seq or max(0, int(state.next_seq) - 1))
        projection.state = _jsonable(value)
        projection.value = _jsonable(value)
        projection.updated_at = _utc_now()

    async def start_turn(
        self,
        conversation_id: str | uuid.UUID,
        *,
        owner_id: str | None = None,
        agent_profile: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> RuntimeTurnHandle | None:
        """Serialize local admission; the database fence handles other workers."""

        conv_id = self.parse_conversation_id(conversation_id)
        if conv_id is None:
            return None
        async with _admission_lock(conv_id):
            return await self._start_turn_unlocked(
                conv_id,
                owner_id=owner_id,
                agent_profile=agent_profile,
                metadata=metadata,
            )

    async def _start_turn_unlocked(
        self,
        conversation_id: str | uuid.UUID,
        *,
        owner_id: str | None = None,
        agent_profile: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> RuntimeTurnHandle | None:
        """Acquire the conversation lease and create one durable Turn.

        Non-UUID development conversations (the legacy ``test`` route) return
        ``None`` and keep their previous in-memory behavior.
        """

        conv_id = self.parse_conversation_id(conversation_id)
        if conv_id is None:
            return None
        owner = owner_id or default_owner_id()
        await self._ensure_state(conv_id)
        now = _utc_now()
        lease_until = now + timedelta(seconds=self.lease_seconds)

        async with self._session_maker() as session:
            async with session.begin():
                state = await session.scalar(
                    select(AgentRuntimeState)
                    .where(AgentRuntimeState.conversation_id == conv_id)
                    .with_for_update()
                )
                if state is None:  # defensive; _ensure_state normally guarantees it
                    raise RuntimeError("Runtime state row was not created")

                stale = state.status in _ACTIVE_STATUSES and _is_expired(state.lease_until, now)
                if state.status in _ACTIVE_STATUSES and not stale:
                    raise RuntimeAlreadyRunning(
                        f"Conversation {conv_id} already has an active runtime owner."
                    )

                recovered_turn_id = state.active_turn_id if stale else None
                recovered_owner = state.owner_id if stale else None
                if stale and state.active_turn_id:
                    old_turn = await session.get(AgentRuntimeTurn, state.active_turn_id)
                    if old_turn and old_turn.status not in _TERMINAL_TURN_STATUSES:
                        old_turn.status = RuntimeStatus.INTERRUPTED.value
                        old_turn.end_reason = RuntimeEndReason.PROCESS_INTERRUPTED.value
                        old_turn.error = {
                            "code": "LEASE_EXPIRED",
                            "message": "The previous worker lease expired before settlement.",
                        }
                        old_turn.completed_at = now
                    if state.active_step_id:
                        old_step = await session.get(AgentRuntimeStep, state.active_step_id)
                        if old_step and old_step.status == RuntimeStatus.RUNNING.value:
                            old_step.status = RuntimeStatus.INTERRUPTED.value
                            old_step.finish_reason = RuntimeEndReason.PROCESS_INTERRUPTED.value
                            old_step.completed_at = now
                    running_tools = (
                        await session.scalars(
                            select(ToolCall).where(
                                ToolCall.conversation_id == conv_id,
                                ToolCall.status == "running",
                            )
                        )
                    ).all()
                    for tool_call in running_tools:
                        if tool_call.fence is None or int(tool_call.fence) <= int(state.fence):
                            tool_call.status = "unknown_outcome"
                            tool_call.error_code = "unknown_outcome"
                            tool_call.retryable = False
                            tool_call.completed_at = now
                            tool_call.normalized_result = {
                                "schema_version": 1,
                                "status": "unknown_outcome",
                                "success": False,
                                "error_code": "unknown_outcome",
                                "error_message": (
                                    "Worker lease expired and the tool settlement was not observed. "
                                    "The side effect may already have happened; inspect before retrying."
                                ),
                                "retryable": False,
                                "data_ref": str(tool_call.id),
                            }

                ordinal = int(
                    await session.scalar(
                        select(func.coalesce(func.max(AgentRuntimeTurn.ordinal), 0)).where(
                            AgentRuntimeTurn.conversation_id == conv_id
                        )
                    )
                    or 0
                ) + 1
                state.fence = int(state.fence or 0) + 1
                state.runtime_generation = int(state.runtime_generation or 0) + 1
                state.owner_id = owner
                state.status = RuntimeStatus.RUNNING.value
                state.lease_until = lease_until
                state.heartbeat_at = now
                state.started_at = now
                state.ended_at = None
                state.last_error = None

                turn = AgentRuntimeTurn(
                    conversation_id=conv_id,
                    tenant_id=state.tenant_id,
                    ordinal=ordinal,
                    fence=state.fence,
                    status=RuntimeStatus.RUNNING.value,
                    agent_profile=_jsonable(agent_profile or {}),
                    metadata_=_jsonable(metadata or {}),
                    started_at=now,
                )
                session.add(turn)
                await session.flush()
                state.active_turn_id = turn.id
                state.active_step_id = None

                if recovered_turn_id:
                    await self._append_event_in_session(
                        session,
                        state,
                        event_type="runtime_recovered",
                        turn_id=turn.id,
                        payload={
                            "interrupted_turn_id": str(recovered_turn_id),
                            "previous_owner": recovered_owner,
                        },
                    )
                lease_event = await self._append_event_in_session(
                    session,
                    state,
                    event_type="lease_acquired",
                    turn_id=turn.id,
                    payload={
                        "owner_id": owner,
                        "fence": state.fence,
                        "lease_until": lease_until.isoformat(),
                        "runtime_generation": state.runtime_generation,
                    },
                )
                event = await self._append_event_in_session(
                    session,
                    state,
                    event_type="turn_started",
                    turn_id=turn.id,
                    payload={
                        "ordinal": ordinal,
                        "owner_id": owner,
                        "fence": state.fence,
                        "agent_profile": agent_profile or {},
                    },
                )
                await self._upsert_projection_in_session(
                    session,
                    state,
                    key="runtime.status",
                    as_of_seq=event.seq,
                    value={
                        "running": True,
                        "status": RuntimeStatus.RUNNING.value,
                        "turn_id": str(turn.id),
                        "turn_ordinal": ordinal,
                        "fence": state.fence,
                        "started_at": now.isoformat(),
                        "error": None,
                    },
                )
                return RuntimeTurnHandle(
                    conv_id,
                    turn.id,
                    owner,
                    int(state.fence),
                    ordinal,
                    state.tenant_id,
                )

    async def heartbeat(self, handle: RuntimeTurnHandle) -> None:
        async with self._session_maker() as session:
            async with session.begin():
                state = await session.scalar(
                    select(AgentRuntimeState)
                    .where(AgentRuntimeState.conversation_id == handle.conversation_id)
                    .with_for_update()
                )
                if state is None:
                    raise RuntimeLeaseLost("Runtime state no longer exists")
                self._assert_fence(state, handle)
                now = _utc_now()
                state.lease_until = now + timedelta(seconds=self.lease_seconds)
                state.heartbeat_at = now
                state.updated_at = now

    async def heartbeat_loop(
        self,
        handle: RuntimeTurnHandle,
        stop_event: asyncio.Event,
    ) -> None:
        delay = max(10.0, self.lease_seconds / 3)
        while not stop_event.is_set():
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=delay)
            except asyncio.TimeoutError:
                await self.heartbeat(handle)

    async def start_step(
        self,
        handle: RuntimeTurnHandle,
        *,
        ordinal: int,
        model: str,
        provider: str | None = None,
    ) -> uuid.UUID:
        now = _utc_now()
        async with self._session_maker() as session:
            async with session.begin():
                state = await session.scalar(
                    select(AgentRuntimeState)
                    .where(AgentRuntimeState.conversation_id == handle.conversation_id)
                    .with_for_update()
                )
                if state is None:
                    raise RuntimeLeaseLost("Runtime state no longer exists")
                self._assert_fence(state, handle)
                if state.active_step_id:
                    old_step = await session.get(AgentRuntimeStep, state.active_step_id)
                    if old_step and old_step.status == RuntimeStatus.RUNNING.value:
                        old_step.status = RuntimeStatus.INTERRUPTED.value
                        old_step.finish_reason = "superseded_by_next_step"
                        old_step.completed_at = now
                step = AgentRuntimeStep(
                    conversation_id=handle.conversation_id,
                    tenant_id=handle.tenant_id,
                    turn_id=handle.turn_id,
                    ordinal=int(ordinal),
                    fence=handle.fence,
                    model=model,
                    provider=provider,
                    started_at=now,
                )
                session.add(step)
                await session.flush()
                state.active_step_id = step.id
                state.lease_until = now + timedelta(seconds=self.lease_seconds)
                await self._append_event_in_session(
                    session,
                    state,
                    event_type="model_step_started",
                    turn_id=handle.turn_id,
                    step_id=step.id,
                    payload={"ordinal": ordinal, "model": model, "provider": provider},
                )
                return step.id

    async def record_prepared_request(
        self,
        handle: RuntimeTurnHandle,
        *,
        step_id: uuid.UUID,
        model: str,
        provider: str | None,
        system_prompt: str,
        messages: list[Any],
        tools: list[Any],
        estimated_tokens: int,
        context_epoch: int = 0,
        history_bounds: dict[str, Any] | None = None,
        generation: dict[str, Any] | None = None,
    ) -> uuid.UUID:
        async with self._session_maker() as session:
            async with session.begin():
                state = await session.scalar(
                    select(AgentRuntimeState)
                    .where(AgentRuntimeState.conversation_id == handle.conversation_id)
                    .with_for_update()
                )
                if state is None:
                    raise RuntimeLeaseLost("Runtime state no longer exists")
                self._assert_fence(state, handle)
                request = AgentPreparedRequest(
                    conversation_id=handle.conversation_id,
                    tenant_id=handle.tenant_id,
                    turn_id=handle.turn_id,
                    step_id=step_id,
                    fence=handle.fence,
                    model=model,
                    provider=provider,
                    context_epoch=max(0, int(context_epoch)),
                    message_count=len(messages),
                    tool_count=len(tools),
                    estimated_tokens=max(0, int(estimated_tokens)),
                    system_hash=_stable_hash(system_prompt),
                    messages_hash=_stable_hash(messages),
                    tools_hash=_stable_hash(tools),
                    history_bounds=_jsonable(history_bounds or {}),
                    generation=_jsonable(generation or {}),
                    redactions={"raw_prompt_stored": False, "secrets_stored": False},
                )
                session.add(request)
                await session.flush()
                await self._append_event_in_session(
                    session,
                    state,
                    event_type="provider_request_prepared",
                    turn_id=handle.turn_id,
                    step_id=step_id,
                    payload={
                        "request_id": str(request.id),
                        "model": model,
                        "message_count": len(messages),
                        "tool_count": len(tools),
                        "estimated_tokens": max(0, int(estimated_tokens)),
                        "system_hash": request.system_hash,
                        "messages_hash": request.messages_hash,
                        "tools_hash": request.tools_hash,
                    },
                )
                return request.id

    async def append_event(
        self,
        handle: RuntimeTurnHandle,
        event_type: str,
        payload: dict[str, Any] | None = None,
        *,
        step_id: uuid.UUID | None = None,
    ) -> int:
        async with self._session_maker() as session:
            async with session.begin():
                state = await session.scalar(
                    select(AgentRuntimeState)
                    .where(AgentRuntimeState.conversation_id == handle.conversation_id)
                    .with_for_update()
                )
                if state is None:
                    raise RuntimeLeaseLost("Runtime state no longer exists")
                self._assert_fence(state, handle)
                state.lease_until = _utc_now() + timedelta(seconds=self.lease_seconds)
                event = await self._append_event_in_session(
                    session,
                    state,
                    event_type=event_type,
                    turn_id=handle.turn_id,
                    step_id=step_id,
                    payload=payload,
                )
                return int(event.seq)

    async def update_projection(
        self,
        handle: RuntimeTurnHandle,
        key: str,
        value: dict[str, Any],
    ) -> None:
        async with self._session_maker() as session:
            async with session.begin():
                state = await session.scalar(
                    select(AgentRuntimeState)
                    .where(AgentRuntimeState.conversation_id == handle.conversation_id)
                    .with_for_update()
                )
                if state is None:
                    raise RuntimeLeaseLost("Runtime state no longer exists")
                self._assert_fence(state, handle)
                await self._upsert_projection_in_session(
                    session, state, key=key, value=value
                )

    async def set_status(
        self,
        handle: RuntimeTurnHandle,
        status: str,
        *,
        payload: dict[str, Any] | None = None,
    ) -> None:
        """Move an active run between running and waiting-user states."""

        if status not in _ACTIVE_STATUSES:
            raise ValueError(f"Non-active status must be set through end_turn: {status}")
        async with self._session_maker() as session:
            async with session.begin():
                state = await session.scalar(
                    select(AgentRuntimeState)
                    .where(AgentRuntimeState.conversation_id == handle.conversation_id)
                    .with_for_update()
                )
                if state is None:
                    raise RuntimeLeaseLost("Runtime state no longer exists")
                self._assert_fence(state, handle)
                state.status = status
                state.lease_until = _utc_now() + timedelta(seconds=self.lease_seconds)
                event = await self._append_event_in_session(
                    session,
                    state,
                    event_type="runtime_status_changed",
                    turn_id=handle.turn_id,
                    step_id=state.active_step_id,
                    payload={"status": status, **_jsonable(payload or {})},
                )
                await self._upsert_projection_in_session(
                    session,
                    state,
                    key="runtime.status",
                    as_of_seq=event.seq,
                    value={
                        "running": True,
                        "status": status,
                        "turn_id": str(handle.turn_id),
                        "turn_ordinal": handle.ordinal,
                        "fence": handle.fence,
                        "started_at": state.started_at.isoformat()
                        if state.started_at
                        else None,
                        **_jsonable(payload or {}),
                    },
                )

    async def end_step(
        self,
        handle: RuntimeTurnHandle,
        step_id: uuid.UUID,
        *,
        status: str = RuntimeStatus.COMPLETED.value,
        finish_reason: str = "stop",
        error: dict[str, Any] | None = None,
    ) -> None:
        now = _utc_now()
        async with self._session_maker() as session:
            async with session.begin():
                state = await session.scalar(
                    select(AgentRuntimeState)
                    .where(AgentRuntimeState.conversation_id == handle.conversation_id)
                    .with_for_update()
                )
                if state is None:
                    raise RuntimeLeaseLost("Runtime state no longer exists")
                self._assert_fence(state, handle)
                step = await session.get(AgentRuntimeStep, step_id)
                if step is None or step.turn_id != handle.turn_id:
                    return
                if step.status not in _TERMINAL_TURN_STATUSES:
                    step.status = status
                    step.finish_reason = finish_reason
                    step.error = _jsonable(error) if error else None
                    step.completed_at = now
                    await self._append_event_in_session(
                        session,
                        state,
                        event_type="model_step_ended",
                        turn_id=handle.turn_id,
                        step_id=step_id,
                        payload={
                            "status": status,
                            "finish_reason": finish_reason,
                            "error": error,
                        },
                    )
                if state.active_step_id == step_id:
                    state.active_step_id = None

    async def end_turn(
        self,
        handle: RuntimeTurnHandle,
        *,
        status: str,
        end_reason: str,
        error: dict[str, Any] | None = None,
        output_message_id: uuid.UUID | None = None,
    ) -> None:
        """Settle the Turn once; stale fences cannot overwrite a newer owner."""

        now = _utc_now()
        async with self._session_maker() as session:
            async with session.begin():
                state = await session.scalar(
                    select(AgentRuntimeState)
                    .where(AgentRuntimeState.conversation_id == handle.conversation_id)
                    .with_for_update()
                )
                if state is None:
                    return
                turn = await session.get(AgentRuntimeTurn, handle.turn_id)
                if turn is None:
                    return
                if (
                    turn.status in _TERMINAL_TURN_STATUSES
                    and int(turn.fence) == int(handle.fence)
                ):
                    return
                self._assert_fence(state, handle)
                if state.active_step_id:
                    step = await session.get(AgentRuntimeStep, state.active_step_id)
                    if step and step.status == RuntimeStatus.RUNNING.value:
                        step.status = RuntimeStatus.INTERRUPTED.value
                        step.finish_reason = end_reason
                        step.error = _jsonable(error) if error else None
                        step.completed_at = now
                turn.status = status
                turn.end_reason = end_reason
                turn.error = _jsonable(error) if error else None
                turn.output_message_id = output_message_id
                turn.completed_at = now

                # A running row at Turn settlement means the worker never
                # observed the handler outcome. For side-effecting tools that
                # is not equivalent to failure: the operation may have landed.
                unfinished_tools = (
                    await session.scalars(
                        select(ToolCall).where(
                            ToolCall.conversation_id == handle.conversation_id,
                            ToolCall.status == "running",
                            ToolCall.fence == handle.fence,
                        )
                    )
                ).all()
                cancelled = end_reason in {
                    RuntimeEndReason.USER_CANCELLED.value,
                    RuntimeEndReason.INTERACTION_CANCELLED.value,
                }
                for tool_call in unfinished_tools:
                    tool_status = "cancelled" if cancelled else "unknown_outcome"
                    error_code = "cancelled" if cancelled else "unknown_outcome"
                    message = (
                        "Tool execution was cancelled before settlement."
                        if cancelled
                        else (
                            "Tool settlement was not observed. The side effect may already "
                            "have happened; inspect state before retrying."
                        )
                    )
                    tool_call.status = tool_status
                    tool_call.error_code = error_code
                    tool_call.retryable = False
                    tool_call.completed_at = now
                    tool_call.normalized_result = {
                        "schema_version": 1,
                        "status": tool_status,
                        "success": False,
                        "error_code": error_code,
                        "error_message": message,
                        "retryable": False,
                        "data_ref": str(tool_call.id),
                    }
                state.status = status
                state.active_turn_id = None
                state.active_step_id = None
                state.ended_at = now
                state.last_error = _jsonable(error) if error else None
                event = await self._append_event_in_session(
                    session,
                    state,
                    event_type="turn_ended",
                    turn_id=handle.turn_id,
                    payload={
                        "status": status,
                        "end_reason": end_reason,
                        "error": error,
                        "output_message_id": str(output_message_id) if output_message_id else None,
                        "unsettled_tool_count": len(unfinished_tools),
                    },
                )
                lease_event = await self._append_event_in_session(
                    session,
                    state,
                    event_type="lease_released",
                    turn_id=handle.turn_id,
                    payload={
                        "owner_id": handle.owner_id,
                        "fence": handle.fence,
                        "reason": end_reason,
                    },
                )
                state.owner_id = None
                state.lease_until = None
                state.heartbeat_at = None
                await self._upsert_projection_in_session(
                    session,
                    state,
                    key="runtime.status",
                    as_of_seq=lease_event.seq,
                    value={
                        "running": False,
                        "status": status,
                        "turn_id": str(handle.turn_id),
                        "turn_ordinal": handle.ordinal,
                        "fence": handle.fence,
                        "ended_at": now.isoformat(),
                        "end_reason": end_reason,
                        "error": error,
                    },
                )

    async def bind_output_message(
        self, handle: RuntimeTurnHandle, output_message_id: uuid.UUID
    ) -> None:
        async with self._session_maker() as session:
            async with session.begin():
                turn = await session.get(AgentRuntimeTurn, handle.turn_id)
                if turn and turn.fence == handle.fence:
                    turn.output_message_id = output_message_id

    async def bind_output_message_by_turn(
        self, turn_id: str | uuid.UUID, output_message_id: uuid.UUID
    ) -> None:
        try:
            parsed_turn_id = (
                turn_id if isinstance(turn_id, uuid.UUID) else uuid.UUID(str(turn_id))
            )
        except (TypeError, ValueError):
            return
        async with self._session_maker() as session:
            async with session.begin():
                turn = await session.get(AgentRuntimeTurn, parsed_turn_id)
                if turn:
                    turn.output_message_id = output_message_id

    async def get_status(self, conversation_id: str | uuid.UUID) -> dict[str, Any]:
        conv_id = self.parse_conversation_id(conversation_id)
        if conv_id is None:
            return {"conversation_id": str(conversation_id), "running": False, "status": "idle"}
        async with self._session_maker() as session:
            state = await session.get(AgentRuntimeState, conv_id)
            if state is None:
                return {"conversation_id": str(conv_id), "running": False, "status": "idle"}
            projection = await session.scalar(
                select(AgentRuntimeProjection).where(
                    AgentRuntimeProjection.conversation_id == conv_id,
                    AgentRuntimeProjection.projection_key == "runtime.status",
                )
            )
            value = dict(projection.value or {}) if projection else {}
            value.update(
                {
                    "conversation_id": str(conv_id),
                    "running": state.status in _ACTIVE_STATUSES and not _is_expired(
                        state.lease_until, _utc_now()
                    ),
                    "status": state.status,
                    "event_count": max(0, int(state.next_seq or 1) - 1),
                    "fence": int(state.fence or 0),
                    "runtime_generation": int(state.runtime_generation or 0),
                    "tenant_id": str(state.tenant_id) if state.tenant_id else None,
                    "owner_id": state.owner_id,
                    "lease_until": state.lease_until.isoformat() if state.lease_until else None,
                    "heartbeat_at": state.heartbeat_at.isoformat()
                    if state.heartbeat_at
                    else None,
                    "active_turn_id": str(state.active_turn_id) if state.active_turn_id else None,
                    "active_step_id": str(state.active_step_id) if state.active_step_id else None,
                    "started_at": state.started_at.isoformat() if state.started_at else None,
                    "ended_at": state.ended_at.isoformat() if state.ended_at else None,
                    "error": state.last_error,
                }
            )
            return value

    async def list_events(
        self,
        conversation_id: str | uuid.UUID,
        *,
        after_seq: int = 0,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        conv_id = self.parse_conversation_id(conversation_id)
        if conv_id is None:
            return []
        async with self._session_maker() as session:
            rows = (
                await session.scalars(
                    select(AgentRuntimeEvent)
                    .where(
                        AgentRuntimeEvent.conversation_id == conv_id,
                        AgentRuntimeEvent.seq > max(0, int(after_seq)),
                    )
                    .order_by(AgentRuntimeEvent.seq.asc())
                    .limit(max(1, min(int(limit), 2000)))
                )
            ).all()
            return [
                {
                    "seq": int(row.seq),
                    "event_type": row.event_type,
                    "turn_id": str(row.turn_id) if row.turn_id else None,
                    "step_id": str(row.step_id) if row.step_id else None,
                    "fence": int(row.fence),
                    "payload": row.payload or {},
                    "created_at": row.created_at.isoformat(),
                }
                for row in rows
            ]

    async def get_projections(
        self, conversation_id: str | uuid.UUID
    ) -> dict[str, Any]:
        """Return a consistent projection bundle with generic fallback metadata."""

        conv_id = self.parse_conversation_id(conversation_id)
        if conv_id is None:
            return {"conversation_id": str(conversation_id), "as_of_seq": 0, "views": {}}
        async with self._session_maker() as session:
            state = await session.get(AgentRuntimeState, conv_id)
            rows = (
                await session.scalars(
                    select(AgentRuntimeProjection)
                    .where(AgentRuntimeProjection.conversation_id == conv_id)
                    .order_by(AgentRuntimeProjection.projection_key.asc())
                )
            ).all()
            return {
                "conversation_id": str(conv_id),
                "as_of_seq": max(0, int(state.next_seq or 1) - 1) if state else 0,
                "views": {
                    row.projection_key: {
                        "state_version": int(row.schema_version),
                        "as_of_seq": int(row.as_of_seq),
                        "value": row.value or {},
                    }
                    for row in rows
                },
            }

    async def get_conversation_nodes(
        self, conversation_id: str | uuid.UUID
    ) -> dict[str, Any]:
        """Return the bounded presentation model derived from projections."""

        from agent.runtime_v2.presentation import build_conversation_nodes

        bundle = await self.get_projections(conversation_id)
        return {
            "conversation_id": bundle.get("conversation_id", str(conversation_id)),
            "as_of_seq": int(bundle.get("as_of_seq") or 0),
            "nodes": build_conversation_nodes(bundle),
        }

    async def rebuild_projections(
        self, conversation_id: str | uuid.UUID
    ) -> dict[str, Any]:
        """Deterministically rebuild all registered projections from events."""

        from agent.runtime_v2.projections import ProjectionEvent, registry

        conv_id = self.parse_conversation_id(conversation_id)
        if conv_id is None:
            return {"conversation_id": str(conversation_id), "as_of_seq": 0, "views": {}}
        async with self._session_maker() as session:
            async with session.begin():
                rows = (
                    await session.scalars(
                        select(AgentRuntimeEvent)
                        .where(AgentRuntimeEvent.conversation_id == conv_id)
                        .order_by(AgentRuntimeEvent.seq.asc())
                    )
                ).all()
                events = [
                    ProjectionEvent(
                        seq=int(row.seq),
                        event_type=row.event_type,
                        turn_id=str(row.turn_id) if row.turn_id else None,
                        step_id=str(row.step_id) if row.step_id else None,
                        fence=int(row.fence),
                        payload=dict(row.payload or {}),
                        created_at=row.created_at.isoformat(),
                    )
                    for row in rows
                ]
                for definition in registry.definitions():
                    folded_state, view = registry.fold(definition, events)
                    projection = await session.scalar(
                        select(AgentRuntimeProjection).where(
                            AgentRuntimeProjection.conversation_id == conv_id,
                            AgentRuntimeProjection.projection_key == definition.key,
                        )
                    )
                    if projection is None:
                        projection = AgentRuntimeProjection(
                            conversation_id=conv_id,
                            tenant_id=state.tenant_id if state else None,
                            projection_key=definition.key,
                        )
                        session.add(projection)
                    projection.schema_version = definition.state_version
                    projection.as_of_seq = events[-1].seq if events else 0
                    projection.state = _jsonable(folded_state)
                    projection.value = _jsonable(view)
                    projection.updated_at = _utc_now()
        return await self.get_projections(conv_id)

    async def recover_expired_runs(self) -> int:
        """Close expired leases at process startup; returns repaired run count."""

        now = _utc_now()
        repaired = 0
        async with self._session_maker() as session:
            async with session.begin():
                states = (
                    await session.scalars(
                        select(AgentRuntimeState).where(
                            AgentRuntimeState.status.in_(tuple(_ACTIVE_STATUSES))
                        )
                    )
                ).all()
                for state in states:
                    if not _is_expired(state.lease_until, now):
                        continue
                    repaired += 1
                    if state.active_turn_id:
                        turn = await session.get(AgentRuntimeTurn, state.active_turn_id)
                        if turn and turn.status == RuntimeStatus.RUNNING.value:
                            turn.status = RuntimeStatus.INTERRUPTED.value
                            turn.end_reason = RuntimeEndReason.PROCESS_INTERRUPTED.value
                            turn.completed_at = now
                    if state.active_step_id:
                        step = await session.get(AgentRuntimeStep, state.active_step_id)
                        if step and step.status == RuntimeStatus.RUNNING.value:
                            step.status = RuntimeStatus.INTERRUPTED.value
                            step.finish_reason = RuntimeEndReason.PROCESS_INTERRUPTED.value
                            step.completed_at = now
                    running_tools = (
                        await session.scalars(
                            select(ToolCall).where(
                                ToolCall.conversation_id == state.conversation_id,
                                ToolCall.status == "running",
                            )
                        )
                    ).all()
                    for tool_call in running_tools:
                        tool_call.status = "unknown_outcome"
                        tool_call.error_code = "unknown_outcome"
                        tool_call.retryable = False
                        tool_call.completed_at = now
                        tool_call.normalized_result = {
                            "schema_version": 1,
                            "status": "unknown_outcome",
                            "success": False,
                            "error_code": "unknown_outcome",
                            "error_message": (
                                "Backend restarted before tool settlement was observed. "
                                "The side effect may already have happened; inspect before retrying."
                            ),
                            "retryable": False,
                            "data_ref": str(tool_call.id),
                        }
                    state.status = RuntimeStatus.INTERRUPTED.value
                    state.owner_id = None
                    state.lease_until = None
                    state.heartbeat_at = None
                    state.active_turn_id = None
                    state.active_step_id = None
                    state.ended_at = now
                    state.last_error = {
                        "code": "LEASE_EXPIRED",
                        "message": "Recovered an unfinished runtime after process interruption.",
                    }
                    event = await self._append_event_in_session(
                        session,
                        state,
                        event_type="runtime_repaired",
                        turn_id=None,
                        payload=state.last_error,
                    )
                    await self._upsert_projection_in_session(
                        session,
                        state,
                        key="runtime.status",
                        as_of_seq=event.seq,
                        value={
                            "running": False,
                            "status": RuntimeStatus.INTERRUPTED.value,
                            "ended_at": now.isoformat(),
                            "end_reason": RuntimeEndReason.PROCESS_INTERRUPTED.value,
                            "error": state.last_error,
                        },
                    )
        if repaired:
            logger.warning("Recovered %s expired Agent runtime lease(s)", repaired)
        return repaired
