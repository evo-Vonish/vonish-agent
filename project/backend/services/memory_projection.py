"""Durable transactional projection queue for TencentDB Agent Memory.

VonishAgent's SQL message journal remains canonical. External L0/Skill state is
an at-least-once projection: enqueue happens in the same transaction as the
assistant message, then a background worker performs bounded, retryable writes.
The upstream v2.0.0 API has no idempotency key, so the queue can prevent normal
duplicates but cannot promise exactly-once delivery across a crash after the
remote response and before the local completion commit.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import settings
from core.logging import get_logger
from db.models import MemoryDeletionLedger, MemoryProjectionJob
from db.session import get_session_maker
from services.tencentdb_memory import (
    TencentMemoryError,
    _trim_upstream_message,
    get_tencentdb_memory_client,
)


logger = get_logger(__name__)

_worker_task: asyncio.Task[None] | None = None
_stop_event: asyncio.Event | None = None


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


async def _enqueue(
    db: AsyncSession,
    *,
    user_id: UUID,
    conversation_id: UUID | None,
    session_id: str,
    operation: str,
    payload: dict[str, Any],
    idempotency_key: str,
) -> MemoryProjectionJob:
    existing = (
        await db.execute(
            select(MemoryProjectionJob).where(
                MemoryProjectionJob.idempotency_key == idempotency_key
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    job = MemoryProjectionJob(
        user_id=user_id,
        conversation_id=conversation_id,
        session_id=session_id,
        operation=operation,
        payload=payload,
        idempotency_key=idempotency_key,
        status="pending",
        attempts=0,
        max_attempts=settings.tencentdb_memory_outbox_max_attempts,
        next_attempt_at=_utcnow(),
    )
    db.add(job)
    return job


async def enqueue_completed_turn(
    db: AsyncSession,
    *,
    user_id: UUID,
    conversation_id: UUID,
    assistant_message_id: UUID,
    user_text: str,
    assistant_text: str,
) -> list[MemoryProjectionJob]:
    """Queue enabled memory and Skill projections inside the caller transaction."""

    if settings.tencentdb_memory_mode == "disabled":
        return []
    payload = {"user_text": user_text, "assistant_text": assistant_text}
    jobs: list[MemoryProjectionJob] = []
    if settings.tencentdb_memory_capture_enabled:
        jobs.append(
            await _enqueue(
                db,
                user_id=user_id,
                conversation_id=conversation_id,
                session_id=str(conversation_id),
                operation="capture_memory_turn",
                payload=payload,
                idempotency_key=f"memory-turn:{assistant_message_id}",
            )
        )
    if settings.tencentdb_memory_skill_enabled:
        jobs.append(
            await _enqueue(
                db,
                user_id=user_id,
                conversation_id=conversation_id,
                session_id=str(conversation_id),
                operation="capture_skill_turn",
                payload=payload,
                idempotency_key=f"skill-turn:{assistant_message_id}",
            )
        )
    return jobs


async def enqueue_skill_archive(
    db: AsyncSession,
    *,
    user_id: UUID,
    conversation_id: UUID,
    reason: str,
) -> MemoryProjectionJob | None:
    if (
        settings.tencentdb_memory_mode == "disabled"
        or not settings.tencentdb_memory_skill_enabled
    ):
        return None
    # Repeated stops are intentionally collapsed per conversation/reason.
    return await _enqueue(
        db,
        user_id=user_id,
        conversation_id=conversation_id,
        session_id=str(conversation_id),
        operation="archive_skill_conversation",
        payload={"reason": reason[:2000]},
        idempotency_key=f"skill-archive:{conversation_id}:{reason[:80]}",
    )


async def enqueue_conversation_purge(
    db: AsyncSession,
    *,
    user_id: UUID,
    conversation_id: UUID,
    reason: str,
) -> MemoryProjectionJob | None:
    """Queue the strongest deletion upstream v2.0.0 can perform.

    L0 and session-addressable L1 are removed. The resulting ledger is always
    marked partial because v2.0.0 cannot prove cascade into JSONL/L2/L3.
    """

    if settings.tencentdb_memory_mode == "disabled":
        return None
    ledger = MemoryDeletionLedger(
        user_id=user_id,
        target_kind="conversation",
        target_id=str(conversation_id),
        status="requested",
        details={"reason": reason, "provider": "tencentdb-agent-memory-v2.0.0"},
    )
    db.add(ledger)
    await db.flush()
    return await _enqueue(
        db,
        user_id=user_id,
        conversation_id=conversation_id,
        session_id=str(conversation_id),
        operation="purge_conversation",
        payload={"reason": reason, "ledger_id": str(ledger.id)},
        idempotency_key=f"purge-conversation:{conversation_id}:{ledger.id}",
    )


def _skill_messages(payload: dict[str, Any]) -> list[dict[str, str]]:
    messages: list[dict[str, str]] = []
    user_text = _trim_upstream_message(str(payload.get("user_text") or ""))
    assistant_text = _trim_upstream_message(str(payload.get("assistant_text") or ""))
    if user_text:
        messages.append({"role": "user", "content": user_text})
    if assistant_text:
        messages.append({"role": "assistant", "content": assistant_text})
    return messages


async def _execute_job(db: AsyncSession, job: MemoryProjectionJob) -> dict[str, Any]:
    client = get_tencentdb_memory_client()
    user_id = str(job.user_id)
    payload = dict(job.payload or {})

    if job.operation == "capture_memory_turn":
        return await client.capture_turn(
            user_id=user_id,
            session_id=job.session_id,
            user_text=str(payload.get("user_text") or ""),
            assistant_text=str(payload.get("assistant_text") or ""),
        )
    if job.operation == "capture_skill_turn":
        messages = _skill_messages(payload)
        if not messages:
            return {"status": "empty"}
        return await client.skill_operation(
            "conversation.add",
            user_id=user_id,
            payload={"session_id": job.session_id, "messages": messages},
        )
    if job.operation == "archive_skill_conversation":
        return await client.skill_operation(
            "conversation.force_archive",
            user_id=user_id,
            payload={
                "session_id": job.session_id,
                "reason": str(payload.get("reason") or "conversation stopped")[:2000],
            },
        )
    if job.operation == "purge_conversation":
        l0 = await client.memory_operation(
            "conversation.delete",
            user_id=user_id,
            payload={"session_id": job.session_id},
        )
        l1_query = await client.memory_operation(
            "atomic.query",
            user_id=user_id,
            payload={"session_id": job.session_id, "limit": 100},
        )
        raw_items = l1_query.get("items") or []
        atomic_ids = [
            str(item.get("id"))
            for item in raw_items
            if isinstance(item, dict) and item.get("id")
        ]
        l1: dict[str, Any] = {"deleted_count": 0}
        if atomic_ids:
            l1 = await client.memory_operation(
                "atomic.delete",
                user_id=user_id,
                payload={"session_id": job.session_id, "ids": atomic_ids},
            )
        ledger_id = payload.get("ledger_id")
        if ledger_id:
            try:
                ledger = await db.get(MemoryDeletionLedger, UUID(str(ledger_id)))
            except ValueError:
                ledger = None
            if ledger is not None:
                ledger.status = "partial_upstream_limit"
                ledger.details = {
                    **dict(ledger.details or {}),
                    "l0": l0,
                    "l1": l1,
                    "unverified_layers": ["l1_jsonl", "l2", "l3", "backups"],
                    "warning": "Upstream v2.0.0 has no verifiable cascade purge",
                }
        return {"l0": l0, "l1": l1, "purge_status": "partial_upstream_limit"}
    raise ValueError(f"Unknown memory projection operation: {job.operation}")


async def process_projection_batch() -> int:
    """Claim and process one bounded batch. Exposed for deterministic tests."""

    session_maker = get_session_maker()
    now = _utcnow()
    async with session_maker() as db:
        stmt = (
            select(MemoryProjectionJob)
            .where(
                MemoryProjectionJob.status == "pending",
                MemoryProjectionJob.next_attempt_at <= now,
            )
            .order_by(MemoryProjectionJob.created_at.asc())
            .limit(settings.tencentdb_memory_outbox_batch_size)
            .with_for_update(skip_locked=True)
        )
        jobs = (await db.execute(stmt)).scalars().all()
        for job in jobs:
            job.status = "processing"
            job.attempts += 1
        await db.commit()

    processed = 0
    for claimed in jobs:
        async with session_maker() as db:
            job = await db.get(MemoryProjectionJob, claimed.id)
            if job is None or job.status != "processing":
                continue
            try:
                result = await _execute_job(db, job)
                job.provider_result = result
                job.status = "completed"
                job.completed_at = _utcnow()
                job.last_error = None
            except Exception as exc:  # keep chat independent of projection failures
                retryable = job.attempts < job.max_attempts
                job.status = "pending" if retryable else "failed"
                code = exc.code if isinstance(exc, TencentMemoryError) else None
                job.last_error = (
                    f"{type(exc).__name__}: {str(exc)[:1000]}"
                    + (f" (code={code})" if code is not None else "")
                )
                if retryable:
                    delay = min(300, 2 ** min(job.attempts, 8))
                    job.next_attempt_at = _utcnow() + timedelta(seconds=delay)
                logger.warning(
                    "Memory projection %s attempt %s/%s failed: %s",
                    job.operation,
                    job.attempts,
                    job.max_attempts,
                    type(exc).__name__,
                )
            await db.commit()
            processed += 1
    return processed


async def _run_worker(stop_event: asyncio.Event) -> None:
    # Recover rows whose process died after claiming them.
    session_maker = get_session_maker()
    async with session_maker() as db:
        stale_before = _utcnow() - timedelta(minutes=5)
        await db.execute(
            update(MemoryProjectionJob)
            .where(
                MemoryProjectionJob.status == "processing",
                MemoryProjectionJob.updated_at < stale_before,
            )
            .values(status="pending", next_attempt_at=_utcnow())
        )
        await db.commit()

    while not stop_event.is_set():
        try:
            processed = await process_projection_batch()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            processed = 0
            logger.warning("Memory projection worker degraded: %s", type(exc).__name__)
        if processed:
            await asyncio.sleep(0)
            continue
        try:
            await asyncio.wait_for(
                stop_event.wait(),
                timeout=settings.tencentdb_memory_outbox_poll_seconds,
            )
        except TimeoutError:
            pass


def start_memory_projection_worker() -> None:
    global _worker_task, _stop_event
    if (
        settings.tencentdb_memory_mode == "disabled"
        or not settings.tencentdb_memory_outbox_enabled
        or _worker_task is not None
    ):
        return
    _stop_event = asyncio.Event()
    _worker_task = asyncio.create_task(_run_worker(_stop_event))
    logger.info("TencentDB memory projection worker started")


async def shutdown_memory_projection_worker() -> None:
    global _worker_task, _stop_event
    if _worker_task is None:
        return
    if _stop_event is not None:
        _stop_event.set()
    try:
        await asyncio.wait_for(_worker_task, timeout=10)
    except TimeoutError:
        _worker_task.cancel()
        await asyncio.gather(_worker_task, return_exceptions=True)
    finally:
        _worker_task = None
        _stop_event = None
