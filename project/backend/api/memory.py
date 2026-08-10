"""Memory Management API routes.

Provides:
- GET /api/memory/user - Get user memories
- POST /api/memory/user - Add memory
- DELETE /api/memory/user/{memory_id} - Delete memory

Backed by the ``user_memories`` table, scoped per-user via ``user_uuid(user)``
(the same identity fold conversations use). The previous in-process dict was
per-worker + lost on restart + not durable — unusable for a multi-worker cloud
deploy; this reads/writes the DB so memory is durable and correctly tenant-scoped.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.auth import User, get_current_user
from core.authz import user_uuid
from core.logging import get_logger
from db.models import UserMemory
from db.session import get_db

logger = get_logger(__name__)

router = APIRouter(prefix="/api")


# ---------------------------------------------------------------------------
# Request/Response Models
# ---------------------------------------------------------------------------


class AddMemoryRequest(BaseModel):
    """Request to add a user memory."""

    content: str = Field(..., description="Memory content", min_length=1)
    memory_type: str = Field(
        default="fact",
        description="Memory type: preference, fact, profile, task",
    )
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    source: str = Field(default="user_defined")
    metadata: dict[str, Any] = Field(default_factory=dict)


class MemoryItemResponse(BaseModel):
    """Single memory item response."""

    id: str
    user_id: str
    memory_type: str
    content: str
    confidence: float
    is_active: bool
    source: str
    created_at: str


class MemoryListResponse(BaseModel):
    """List of memories response."""

    memories: list[MemoryItemResponse]
    total: int


class UpdateMemoryRequest(BaseModel):
    content: str | None = Field(default=None, min_length=1)
    memory_type: str | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    is_active: bool | None = None
    metadata: dict[str, Any] | None = None


def _to_response(row: UserMemory) -> MemoryItemResponse:
    return MemoryItemResponse(
        id=str(row.id),
        user_id=str(row.user_id),
        memory_type=row.memory_type,
        content=row.content,
        confidence=row.confidence,
        is_active=row.is_active,
        source=row.source or "user_defined",
        created_at=row.created_at.isoformat() if row.created_at else "",
    )


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.get("/memory/user", response_model=MemoryListResponse)
async def get_user_memories(
    memory_type: str | None = None,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Get this user's long-term memories (active only), newest first."""
    uid = user_uuid(user)
    stmt = (
        select(UserMemory)
        .where(UserMemory.user_id == uid, UserMemory.is_active.is_(True))
        .order_by(UserMemory.created_at.desc())
    )
    if memory_type:
        stmt = stmt.where(UserMemory.memory_type == memory_type)
    rows = (await db.execute(stmt)).scalars().all()
    items = [_to_response(r) for r in rows]
    return MemoryListResponse(memories=items, total=len(items))


@router.post("/memory/user", response_model=MemoryItemResponse)
async def add_user_memory(
    request: AddMemoryRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Add a piece of this user's long-term memory."""
    uid = user_uuid(user)
    row = UserMemory(
        user_id=uid,
        memory_type=request.memory_type,
        content=request.content,
        confidence=request.confidence,
        is_active=True,
        source=request.source,
        metadata_=request.metadata,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    logger.info("Added memory for user %s: %s...", uid, request.content[:50])
    return _to_response(row)


@router.delete("/memory/user/{memory_id}")
async def delete_user_memory(
    memory_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Delete one of THIS user's memories (ownership-scoped so a user can never
    delete another tenant's memory even with a guessed id)."""
    uid = user_uuid(user)
    try:
        mem_uuid = UUID(memory_id)
    except ValueError:
        raise HTTPException(status_code=404, detail=f"Memory not found: {memory_id}")
    result = await db.execute(
        delete(UserMemory).where(
            UserMemory.id == mem_uuid, UserMemory.user_id == uid
        )
    )
    await db.commit()
    if not result.rowcount:
        raise HTTPException(status_code=404, detail=f"Memory not found: {memory_id}")
    logger.info("Deleted memory %s for user %s", memory_id, uid)
    return {"status": "deleted", "memory_id": memory_id}


@router.patch("/memory/user/{memory_id}", response_model=MemoryItemResponse)
async def update_user_memory(
    memory_id: str,
    request: UpdateMemoryRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Revise one owned canonical long-term memory record."""

    try:
        mem_uuid = UUID(memory_id)
    except ValueError:
        raise HTTPException(status_code=404, detail=f"Memory not found: {memory_id}")
    row = (
        await db.execute(
            select(UserMemory).where(
                UserMemory.id == mem_uuid,
                UserMemory.user_id == user_uuid(user),
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Memory not found: {memory_id}")
    if request.content is not None:
        row.content = request.content
    if request.memory_type is not None:
        row.memory_type = request.memory_type
    if request.confidence is not None:
        row.confidence = request.confidence
    if request.is_active is not None:
        row.is_active = request.is_active
    if request.metadata is not None:
        row.metadata_ = request.metadata
    await db.commit()
    await db.refresh(row)
    return _to_response(row)
