from types import SimpleNamespace

import pytest

from agent.tool_executor import ToolCallRequest, ToolExecutor
from core.config import settings
from services.workspace_binding import (
    resolve_conversation_workspace_path,
    resolve_local_project_directory,
)


def test_relative_project_name_resolves_from_workspace_ancestors(tmp_path, monkeypatch):
    repo = tmp_path / "Projects" / "VonishAgent"
    workspace_root = repo / "project" / "workspaces"
    workspace_root.mkdir(parents=True)
    monkeypatch.setattr(settings, "workspace_root", str(workspace_root))
    monkeypatch.setattr(settings, "auth_required", False)

    assert resolve_local_project_directory("VonishAgent") == repo.resolve()


def test_external_project_binding_is_disabled_by_cloud_policy(tmp_path, monkeypatch):
    project = tmp_path / "private-project"
    project.mkdir()
    monkeypatch.setattr(settings, "auth_required", True)
    monkeypatch.setattr(settings, "allow_cloud_full_access", False)

    assert resolve_local_project_directory(str(project)) is None


def test_conversation_directory_metadata_precedes_managed_workspace(tmp_path, monkeypatch):
    managed = tmp_path / "managed"
    external = tmp_path / "external"
    managed.mkdir()
    external.mkdir()
    monkeypatch.setattr(settings, "workspace_root", str(managed))
    monkeypatch.setattr(settings, "auth_required", False)
    conversation = SimpleNamespace(
        workspace_path=str(managed),
        metadata_={"directory_path": str(external)},
    )

    assert resolve_conversation_workspace_path(conversation) == external.resolve()


@pytest.mark.anyio
async def test_file_read_uses_server_resolved_workspace_path(tmp_path):
    (tmp_path / "bound.txt").write_text("workspace-bound", encoding="utf-8")

    result = await ToolExecutor().execute(
        ToolCallRequest(
            tool_name="file_read",
            arguments={"path": "bound.txt"},
            conversation_id="conversation-id",
            workspace_id="logical-project-id",
            workspace_path=str(tmp_path),
        )
    )

    assert result.success is True
    assert "workspace-bound" in str(result.result)
