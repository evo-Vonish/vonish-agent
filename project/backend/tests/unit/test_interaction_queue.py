"""Interaction queue — several interaction tools in one round must all be asked.

Regression: when a round emitted two ask_user_question tools, only the first
paused; the second's interaction was dropped even though its tool_call already
got a placeholder tool response, so the agent believed it was answered. The
queue asks them one-by-one instead.
"""
import pytest

from agent.agent_loop import AgentLoop


def _q(qid: str) -> dict:
    return {"id": qid, "type": "ask_user_question", "title": f"Q {qid}"}


@pytest.mark.anyio
async def test_single_interaction_has_no_queue():
    loop = AgentLoop()
    cid = "conv-single"
    loop.set_waiting(cid, _q("a"))
    assert loop.is_waiting(cid)
    assert (loop.get_interaction(cid) or {}).get("id") == "a"

    await loop.resume_from_interaction(cid, {"choice": "ansA"})
    assert not loop.is_waiting(cid)  # pause event popped on resume
    # nothing queued → advance is a no-op and stays not-waiting
    assert loop._advance_interaction_queue(cid) is False
    assert not loop.is_waiting(cid)
    assert cid not in loop._interaction_queue


@pytest.mark.anyio
async def test_two_interactions_are_asked_in_sequence():
    loop = AgentLoop()
    cid = "conv-two"
    # simulate the batch handler: first pauses now, the rest queue
    loop.set_waiting(cid, _q("a"))
    loop._interaction_queue[cid] = [_q("b")]

    # Q "a" is current
    assert (loop.get_interaction(cid) or {}).get("id") == "a"
    await loop.resume_from_interaction(cid, {"choice": "ansA"})
    assert not loop.is_waiting(cid)

    # answering "a" advances to "b" — it is NOT dropped
    assert loop._advance_interaction_queue(cid) is True
    assert loop.is_waiting(cid)
    assert (loop.get_interaction(cid) or {}).get("id") == "b"

    await loop.resume_from_interaction(cid, {"choice": "ansB"})
    assert loop._advance_interaction_queue(cid) is False
    assert not loop.is_waiting(cid)
    assert cid not in loop._interaction_queue


@pytest.mark.anyio
async def test_three_interactions_drain_fully():
    loop = AgentLoop()
    cid = "conv-three"
    loop.set_waiting(cid, _q("a"))
    loop._interaction_queue[cid] = [_q("b"), _q("c")]

    seen = []
    while loop.is_waiting(cid):
        seen.append((loop.get_interaction(cid) or {}).get("id"))
        await loop.resume_from_interaction(cid, {"choice": "ok"})
        loop._advance_interaction_queue(cid)

    assert seen == ["a", "b", "c"]
    assert cid not in loop._interaction_queue


def test_cancel_clears_the_whole_queue():
    loop = AgentLoop()
    cid = "conv-cancel"
    loop.set_waiting(cid, _q("a"))
    loop._interaction_queue[cid] = [_q("b"), _q("c")]

    loop.cancel_interaction(cid)
    assert not loop.is_waiting(cid)
    assert cid not in loop._interaction_queue
    assert loop._advance_interaction_queue(cid) is False


def test_advance_with_no_state_is_safe():
    loop = AgentLoop()
    assert loop._advance_interaction_queue("never-seen") is False
