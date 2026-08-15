"""Database-backed admission, fencing, and crash-repair tests."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import agent.runtime_v2.service as runtime_service_module
import agent.runtime_v2.compaction as compaction_module
from agent.runtime_v2.compaction import CompactionService
from agent.runtime_v2.contracts import RuntimeEndReason, RuntimeStatus
from agent.runtime_v2.projections import registry as projection_registry
from agent.runtime_v2.service import (
    RuntimeAlreadyRunning,
    RuntimeLeaseLost,
    RuntimeService,
)
from db.models import (
    AgentRuntimeEvent,
    AgentRuntimeProjection,
    AgentRuntimeState,
    AgentRuntimeTurn,
    AgentCompaction,
    AgentPreparedRequest,
    Base,
    Conversation,
    ToolCall,
    User,
)
from db.session import (
    RUNTIME_SCHEMA_VERSION,
    _commit_runtime_schema_version,
    _prepare_runtime_schema_version,
)


@pytest.fixture
async def runtime_db(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'runtime.db'}")
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    monkeypatch.setattr(runtime_service_module, "get_session_maker", lambda: maker)
    monkeypatch.setattr(compaction_module, "get_session_maker", lambda: maker)

    async with maker() as session:
        user = User(username="tenant", email="tenant@example.test")
        session.add(user)
        await session.flush()
        conversation = Conversation(user_id=user.id, title="runtime")
        session.add(conversation)
        await session.commit()
        conversation_id = conversation.id
        tenant_id = user.id

    try:
        yield maker, conversation_id, tenant_id
    finally:
        await engine.dispose()


@pytest.mark.anyio
async def test_runtime_schema_gate_upgrades_legacy_and_rejects_future(tmp_path) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'schema.db'}")
    try:
        async with engine.begin() as connection:
            assert await _prepare_runtime_schema_version(connection) == 0
            await _commit_runtime_schema_version(connection)
            current = await connection.scalar(
                text(
                    "SELECT schema_version FROM agent_runtime_schema_metadata "
                    "WHERE id = 1"
                )
            )
            assert current == RUNTIME_SCHEMA_VERSION
            await connection.execute(
                text(
                    "UPDATE agent_runtime_schema_metadata SET schema_version = :version "
                    "WHERE id = 1"
                ),
                {"version": RUNTIME_SCHEMA_VERSION + 1},
            )

        with pytest.raises(RuntimeError, match="Unsupported Agent Runtime"):
            async with engine.begin() as connection:
                await _prepare_runtime_schema_version(connection)
    finally:
        await engine.dispose()


@pytest.mark.anyio
async def test_concurrent_admission_has_one_owner_and_exactly_one_end(runtime_db) -> None:
    maker, conversation_id, tenant_id = runtime_db
    service = RuntimeService()

    async def admit(index: int):
        try:
            return await service.start_turn(conversation_id, owner_id=f"owner-{index}")
        except RuntimeAlreadyRunning:
            return None

    handles = await asyncio.gather(*(admit(index) for index in range(100)))
    winners = [handle for handle in handles if handle is not None]
    assert len(winners) == 1
    handle = winners[0]
    assert handle.tenant_id == tenant_id

    await service.end_turn(
        handle,
        status=RuntimeStatus.COMPLETED.value,
        end_reason=RuntimeEndReason.COMPLETED.value,
    )
    # Idempotent settlement must not emit a second terminal event.
    await service.end_turn(
        handle,
        status=RuntimeStatus.FAILED.value,
        end_reason=RuntimeEndReason.RUNTIME_ERROR.value,
    )

    async with maker() as session:
        turns = (await session.scalars(select(AgentRuntimeTurn))).all()
        events = (await session.scalars(select(AgentRuntimeEvent))).all()
        state = await session.get(AgentRuntimeState, conversation_id)

    assert len(turns) == 1
    assert turns[0].status == RuntimeStatus.COMPLETED.value
    assert sum(event.event_type == "turn_ended" for event in events) == 1
    assert sum(event.event_type == "lease_acquired" for event in events) == 1
    assert sum(event.event_type == "lease_released" for event in events) == 1
    assert state is not None and state.owner_id is None
    assert state.runtime_generation == 1


@pytest.mark.anyio
async def test_recovery_marks_inflight_side_effect_as_unknown_outcome(runtime_db) -> None:
    maker, conversation_id, tenant_id = runtime_db
    service = RuntimeService()
    handle = await service.start_turn(conversation_id, owner_id="lost-owner")
    assert handle is not None

    async with maker() as session:
        state = await session.get(AgentRuntimeState, conversation_id)
        assert state is not None
        state.lease_until = datetime.now(timezone.utc) - timedelta(minutes=1)
        session.add(
            ToolCall(
                conversation_id=conversation_id,
                tenant_id=tenant_id,
                tool_name="write_to_file",
                external_call_id="call-side-effect",
                arguments={"path": "result.txt"},
                status="running",
                fence=handle.fence,
                started_at=datetime.now(timezone.utc),
            )
        )
        await session.commit()

    assert await service.recover_expired_runs() == 1

    async with maker() as session:
        tool = await session.scalar(
            select(ToolCall).where(ToolCall.external_call_id == "call-side-effect")
        )
        state = await session.get(AgentRuntimeState, conversation_id)

    assert tool is not None
    assert tool.status == "unknown_outcome"
    assert tool.error_code == "unknown_outcome"
    assert tool.retryable is False
    assert tool.normalized_result["status"] == "unknown_outcome"
    assert state is not None and state.status == RuntimeStatus.INTERRUPTED.value
    assert state.owner_id is None


@pytest.mark.anyio
async def test_stale_fence_cannot_write_after_takeover(runtime_db) -> None:
    maker, conversation_id, _tenant_id = runtime_db
    service = RuntimeService()
    stale = await service.start_turn(conversation_id, owner_id="stale-owner")

    async with maker() as session:
        state = await session.get(AgentRuntimeState, conversation_id)
        assert state is not None
        state.lease_until = datetime.now(timezone.utc) - timedelta(minutes=1)
        await session.commit()

    assert await service.recover_expired_runs() == 1
    current = await service.start_turn(conversation_id, owner_id="current-owner")
    assert current.fence > stale.fence

    with pytest.raises(RuntimeLeaseLost):
        await service.set_status(
            stale,
            RuntimeStatus.RUNNING.value,
            payload={"invalid": "late write"},
        )

    await service.end_turn(
        current,
        status=RuntimeStatus.COMPLETED.value,
        end_reason=RuntimeEndReason.COMPLETED.value,
    )


@pytest.mark.anyio
async def test_projection_version_upgrade_replays_history_before_tail(runtime_db) -> None:
    maker, conversation_id, _tenant_id = runtime_db
    service = RuntimeService()
    key = "runtime.test.hot-upgrade"

    class CountingProjection:
        def __init__(self, version: int) -> None:
            self.state_version = version
            self.key = key

        def init(self):
            return {"turns_started": 0, "version": self.state_version}

        def apply(self, previous, event):
            if event.event_type != "turn_started":
                return previous
            return {
                **previous,
                "turns_started": int(previous.get("turns_started", 0)) + 1,
            }

        def view(self, state):
            return dict(state)

    projection_registry.register(CountingProjection(1))
    try:
        first = await service.start_turn(conversation_id, owner_id="projection-v1")
        await service.end_turn(
            first,
            status=RuntimeStatus.COMPLETED.value,
            end_reason=RuntimeEndReason.COMPLETED.value,
        )

        projection_registry.register(CountingProjection(2))
        second = await service.start_turn(conversation_id, owner_id="projection-v2")

        bundle = await service.get_projections(conversation_id)
        upgraded = bundle["views"][key]
        assert upgraded["state_version"] == 2
        assert upgraded["value"] == {"turns_started": 2, "version": 2}

        await service.end_turn(
            second,
            status=RuntimeStatus.COMPLETED.value,
            end_reason=RuntimeEndReason.COMPLETED.value,
        )
    finally:
        projection_registry.unregister(key)


@pytest.mark.anyio
async def test_compaction_lifecycle_is_atomic_and_orphans_clear_projection(runtime_db) -> None:
    maker, conversation_id, _tenant_id = runtime_db
    runtime = RuntimeService()
    compactions = CompactionService()
    handle = await runtime.start_turn(conversation_id, owner_id="compaction-owner")
    messages = [
        {"id": "old", "role": "user", "content": "old context"},
        {"id": "new", "role": "user", "content": "current context"},
    ]

    committed_plan = await compactions.plan_and_record_shadow(
        handle=handle,
        step_id=None,
        messages=messages,
        token_before=220000,
    )
    async with maker() as session:
        row = await session.get(AgentCompaction, committed_plan.id)
        events = (
            await session.scalars(
                select(AgentRuntimeEvent).where(
                    AgentRuntimeEvent.conversation_id == conversation_id
                )
            )
        ).all()
        projection = await session.scalar(
            select(AgentRuntimeProjection).where(
                AgentRuntimeProjection.conversation_id == conversation_id,
                AgentRuntimeProjection.projection_key == "context.compaction",
            )
        )
    assert row is not None and row.status == "planned"
    assert any(event.event_type == "compaction_shadow_planned" for event in events)
    assert projection is not None
    assert projection.value["pending"]["compaction_id"] == str(committed_plan.id)

    committed = await compactions.commit_and_record_shadow(
        handle=handle,
        compaction_id=committed_plan.id,
        step_id=None,
    )
    assert committed is not None and committed.status == "committed"
    async with maker() as session:
        events = (
            await session.scalars(
                select(AgentRuntimeEvent).where(
                    AgentRuntimeEvent.conversation_id == conversation_id
                )
            )
        ).all()
        projection = await session.scalar(
            select(AgentRuntimeProjection).where(
                AgentRuntimeProjection.conversation_id == conversation_id,
                AgentRuntimeProjection.projection_key == "context.compaction",
            )
        )
    assert sum(event.event_type == "compaction_shadow_committed" for event in events) == 1
    assert projection is not None and projection.value["pending"] is None
    assert projection.value["latest"]["compaction_id"] == str(committed_plan.id)

    orphan = await compactions.plan_and_record_shadow(
        handle=handle,
        step_id=None,
        messages=messages,
        token_before=225000,
    )
    async with maker() as session:
        row = await session.get(AgentCompaction, orphan.id)
        assert row is not None
        row.planned_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        await session.commit()

    assert await compactions.repair_orphans(older_than_minutes=1) == 1
    async with maker() as session:
        row = await session.get(AgentCompaction, orphan.id)
        projection = await session.scalar(
            select(AgentRuntimeProjection).where(
                AgentRuntimeProjection.conversation_id == conversation_id,
                AgentRuntimeProjection.projection_key == "context.compaction",
            )
        )
    assert row is not None and row.status == "abandoned"
    assert projection is not None and projection.value["pending"] is None
    assert projection.value["last_abandoned"]["compaction_id"] == str(orphan.id)

    await runtime.end_turn(
        handle,
        status=RuntimeStatus.COMPLETED.value,
        end_reason=RuntimeEndReason.COMPLETED.value,
    )


@pytest.mark.anyio
async def test_prepared_request_is_reconstructable_without_secret_payload(runtime_db) -> None:
    maker, conversation_id, _tenant_id = runtime_db
    runtime = RuntimeService()
    secret = "sk-runtime-v2-must-not-persist"
    handle = await runtime.start_turn(conversation_id, owner_id="prepared-owner")
    step_id = await runtime.start_step(
        handle,
        ordinal=1,
        model="deepseek-v4-pro",
        provider="deepseek",
    )
    request_id = await runtime.record_prepared_request(
        handle,
        step_id=step_id,
        model="deepseek-v4-pro",
        provider="deepseek",
        system_prompt=f"system {secret}",
        messages=[{"role": "user", "content": f"message {secret}"}],
        tools=[{"name": "read_file", "token": secret}],
        estimated_tokens=42,
        context_epoch=3,
        history_bounds={"first_index": 0, "last_index": 0},
        generation={"reasoning_effort": "max"},
    )

    async with maker() as session:
        prepared = await session.get(AgentPreparedRequest, request_id)
        events = (
            await session.scalars(
                select(AgentRuntimeEvent).where(
                    AgentRuntimeEvent.conversation_id == conversation_id,
                    AgentRuntimeEvent.event_type == "provider_request_prepared",
                )
            )
        ).all()
    assert prepared is not None
    audit_surface = str(
        {
            "model": prepared.model,
            "provider": prepared.provider,
            "history_bounds": prepared.history_bounds,
            "generation": prepared.generation,
            "redactions": prepared.redactions,
            "events": [event.payload for event in events],
        }
    )
    assert secret not in audit_surface
    assert len(prepared.system_hash) == 64
    assert len(prepared.messages_hash) == 64
    assert len(prepared.tools_hash) == 64
    assert prepared.redactions == {"raw_prompt_stored": False, "secrets_stored": False}

    await runtime.end_turn(
        handle,
        status=RuntimeStatus.COMPLETED.value,
        end_reason=RuntimeEndReason.COMPLETED.value,
    )
