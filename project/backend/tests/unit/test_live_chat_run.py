"""Regression tests for the in-process SSE tail layered over Runtime V2."""

from __future__ import annotations

import asyncio
import re

import pytest

from api.chat import LiveChatRun
from core.streaming import sse_event


def _event_id(frame: str) -> int:
    match = re.search(r"^id:\s*(\d+)\s*$", frame, flags=re.MULTILINE)
    assert match is not None
    return int(match.group(1))


@pytest.mark.asyncio
async def test_live_chat_run_uses_absolute_cursor_after_history_trim() -> None:
    run = LiveChatRun("conversation-1", "test-model", max_history_events=100)
    for index in range(105):
        await run.publish(sse_event("text_delta", {"content": str(index)}))
    await run.close()

    replay = [frame async for frame in run.stream(after=102)]
    assert [_event_id(frame) for frame in replay] == [103, 104, 105]

    summary = run.summary()
    assert summary["event_count"] == 105
    assert summary["history_event_count"] == 100
    assert summary["replay_available_from"] == 6


@pytest.mark.asyncio
async def test_live_chat_run_reports_replay_gap_without_renumbering_tail() -> None:
    run = LiveChatRun("conversation-2", "test-model", max_history_events=100)
    for index in range(105):
        await run.publish(sse_event("text_delta", {"content": str(index)}))
    await run.close()

    replay = [frame async for frame in run.stream(after=1)]
    assert "\"replay_gap\": true" in replay[0]
    assert _event_id(replay[0]) == 5
    assert [_event_id(frame) for frame in replay[1:4]] == [6, 7, 8]
    assert _event_id(replay[-1]) == 105


@pytest.mark.asyncio
async def test_live_chat_run_subscribe_boundary_does_not_drop_publish() -> None:
    run = LiveChatRun("conversation-3", "test-model")
    keep_alive = asyncio.Event()
    run.task = asyncio.create_task(keep_alive.wait())
    stream = run.stream(after=0)

    pending = asyncio.create_task(anext(stream))
    await asyncio.sleep(0)
    await run.publish(sse_event("text_delta", {"content": "arrived"}))

    frame = await asyncio.wait_for(pending, timeout=1)
    assert _event_id(frame) == 1
    assert "arrived" in frame

    await run.close()
    with pytest.raises(StopAsyncIteration):
        await anext(stream)
    keep_alive.set()
    await run.task


@pytest.mark.asyncio
async def test_slow_subscriber_is_dropped_without_blocking_agent_publish() -> None:
    run = LiveChatRun("conversation-4", "test-model", subscriber_queue_size=32)
    keep_alive = asyncio.Event()
    run.task = asyncio.create_task(keep_alive.wait())
    stream = run.stream(after=0)

    first_pending = asyncio.create_task(anext(stream))
    await asyncio.sleep(0)
    await run.publish(sse_event("text_delta", {"content": "0"}))
    first = await asyncio.wait_for(first_pending, timeout=1)
    assert _event_id(first) == 1

    for index in range(1, 40):
        await run.publish(sse_event("text_delta", {"content": str(index)}))

    assert len(run.subscribers) == 0
    with pytest.raises(StopAsyncIteration):
        await anext(stream)

    replay = run.stream(after=1)
    second = await anext(replay)
    assert _event_id(second) == 2
    await replay.aclose()
    await run.close()
    keep_alive.set()
    await run.task
