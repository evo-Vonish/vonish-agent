"""Resolve the server-owned filesystem root for a conversation workspace.

Workspace ids remain stable logical identifiers for API authorization and UI
state.  A local project may additionally bind that id to an existing directory
on the machine, but the binding is accepted only from persisted server-side
conversation metadata and only when local full-access policy permits it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from core.config import settings


def external_workspace_binding_allowed() -> bool:
    """Return whether this deployment may expose host project directories."""

    return not settings.auth_required or bool(settings.allow_cloud_full_access)


def _candidate_roots() -> list[Path]:
    roots: list[Path] = []
    for candidate in (Path.cwd(), Path(settings.workspace_root), *Path(settings.workspace_root).parents):
        try:
            resolved = candidate.expanduser().resolve()
        except OSError:
            continue
        if resolved not in roots:
            roots.append(resolved)
    return roots


def resolve_local_project_directory(raw_path: str | None) -> Path | None:
    """Resolve an explicit local project directory without creating anything.

    Browser directory pickers often expose only the selected folder name.  For
    local desktop deployments, relative names are therefore searched alongside
    the configured workspace root and its ancestors.  Traversal is rejected and
    a result is returned only for an existing directory.
    """

    raw = str(raw_path or "").strip().strip('"')
    if not raw or not external_workspace_binding_allowed():
        return None

    requested = Path(raw).expanduser()
    if not requested.is_absolute() and ".." in requested.parts:
        return None

    candidates = [requested] if requested.is_absolute() else [root / requested for root in _candidate_roots()]
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if resolved.is_dir():
            return resolved
    return None


def resolve_conversation_workspace_path(conversation: Any) -> Path | None:
    """Return the effective tool root for a persisted conversation.

    An explicit project directory takes precedence over the managed workspace.
    Persisted paths outside ``WORKSPACE_ROOT`` are honored only under the same
    local full-access policy used for explicit project bindings.
    """

    metadata = dict(getattr(conversation, "metadata_", None) or {})
    project_directory = resolve_local_project_directory(metadata.get("directory_path"))
    if project_directory is not None:
        return project_directory

    raw_workspace = str(getattr(conversation, "workspace_path", None) or "").strip()
    if not raw_workspace:
        return None
    try:
        candidate = Path(raw_workspace).expanduser().resolve()
        managed_root = Path(settings.workspace_root).expanduser().resolve()
    except OSError:
        return None
    if not candidate.is_dir():
        return None
    try:
        candidate.relative_to(managed_root)
        return candidate
    except ValueError:
        return candidate if external_workspace_binding_allowed() else None
