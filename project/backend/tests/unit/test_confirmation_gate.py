"""Regression tests for P0 confirmation / path containment gates."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from agent.agent_loop import AgentLoop
from agent.tool_executor import ToolCallRequest, ToolExecutor, _path_within
from agent.tool_registry import register_default_tools
from db.models import Conversation, User, UserMemory


def test_path_within_rejects_prefix_sibling(tmp_path: Path) -> None:
    workspace = tmp_path / "abc"
    sibling = tmp_path / "abcdef"
    workspace.mkdir()
    sibling.mkdir()
    assert _path_within(workspace / "file.txt", workspace)
    assert not _path_within(sibling, workspace)


@pytest.mark.anyio
async def test_write_to_file_requires_confirmation_without_flag(tmp_path, monkeypatch) -> None:
    register_default_tools()
    monkeypatch.setattr("agent.tool_executor.settings.workspace_root", str(tmp_path))
    monkeypatch.setattr("agent.tool_executor.settings.auth_required", False)

    with patch("api.prompt.get_enabled_tools", return_value={"write_to_file"}):
        executor = ToolExecutor()
        result = await executor.execute(
            ToolCallRequest(
                tool_name="write_to_file",
                arguments={"path": "x.txt", "content": "hello"},
                conversation_id="conv-confirm",
                call_id="c1",
            )
        )

    assert result.requires_confirmation is True
    assert result.success is False
    assert isinstance(result.result, dict)
    assert result.result.get("interaction_required") is True
    assert result.result["interaction"]["pending_tool"] == {
        "tool_name": "write_to_file",
        "arguments": {"path": "x.txt", "content": "hello"},
        "call_id": "c1",
    }
    assert not (tmp_path / "conv-confirm" / "x.txt").exists()


@pytest.mark.anyio
async def test_write_to_file_runs_when_confirmed(tmp_path, monkeypatch) -> None:
    register_default_tools()
    monkeypatch.setattr("agent.tool_executor.settings.workspace_root", str(tmp_path))
    monkeypatch.setattr("agent.tool_executor.settings.auth_required", False)

    with patch("api.prompt.get_enabled_tools", return_value={"write_to_file"}):
        executor = ToolExecutor()
        result = await executor.execute(
            ToolCallRequest(
                tool_name="write_to_file",
                arguments={"path": "y.txt", "content": "ok"},
                conversation_id="conv-ok",
                call_id="c2",
                confirmed=True,
                permission_mode="workspace",
                directory_access_mode="locked_workspace",
            )
        )

    assert result.requires_confirmation is False
    assert result.success is True
    assert (tmp_path / "conv-ok" / "y.txt").read_text(encoding="utf-8") == "ok"


@pytest.mark.anyio
async def test_approved_memory_tool_replays_exact_pending_call_and_persists(
    monkeypatch,
) -> None:
    register_default_tools()
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    session_maker = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(User.__table__.create)
        await connection.run_sync(Conversation.__table__.create)
        await connection.run_sync(UserMemory.__table__.create)

    async with session_maker() as db:
        user = User(username="approval-memory-user")
        db.add(user)
        await db.flush()
        conversation = Conversation(user_id=user.id, title="approval-memory")
        db.add(conversation)
        await db.commit()
        conversation_id = str(conversation.id)

    monkeypatch.setattr("db.session.get_session_maker", lambda: session_maker)
    executor = ToolExecutor()
    monkeypatch.setattr("agent.tool_executor.get_tool_executor", lambda: executor)
    loop = AgentLoop()
    arguments = {
        "content": "browser approval memory marker",
        "memoryType": "fact",
        "confidence": 1,
    }

    with patch(
        "api.prompt.get_enabled_tools",
        return_value={"remember_user_memory"},
    ):
        gated = await executor.execute(
            ToolCallRequest(
                tool_name="remember_user_memory",
                arguments=arguments,
                call_id="memory-call-1",
                conversation_id=conversation_id,
            )
        )
        resolved = await loop._execute_approved_pending_tool(
            conversation_id=conversation_id,
            interaction=gated.result["interaction"],
            response={"choice": "approve"},
            workspace_id=None,
            permission_mode="full_access",
            directory_access_mode="request_external",
        )

    async with session_maker() as db:
        count = await db.scalar(
            select(func.count(UserMemory.id)).where(
                UserMemory.content == "browser approval memory marker"
            )
        )

    await engine.dispose()
    assert gated.requires_confirmation is True
    assert resolved.success is True
    assert resolved.requires_confirmation is False
    assert resolved.call_id == "memory-call-1"
    assert resolved.arguments == arguments
    assert resolved.metadata["approved_execution"] is True
    assert count == 1


@pytest.mark.anyio
async def test_rejected_pending_tool_is_not_executed(monkeypatch) -> None:
    class RecordingExecutor:
        def __init__(self) -> None:
            self.calls: list[ToolCallRequest] = []

        async def execute(self, request: ToolCallRequest):
            self.calls.append(request)
            raise AssertionError("rejected tool must not execute")

    executor = RecordingExecutor()
    monkeypatch.setattr("agent.tool_executor.get_tool_executor", lambda: executor)
    result = await AgentLoop()._execute_approved_pending_tool(
        conversation_id="conversation-1",
        interaction={
            "pending_tool": {
                "tool_name": "remember_user_memory",
                "arguments": {"content": "must not persist"},
                "call_id": "memory-call-rejected",
            }
        },
        response={"choice": "reject_revise", "message": "change the content"},
        workspace_id=None,
        permission_mode="full_access",
        directory_access_mode="request_external",
    )

    assert executor.calls == []
    assert result.success is False
    assert result.result["skipped"] is True
    assert result.result["approval"] == "reject_revise"
    assert result.result["message"] == "change the content"
