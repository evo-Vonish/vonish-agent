"""Authenticated facade for TencentDB Agent Memory's complete v3 features."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.auth import User, get_current_user
from core.authz import user_uuid
from db.models import MemoryDeletionLedger, MemoryProjectionJob
from db.session import get_db
from services.memory_platform import (
    MemoryPlatformDisabled,
    get_agent_loadout,
    knowledge_management_operation,
    knowledge_tool_call,
    knowledge_tools_list,
    list_accessible_assets,
    platform_status,
    user_memory_operation,
    user_skill_operation,
)
from services.tencentdb_memory import TencentMemoryError


router = APIRouter(prefix="/api/memory/provider", tags=["memory-platform"])


class OperationRequest(BaseModel):
    payload: dict[str, Any] = Field(default_factory=dict)


class KnowledgeToolsRequest(BaseModel):
    knowledge_id: str = Field(min_length=1, max_length=255)


class KnowledgeCallRequest(KnowledgeToolsRequest):
    tool_name: str = Field(min_length=1, max_length=100)
    params: dict[str, Any] = Field(default_factory=dict)


def _raise_platform_error(exc: Exception) -> None:
    if isinstance(exc, MemoryPlatformDisabled):
        raise HTTPException(status_code=503, detail=str(exc))
    if isinstance(exc, PermissionError):
        raise HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, ValueError):
        raise HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, TencentMemoryError):
        raise HTTPException(
            status_code=502,
            detail={
                "message": str(exc),
                "provider_code": exc.code,
                "request_id": exc.request_id,
            },
        )
    raise exc


@router.get("/status")
async def get_platform_status(user: User = Depends(get_current_user)):
    del user
    try:
        return await platform_status()
    except Exception as exc:  # normalized provider boundary
        _raise_platform_error(exc)


@router.post("/memory/{operation}")
async def call_memory_operation(
    operation: str,
    request: OperationRequest,
    user: User = Depends(get_current_user),
):
    try:
        data = await user_memory_operation(
            user_id=user_uuid(user), operation=operation, payload=request.payload
        )
        return {"data": data}
    except Exception as exc:
        _raise_platform_error(exc)


@router.post("/skills/{operation}")
async def call_skill_operation(
    operation: str,
    request: OperationRequest,
    user: User = Depends(get_current_user),
):
    try:
        data = await user_skill_operation(
            user_id=user_uuid(user), operation=operation, payload=request.payload
        )
        return {"data": data}
    except Exception as exc:
        _raise_platform_error(exc)


@router.get("/assets")
async def get_accessible_assets(
    asset_type: str | None = None,
    action: str = Query(default="read", pattern="^(read|write|delete|assign|share|use)$"),
    visibility: str | None = None,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
):
    try:
        data = await list_accessible_assets(
            user_id=user_uuid(user),
            asset_type=asset_type,
            action=action,
            visibility=visibility,
            limit=limit,
            offset=offset,
        )
        return {"data": data}
    except Exception as exc:
        _raise_platform_error(exc)


@router.get("/loadout")
async def get_loadout(
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
):
    try:
        return {
            "data": await get_agent_loadout(
                user_id=user_uuid(user), limit=limit, offset=offset
            )
        }
    except Exception as exc:
        _raise_platform_error(exc)


@router.post("/knowledge/tools")
async def list_knowledge_tools(
    request: KnowledgeToolsRequest,
    user: User = Depends(get_current_user),
):
    try:
        return {
            "data": await knowledge_tools_list(
                user_id=user_uuid(user), knowledge_id=request.knowledge_id
            )
        }
    except Exception as exc:
        _raise_platform_error(exc)


@router.post("/knowledge/call")
async def call_knowledge_tool(
    request: KnowledgeCallRequest,
    user: User = Depends(get_current_user),
):
    try:
        return {
            "data": await knowledge_tool_call(
                user_id=user_uuid(user),
                knowledge_id=request.knowledge_id,
                tool_name=request.tool_name,
                params=request.params,
            )
        }
    except Exception as exc:
        _raise_platform_error(exc)


@router.post("/knowledge/manage/{operation}")
async def manage_knowledge(
    operation: str,
    request: OperationRequest,
    user: User = Depends(get_current_user),
):
    try:
        return {
            "data": await knowledge_management_operation(
                user_id=user_uuid(user), operation=operation, payload=request.payload
            )
        }
    except Exception as exc:
        _raise_platform_error(exc)


@router.get("/projection-jobs")
async def list_projection_jobs(
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    rows = (
        await db.execute(
            select(MemoryProjectionJob)
            .where(MemoryProjectionJob.user_id == user_uuid(user))
            .order_by(MemoryProjectionJob.created_at.desc())
            .limit(limit)
        )
    ).scalars().all()
    return {
        "items": [
            {
                "id": str(row.id),
                "conversation_id": str(row.conversation_id or ""),
                "operation": row.operation,
                "status": row.status,
                "attempts": row.attempts,
                "max_attempts": row.max_attempts,
                "last_error": row.last_error,
                "created_at": row.created_at.isoformat() if row.created_at else "",
                "completed_at": row.completed_at.isoformat() if row.completed_at else None,
            }
            for row in rows
        ]
    }

@router.get("/deletions")
async def list_deletion_ledger(
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    rows = (
        await db.execute(
            select(MemoryDeletionLedger)
            .where(MemoryDeletionLedger.user_id == user_uuid(user))
            .order_by(MemoryDeletionLedger.created_at.desc())
            .limit(limit)
        )
    ).scalars().all()
    return {
        "items": [
            {
                "id": str(row.id),
                "target_kind": row.target_kind,
                "target_id": row.target_id,
                "status": row.status,
                "details": row.details,
                "created_at": row.created_at.isoformat() if row.created_at else "",
                "updated_at": row.updated_at.isoformat() if row.updated_at else "",
            }
            for row in rows
        ]
    }
