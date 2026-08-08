"""Regression tests for P0 confirmation / path containment gates."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from agent.tool_executor import ToolCallRequest, ToolExecutor, _path_within
from agent.tool_registry import register_default_tools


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
    assert isinstance(result.result, dict)
    assert result.result.get("interaction_required") is True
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
