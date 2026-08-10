from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from db.models import MemoryDeletionLedger, MemoryProjectionJob
from services import memory_projection


@pytest.mark.asyncio
async def test_completed_turn_projection_is_durable_and_processed(monkeypatch) -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    session_maker = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(MemoryProjectionJob.__table__.create)
        await connection.run_sync(MemoryDeletionLedger.__table__.create)

    calls: list[dict] = []

    class FakeClient:
        async def capture_turn(self, **kwargs):
            calls.append(kwargs)
            return {"accepted_ids": ["remote-1"], "total_count": 2}

    monkeypatch.setattr(memory_projection, "get_session_maker", lambda: session_maker)
    monkeypatch.setattr(memory_projection, "get_tencentdb_memory_client", lambda: FakeClient())
    monkeypatch.setattr(memory_projection.settings, "tencentdb_memory_mode", "active")
    monkeypatch.setattr(memory_projection.settings, "tencentdb_memory_capture_enabled", True)
    monkeypatch.setattr(memory_projection.settings, "tencentdb_memory_skill_enabled", False)
    monkeypatch.setattr(memory_projection.settings, "tencentdb_memory_outbox_batch_size", 20)

    user_id = uuid4()
    conversation_id = uuid4()
    assistant_id = uuid4()
    async with session_maker() as db:
        jobs = await memory_projection.enqueue_completed_turn(
            db,
            user_id=user_id,
            conversation_id=conversation_id,
            assistant_message_id=assistant_id,
            user_text="remember this",
            assistant_text="acknowledged",
        )
        assert jobs[0].status == "pending"
        await db.commit()

    assert await memory_projection.process_projection_batch() == 1
    async with session_maker() as db:
        row = (await db.execute(select(MemoryProjectionJob))).scalar_one()

    await engine.dispose()
    assert row.status == "completed"
    assert row.provider_result["accepted_ids"] == ["remote-1"]
    assert calls[0]["session_id"] == str(conversation_id)
    assert calls[0]["user_id"] == str(user_id)


@pytest.mark.asyncio
async def test_purge_ledger_reports_unverifiable_derived_layers(monkeypatch) -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    session_maker = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(MemoryProjectionJob.__table__.create)
        await connection.run_sync(MemoryDeletionLedger.__table__.create)

    class FakeClient:
        async def memory_operation(self, operation, **kwargs):
            if operation == "conversation.delete":
                return {"deleted_count": 2}
            if operation == "atomic.query":
                return {"items": [{"id": "a1"}]}
            if operation == "atomic.delete":
                return {"deleted_count": 1}
            raise AssertionError(operation)

    monkeypatch.setattr(memory_projection, "get_session_maker", lambda: session_maker)
    monkeypatch.setattr(memory_projection, "get_tencentdb_memory_client", lambda: FakeClient())
    monkeypatch.setattr(memory_projection.settings, "tencentdb_memory_mode", "active")
    monkeypatch.setattr(memory_projection.settings, "tencentdb_memory_outbox_batch_size", 20)

    async with session_maker() as db:
        await memory_projection.enqueue_conversation_purge(
            db,
            user_id=uuid4(),
            conversation_id=uuid4(),
            reason="test deletion",
        )
        await db.commit()

    assert await memory_projection.process_projection_batch() == 1
    async with session_maker() as db:
        ledger = (await db.execute(select(MemoryDeletionLedger))).scalar_one()

    await engine.dispose()
    assert ledger.status == "partial_upstream_limit"
    assert ledger.details["unverified_layers"] == ["l1_jsonl", "l2", "l3", "backups"]
