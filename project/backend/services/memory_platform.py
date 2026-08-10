"""Governed VonishAgent facade over the TencentDB Agent Memory platform."""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import UUID

from sqlalchemy import func, select

from core.config import settings
from db.models import MemoryDeletionLedger, MemoryProjectionJob
from db.session import get_session_maker
from services.tencentdb_memory import (
    KNOWLEDGE_MANAGEMENT_OPERATIONS,
    MEMORY_OPERATIONS,
    SKILL_OPERATIONS,
    TencentMemoryError,
    get_tencentdb_knowledge_client,
    get_tencentdb_memory_client,
)


class MemoryPlatformDisabled(RuntimeError):
    pass


_provisioned_users: set[str] = set()
_provision_locks: dict[str, asyncio.Lock] = {}


def _require_enabled() -> None:
    if settings.tencentdb_memory_mode == "disabled":
        raise MemoryPlatformDisabled("TencentDB Agent Memory is disabled")


def _require_control_key() -> None:
    if not settings.tencentdb_memory_control_user_key:
        raise MemoryPlatformDisabled(
            "TencentDB Metadata/ACL requires TENCENTDB_MEMORY_CONTROL_USER_KEY"
        )


def _identity_payload(user_id: UUID | str) -> dict[str, str]:
    return {
        "team_id": settings.tencentdb_memory_team_id,
        "agent_id": settings.tencentdb_memory_agent_id,
        "user_id": str(user_id),
    }


async def _ensure_metadata_user(user_id: UUID | str) -> None:
    """Optionally mirror one Vonish identity into upstream Metadata.

    This is explicitly opt-in because it also enrolls the user as a member of
    the configured shared team. The system-admin user key stays server-side.
    """

    if not settings.tencentdb_memory_auto_provision_users:
        return
    _require_control_key()
    uid = str(user_id)
    if uid in _provisioned_users:
        return
    lock = _provision_locks.setdefault(uid, asyncio.Lock())
    async with lock:
        if uid in _provisioned_users:
            return
        client = get_tencentdb_memory_client()
        try:
            await client.metadata_operation("user.get", {"user_id": uid})
        except TencentMemoryError as exc:
            if exc.code != 404:
                raise
            try:
                await client.metadata_operation(
                    "user.create",
                    {"user_id": uid, "username": f"vonish-{uid[:12]}"},
                )
            except TencentMemoryError as create_exc:
                if create_exc.code != 409:
                    raise
        try:
            await client.metadata_operation(
                "team_member.get",
                {"team_id": settings.tencentdb_memory_team_id, "user_id": uid},
            )
        except TencentMemoryError as exc:
            if exc.code != 404:
                raise
            try:
                await client.metadata_operation(
                    "team_member.add",
                    {
                        "team_id": settings.tencentdb_memory_team_id,
                        "user_id": uid,
                        "role": "member",
                        "status": "active",
                    },
                )
            except TencentMemoryError as add_exc:
                if add_exc.code != 409:
                    raise
        _provisioned_users.add(uid)


async def platform_status() -> dict[str, Any]:
    """Return configuration, component health and durable queue state."""

    configured = settings.tencentdb_memory_mode != "disabled"
    status: dict[str, Any] = {
        "configured": configured,
        "mode": settings.tencentdb_memory_mode,
        "capture_enabled": settings.tencentdb_memory_capture_enabled,
        "skill_enabled": settings.tencentdb_memory_skill_enabled,
        "knowledge_enabled": settings.tencentdb_memory_knowledge_enabled,
        "control_identity_configured": bool(settings.tencentdb_memory_control_user_key),
        "auto_provision_users": settings.tencentdb_memory_auto_provision_users,
        "outbox_enabled": settings.tencentdb_memory_outbox_enabled,
        "upstream_version": "v2.0.0",
        "canonical_store": "vonishagent-sql",
        "delivery_semantics": "at-least-once",
        "purge_semantics": "partial-upstream-limit",
    }
    session_maker = get_session_maker()
    async with session_maker() as db:
        rows = (
            await db.execute(
                select(MemoryProjectionJob.status, func.count(MemoryProjectionJob.id))
                .group_by(MemoryProjectionJob.status)
            )
        ).all()
        deletion_rows = (
            await db.execute(
                select(MemoryDeletionLedger.status, func.count(MemoryDeletionLedger.id))
                .group_by(MemoryDeletionLedger.status)
            )
        ).all()
    status["projection_jobs"] = dict(rows)
    status["deletion_ledger"] = dict(deletion_rows)

    if not configured:
        status["memory_core"] = {"status": "disabled"}
        status["knowledge"] = {"status": "disabled"}
        return status

    async def component_health(name: str, call) -> tuple[str, dict[str, Any]]:
        try:
            return name, {"status": "healthy", "detail": await call()}
        except Exception as exc:
            detail: dict[str, Any] = {
                "status": "unavailable",
                "error_type": type(exc).__name__,
            }
            if isinstance(exc, TencentMemoryError):
                detail["code"] = exc.code
                detail["request_id"] = exc.request_id
            return name, detail

    calls = [
        component_health("memory_core", get_tencentdb_memory_client().health),
    ]
    if settings.tencentdb_memory_knowledge_enabled:
        calls.append(
            component_health("knowledge", get_tencentdb_knowledge_client().health)
        )
    for name, result in await asyncio.gather(*calls):
        status[name] = result
    status.setdefault("knowledge", {"status": "disabled"})
    return status


async def user_memory_operation(
    *, user_id: UUID | str, operation: str, payload: dict[str, Any]
) -> dict[str, Any]:
    _require_enabled()
    if operation not in MEMORY_OPERATIONS:
        raise ValueError(f"Unsupported memory operation: {operation}")
    body = dict(payload)
    task_id = str(body.pop("task_id", "") or "") or None
    return await get_tencentdb_memory_client().memory_operation(
        operation, user_id=str(user_id), payload=body, task_id=task_id
    )


async def user_skill_operation(
    *, user_id: UUID | str, operation: str, payload: dict[str, Any]
) -> dict[str, Any]:
    _require_enabled()
    if not settings.tencentdb_memory_skill_enabled:
        raise MemoryPlatformDisabled("TencentDB Agent Memory Skill is disabled")
    if operation not in SKILL_OPERATIONS:
        raise ValueError(f"Unsupported skill operation: {operation}")
    await _ensure_metadata_user(user_id)
    body = dict(payload)
    task_id = str(body.pop("task_id", "") or "") or None
    return await get_tencentdb_memory_client().skill_operation(
        operation, user_id=str(user_id), payload=body, task_id=task_id
    )


async def list_accessible_assets(
    *,
    user_id: UUID | str,
    asset_type: str | None = None,
    action: str = "read",
    visibility: str | list[str] | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    _require_enabled()
    _require_control_key()
    await _ensure_metadata_user(user_id)
    payload: dict[str, Any] = {
        **_identity_payload(user_id),
        "action": action,
        "limit": max(1, min(limit, 200)),
        "offset": max(0, offset),
    }
    if asset_type:
        payload["asset_type"] = asset_type
    if visibility:
        payload["visibility"] = visibility
    return await get_tencentdb_memory_client().metadata_operation(
        "asset.list_accessible", payload
    )


async def get_agent_loadout(
    *, user_id: UUID | str, limit: int = 100, offset: int = 0
) -> dict[str, Any]:
    _require_enabled()
    # list-with-detail normally derives caller visibility from x-tdai-user-key.
    # VonishAgent intentionally does not store upstream plaintext user keys, so
    # fetch the fixed bindings and intersect them with the explicit
    # user_id-aware accessible-asset endpoints. This fails closed.
    raw_loadout, *accessible_results = await asyncio.gather(
        get_tencentdb_memory_client().metadata_operation(
            "loadout.list_detail",
            {
                "agent_id": settings.tencentdb_memory_agent_id,
                "apply_visibility_filter": False,
                "touch_usage": False,
                "limit": max(1, min(limit, 200)),
                "offset": max(0, offset),
            },
        ),
        *(
            list_accessible_assets(
                user_id=user_id,
                asset_type=asset_type,
                action="read",
                limit=200,
            )
            for asset_type in ("skill", "llm_wiki", "code_graph", "chat_memory")
        ),
    )
    accessible_ids = {
        str(item.get("asset_id"))
        for result in accessible_results
        for item in _asset_items(result)
        if item.get("asset_id")
    }
    items = [
        item
        for item in _asset_items(raw_loadout)
        if str(item.get("asset_id") or "") in accessible_ids
    ]
    return {**raw_loadout, "items": items, "total": len(items)}


def _asset_items(result: dict[str, Any]) -> list[dict[str, Any]]:
    raw = result.get("items") or []
    return [item for item in raw if isinstance(item, dict)]


async def _assert_knowledge_access(
    *, user_id: UUID | str, knowledge_id: str, action: str
) -> None:
    results = await asyncio.gather(
        list_accessible_assets(
            user_id=user_id, asset_type="llm_wiki", action=action
        ),
        list_accessible_assets(
            user_id=user_id, asset_type="code_graph", action=action
        ),
    )
    accessible = {
        str(item.get("asset_id"))
        for result in results
        for item in _asset_items(result)
        if item.get("asset_id")
    }
    if knowledge_id not in accessible:
        raise PermissionError(
            f"Knowledge asset is not accessible for action={action}: {knowledge_id}"
        )


async def knowledge_tools_list(
    *, user_id: UUID | str, knowledge_id: str
) -> dict[str, Any]:
    _require_enabled()
    if not settings.tencentdb_memory_knowledge_enabled:
        raise MemoryPlatformDisabled("TencentDB Agent Memory Knowledge is disabled")
    await _assert_knowledge_access(
        user_id=user_id, knowledge_id=knowledge_id, action="read"
    )
    return await get_tencentdb_knowledge_client().tools_list(knowledge_id)


async def knowledge_tool_call(
    *,
    user_id: UUID | str,
    knowledge_id: str,
    tool_name: str,
    params: dict[str, Any],
) -> dict[str, Any]:
    _require_enabled()
    if not settings.tencentdb_memory_knowledge_enabled:
        raise MemoryPlatformDisabled("TencentDB Agent Memory Knowledge is disabled")
    await _assert_knowledge_access(
        user_id=user_id, knowledge_id=knowledge_id, action="read"
    )
    return await get_tencentdb_knowledge_client().tools_call(
        knowledge_id, tool_name, params
    )


async def knowledge_management_operation(
    *, user_id: UUID | str, operation: str, payload: dict[str, Any]
) -> dict[str, Any]:
    """Govern Wiki/CodeGraph lifecycle using upstream ACL before mutations."""

    _require_enabled()
    if not settings.tencentdb_memory_knowledge_enabled:
        raise MemoryPlatformDisabled("TencentDB Agent Memory Knowledge is disabled")
    if operation not in KNOWLEDGE_MANAGEMENT_OPERATIONS:
        raise ValueError(f"Unsupported knowledge operation: {operation}")
    await _ensure_metadata_user(user_id)
    body = dict(payload)
    for field in ("team_id", "agent_id", "user_id", "task_id"):
        body.pop(field, None)
    body = {**_identity_payload(user_id), **body}

    kind = "wiki" if operation.startswith("wiki.") else "code_graph"
    id_field = "wiki_id" if kind == "wiki" else "code_graph_id"
    knowledge_id = str(body.get(id_field) or "")
    collection_operations = {
        "wiki.create", "wiki.list", "code_graph.create", "code_graph.list"
    }
    read_operations = {
        "wiki.get", "wiki.raw.list", "wiki.raw.read", "wiki.page.list",
        "wiki.page.read", "wiki.graph", "wiki.search", "code_graph.get",
    }
    if operation not in collection_operations:
        if not knowledge_id:
            raise ValueError(f"{operation} requires {id_field}")
        required_action = "read" if operation in read_operations else "write"
        if operation in {"wiki.delete", "code_graph.delete"}:
            required_action = "delete"
        await _assert_knowledge_access(
            user_id=user_id, knowledge_id=knowledge_id, action=required_action
        )
    return await get_tencentdb_knowledge_client().management_operation(
        operation, body
    )
