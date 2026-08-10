"""Conversation CRUD API routes — backed by SQLite via SQLAlchemy ORM."""

from __future__ import annotations

import asyncio
import html
import re
import shutil
import uuid as uuid_lib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import Text, cast, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from core.auth import User, get_current_user
from core.authz import get_owned_conversation, user_uuid
from core.config import DEFAULT_HELPER_MODEL_ID, canonical_model_id
from core.logging import get_logger
from db.models import Conversation, Message
from db.session import get_db

logger = get_logger(__name__)

router = APIRouter(prefix="/api")

# Fixed mock user UUID (matches mock User.id = "mock-user-001")
_MOCK_USER_UUID = uuid_lib.UUID("00000000-0000-0000-0000-000000000001")


def _user_uuid(user: User) -> UUID:
    """Convert authenticated user id to a UUID for DB queries."""
    return user_uuid(user)


# ---------------------------------------------------------------------------
# Request/Response Models
# ---------------------------------------------------------------------------


class CreateConversationRequest(BaseModel):
    title: str = Field(default="新对话")
    model: str = Field(default="deepseek-v4-pro")
    context_profile: str = Field(default="balanced")
    mode: str = Field(default="chat", description="UI surface: chat | build | design")
    metadata: dict[str, Any] = Field(default_factory=dict)


class UpdateConversationModeRequest(BaseModel):
    mode: str = Field(..., description="Move the conversation to this mode: chat | build | design")


class RenameConversationRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)


class BulkConversationRequest(BaseModel):
    ids: list[str] = Field(default_factory=list)


class ConversationResponse(BaseModel):
    id: str
    title: str
    model: str
    context_profile: str
    mode: str = "chat"
    created_at: str
    updated_at: str
    message_count: int = 0
    metadata: dict[str, Any] = Field(default_factory=dict)


class ConversationListResponse(BaseModel):
    conversations: list[ConversationResponse]
    total: int


class SummarizeTitleRequest(BaseModel):
    model: str = Field(default="deepseek-v4-pro")


class SummarizeTitleResponse(BaseModel):
    title: str


class RenameProjectRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)


class CreateProjectRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    directory_path: str | None = Field(default=None)
    model: str = Field(default="deepseek-v4-pro")
    first_conversation_title: str = Field(default="新对话")
    mode: str = Field(default="build", description="UI surface for the first project conversation")


class DeleteAllConversationsRequest(BaseModel):
    confirmation: str = Field(default="")


class ProjectResponse(BaseModel):
    id: str
    name: str
    conversation_count: int
    updated_at: str = ""
    workspace_id: str | None = None
    workspace_path: str | None = None
    directory_path: str | None = None
    first_conversation: ConversationResponse | None = None


class SearchMatch(BaseModel):
    message_id: str
    role: str
    snippet: str
    highlight_ranges: list[list[int]] = Field(default_factory=list)


class ConversationSearchResult(BaseModel):
    conversation_id: str
    title: str
    mode: str = "chat"
    updated_at: str
    message_count: int = 0
    matches: list[SearchMatch]


class ConversationSearchResponse(BaseModel):
    results: list[ConversationSearchResult]
    total: int


# Chat SURFACE modes. Legacy persisted rows may still hold 'work'/'code'; they
# are NOT migrated in the DB, only normalized to 'build' at this API boundary.
_VALID_MODES = {"chat", "build", "design"}
_LEGACY_MODE_MAP = {"work": "build", "code": "build"}
# DB-stored strings that surface under a normalized mode. Because legacy rows are
# left in place, filtering by 'build' must also match persisted 'work'/'code'.
_MODE_DB_ALIASES: dict[str, tuple[str, ...]] = {"build": ("build", "work", "code")}


def _normalize_mode(value: Any) -> str:
    """Coerce any incoming/stored mode to a known surface.

    Legacy 'work'/'code' fold into 'build'; any other unknown token also maps to
    'build' so no conversation is ever dropped. A genuinely empty/None value
    defaults to 'chat'. This is read-time only — DB rows are never rewritten.
    """
    v = str(value or "chat").strip().lower()
    if v in _VALID_MODES:
        return v
    return _LEGACY_MODE_MAP.get(v, "build")


def _mode_db_values(normalized_mode: str) -> tuple[str, ...]:
    """DB `mode` strings a normalized surface should match when filtering.

    Legacy 'work'/'code' rows are not migrated, so a 'build' filter must also
    match them; other surfaces match their own value only.
    """
    return _MODE_DB_ALIASES.get(normalized_mode, (normalized_mode,))


def _conv_to_response(conv: Conversation, msg_count: int = 0) -> ConversationResponse:
    return ConversationResponse(
        id=str(conv.id),
        title=conv.title,
        model=canonical_model_id(conv.model),
        context_profile=conv.context_profile,
        mode=_normalize_mode(getattr(conv, "mode", None)),
        created_at=conv.created_at.isoformat() if conv.created_at else "",
        updated_at=conv.updated_at.isoformat() if conv.updated_at else "",
        message_count=msg_count,
        metadata=conv.metadata_ or {},
    )


async def _delete_conversation_workspace(conversation_id: str) -> None:
    import asyncio
    import shutil
    from pathlib import Path
    from core.config import settings

    # Drop loaded-mode state (in-memory caches + sidecar) so it never outlives
    # the conversation; failures degrade to a warning inside clear_modes.
    try:
        from agent.mode_registry import clear_modes

        clear_modes(conversation_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"Loaded-mode cleanup failed for {conversation_id}: {exc}")

    ws_path = Path(settings.workspace_root) / conversation_id
    if ws_path.exists():
        await asyncio.to_thread(shutil.rmtree, ws_path, ignore_errors=True)
        logger.info(f"Cleaned workspace: {ws_path}")


async def _enqueue_external_purges(
    db: AsyncSession,
    *,
    user_id: UUID,
    conversation_ids: list[UUID],
    reason: str,
) -> int:
    """Persist external purge requests before canonical rows disappear."""

    if not conversation_ids:
        return 0
    from services.memory_projection import enqueue_conversation_purge

    enqueued = 0
    for conversation_id in conversation_ids:
        job = await enqueue_conversation_purge(
            db,
            user_id=user_id,
            conversation_id=conversation_id,
            reason=reason,
        )
        enqueued += int(job is not None)
    return enqueued


def _project_id(conv: Conversation) -> str:
    return str((conv.metadata_ or {}).get("project_id") or "")


def _project_name(conv: Conversation) -> str:
    meta = conv.metadata_ or {}
    return str(meta.get("project_name") or meta.get("project_id") or "")


def _project_workspace_id(conv: Conversation) -> str:
    meta = conv.metadata_ or {}
    return str(meta.get("workspace_id") or meta.get("project_id") or "")


def _project_directory_path(conv: Conversation) -> str:
    meta = conv.metadata_ or {}
    return str(meta.get("directory_path") or "")


async def _backup_sqlite_database(reason: str) -> str | None:
    """Create a best-effort SQLite backup before destructive bulk deletes."""
    from core.config import settings

    url = settings.sync_database_url
    if not url.startswith("sqlite:///"):
        return None
    db_path = Path(url[len("sqlite:///"):])
    if not db_path.exists() or db_path.name == ":memory:":
        return None

    backup_dir = db_path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup_path = backup_dir / f"{db_path.stem}.{reason}.{stamp}{db_path.suffix}"

    def _backup() -> None:
        import sqlite3

        with sqlite3.connect(str(db_path)) as source, sqlite3.connect(str(backup_path)) as target:
            source.backup(target)

    await asyncio.to_thread(_backup)
    logger.info("Created SQLite backup before destructive delete: %s", backup_path)
    return str(backup_path)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.post("/conversations", response_model=ConversationResponse)
async def create_conversation(
    request: CreateConversationRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    meta = dict(request.metadata or {})
    workspace_id = str(meta.get("workspace_id") or meta.get("project_id") or "")
    workspace_path = f"/workspaces/{user.id}/{uuid_lib.uuid4()}"
    if workspace_id:
        from core.authz import enforce_owner_scope, require_workspace_access
        from services.git_service import workspace_root
        from services.workspace_binding import resolve_conversation_workspace_path

        # Client-supplied workspace ids are attach-only: the caller must already
        # own that workspace. Prevents planting another tenant's UUID into
        # metadata to pass user_can_access_workspace.
        if enforce_owner_scope():
            await require_workspace_access(db, user, workspace_id)

        # ensure_workspace() only ran 2 git subprocess probes and discarded the result
        # (it never created the dir or init'd git) — slow on Windows on the new-chat hot path.
        # A cheap mkdir guarantees the workspace dir exists without spawning git.
        root = workspace_root(workspace_id)
        root.mkdir(parents=True, exist_ok=True)
        workspace_path = str(root)

        # Reuse the project's persisted host-directory binding.  The client
        # sends only the logical workspace id; the filesystem path is resolved
        # exclusively from an already-owned server-side conversation.
        owned = (
            await db.execute(select(Conversation).where(Conversation.user_id == _user_uuid(user)))
        ).scalars().all()
        representative = next(
            (
                conversation
                for conversation in owned
                if _project_workspace_id(conversation) == workspace_id
                or _project_id(conversation) == workspace_id
            ),
            None,
        )
        if representative is not None:
            representative_meta = dict(representative.metadata_ or {})
            for key in ("project_id", "project_name", "workspace_id", "directory_path"):
                if representative_meta.get(key) and not meta.get(key):
                    meta[key] = representative_meta[key]
            bound_root = resolve_conversation_workspace_path(representative)
            if bound_root is not None:
                workspace_path = str(bound_root)
        meta["workspace_id"] = workspace_id
    conv = Conversation(
        user_id=_user_uuid(user),
        title=request.title,
        model=canonical_model_id(request.model),
        context_profile=request.context_profile,
        mode=_normalize_mode(request.mode),
        workspace_path=workspace_path,
        metadata_=meta,
    )
    db.add(conv)
    await db.commit()
    await db.refresh(conv)
    logger.info(f"Created conversation: {conv.id}")
    return _conv_to_response(conv, 0)


@router.get("/conversations", response_model=ConversationListResponse)
async def list_conversations(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    mode: str | None = Query(default=None, description="Filter by UI surface: chat | build | design"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    uid = _user_uuid(user)
    mode_filter = _normalize_mode(mode) if mode else None
    # Count total
    count_q = select(func.count(Conversation.id)).where(Conversation.user_id == uid)
    if mode_filter:
        count_q = count_q.where(Conversation.mode.in_(_mode_db_values(mode_filter)))
    total = (await db.execute(count_q)).scalar() or 0

    # Fetch page with message count
    q = (
        select(Conversation)
        .where(Conversation.user_id == uid)
        .order_by(Conversation.updated_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    if mode_filter:
        q = q.where(Conversation.mode.in_(_mode_db_values(mode_filter)))
    rows = (await db.execute(q)).scalars().all()

    # Get message counts in one query
    msg_counts: dict[UUID, int] = {}
    if rows:
        from sqlalchemy import case
        counts_q = (
            select(Message.conversation_id, func.count(Message.id))
            .where(Message.conversation_id.in_([r.id for r in rows]))
            .group_by(Message.conversation_id)
        )
        for cid, cnt in (await db.execute(counts_q)).all():
            msg_counts[cid] = cnt

    convs = [
        _conv_to_response(c, msg_counts.get(c.id, 0))
        for c in rows
    ]
    return ConversationListResponse(conversations=convs, total=total)


@router.get("/projects", response_model=list[ProjectResponse])
async def list_projects(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    uid = _user_uuid(user)
    rows = (await db.execute(
        select(Conversation).where(Conversation.user_id == uid).order_by(Conversation.updated_at.desc())
    )).scalars().all()
    grouped: dict[str, ProjectResponse] = {}
    for conv in rows:
        pid = _project_id(conv)
        if not pid:
            continue
        item = grouped.get(pid)
        updated = conv.updated_at.isoformat() if conv.updated_at else ""
        if item is None:
            grouped[pid] = ProjectResponse(
                id=pid,
                name=_project_name(conv) or pid,
                conversation_count=1,
                updated_at=updated,
                workspace_id=_project_workspace_id(conv) or pid,
                workspace_path=conv.workspace_path,
                directory_path=_project_directory_path(conv) or None,
            )
        else:
            item.conversation_count += 1
            if updated > item.updated_at:
                item.updated_at = updated
    return sorted(grouped.values(), key=lambda item: item.updated_at, reverse=True)


@router.post("/projects", response_model=ProjectResponse)
async def create_project(
    request: CreateProjectRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    from services.git_service import ensure_workspace, workspace_root
    from services.workspace_binding import resolve_local_project_directory

    name = request.name.strip()
    raw_slug = re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-").lower() or "project"
    project_id = f"project-{raw_slug[:36]}-{uuid_lib.uuid4().hex[:8]}"
    workspace_id = project_id
    managed_workspace = workspace_root(workspace_id)
    await ensure_workspace(workspace_id, init_git=True)
    bound_directory = resolve_local_project_directory(request.directory_path)
    if request.directory_path and bound_directory is None:
        raise HTTPException(
            status_code=400,
            detail="Local project directory must resolve to an existing folder and be allowed by deployment policy",
        )
    workspace = bound_directory or managed_workspace
    normalized_directory = str(bound_directory) if bound_directory is not None else ""
    marker_dir = managed_workspace / ".workspace"
    marker_dir.mkdir(parents=True, exist_ok=True)
    (marker_dir / "project.json").write_text(
        __import__("json").dumps(
            {
                "project_id": project_id,
                "project_name": name,
                "workspace_id": workspace_id,
                "directory_path": normalized_directory,
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    conv = Conversation(
        user_id=_user_uuid(user),
        title=request.first_conversation_title.strip() or "新对话",
        model=canonical_model_id(request.model),
        context_profile="balanced",
        mode=_normalize_mode(request.mode),
        workspace_path=str(workspace),
        metadata_={
            "project_id": project_id,
            "project_name": name,
            "workspace_id": workspace_id,
            "directory_path": normalized_directory,
        },
    )
    db.add(conv)
    await db.commit()
    await db.refresh(conv)
    return ProjectResponse(
        id=project_id,
        name=name,
        conversation_count=1,
        updated_at=conv.updated_at.isoformat() if conv.updated_at else "",
        workspace_id=workspace_id,
        workspace_path=str(workspace),
        directory_path=normalized_directory or None,
        first_conversation=_conv_to_response(conv, 0),
    )


@router.patch("/projects/{project_id}", response_model=ProjectResponse)
async def rename_project(
    project_id: str,
    request: RenameProjectRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    uid = _user_uuid(user)
    rows = (await db.execute(select(Conversation).where(Conversation.user_id == uid))).scalars().all()
    matched = [conv for conv in rows if _project_id(conv) == project_id]
    if not matched:
        raise HTTPException(status_code=404, detail="Project not found")
    now = datetime.now(timezone.utc)
    for conv in matched:
        meta = dict(conv.metadata_ or {})
        meta["project_id"] = project_id
        meta["project_name"] = request.name.strip()
        conv.metadata_ = meta
        conv.updated_at = now
    await db.commit()
    return ProjectResponse(
        id=project_id,
        name=request.name.strip(),
        conversation_count=len(matched),
        updated_at=now.isoformat(),
        workspace_id=_project_workspace_id(matched[0]) or project_id,
        workspace_path=matched[0].workspace_path,
        directory_path=_project_directory_path(matched[0]) or None,
    )


@router.delete("/projects/{project_id}")
async def delete_project(
    project_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    import asyncio
    import shutil
    from core.config import settings

    uid = _user_uuid(user)
    rows = (await db.execute(select(Conversation).where(Conversation.user_id == uid))).scalars().all()
    matched = [conv for conv in rows if _project_id(conv) == project_id]
    workspace_ids = {
        _project_workspace_id(conv) or project_id
        for conv in matched
        if (_project_workspace_id(conv) or project_id)
    }
    purge_count = await _enqueue_external_purges(
        db,
        user_id=uid,
        conversation_ids=[conv.id for conv in matched],
        reason="project deleted",
    )
    for conv in matched:
        await db.delete(conv)
    await db.commit()
    base = Path(settings.workspace_root).resolve()
    for workspace_id in workspace_ids:
        target = (base / workspace_id).resolve()
        if target == base or base not in target.parents:
            continue
        if target.exists():
            await asyncio.to_thread(shutil.rmtree, target, ignore_errors=True)
    return {
        "status": "deleted",
        "project_id": project_id,
        "conversation_count": len(matched),
        "external_purge_enqueued": purge_count,
    }


@router.delete("/conversations-all")
async def delete_all_conversations(
    request: DeleteAllConversationsRequest | None = Body(default=None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    from core.config import settings

    if not request or request.confirmation != "CLEAR_ALL_CONVERSATIONS":
        raise HTTPException(
            status_code=400,
            detail="Refusing to delete all conversations without explicit confirmation.",
        )

    uid = _user_uuid(user)
    rows = (await db.execute(select(Conversation).where(Conversation.user_id == uid))).scalars().all()
    backup_path = await _backup_sqlite_database("before-clear-conversations")
    base = Path(settings.workspace_root).resolve()
    project_workspace_ids = {
        _project_workspace_id(conv)
        for conv in rows
        if _project_workspace_id(conv)
    }
    purge_count = await _enqueue_external_purges(
        db,
        user_id=uid,
        conversation_ids=[conv.id for conv in rows],
        reason="all conversations deleted",
    )
    for conv in rows:
        await db.delete(conv)
        await _delete_conversation_workspace(str(conv.id))
    await db.commit()
    for workspace_id in project_workspace_ids:
        target = (base / workspace_id).resolve()
        if target == base or base not in target.parents:
            continue
        if target.exists():
            await asyncio.to_thread(shutil.rmtree, target, ignore_errors=True)
    return {
        "status": "deleted",
        "conversation_count": len(rows),
        "backup_path": backup_path,
        "external_purge_enqueued": purge_count,
    }


@router.get("/conversations/search", response_model=ConversationSearchResponse)
async def search_conversations_legacy(
    q: str = Query(default="", description="Search query across conversation titles and messages"),
    mode: str | None = Query(default=None, description="Optional mode filter: chat | build | design"),
    glob: bool = Query(default=False, description="Treat * and ? as SQL LIKE wildcards"),
    limit: int = Query(default=80, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return await search_conversations(
        q=q,
        mode=mode,
        glob=glob,
        limit=limit,
        db=db,
        user=user,
    )


@router.get("/conversations/{conversation_id}", response_model=ConversationResponse)
async def get_conversation(
    conversation_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    conv = await get_owned_conversation(db, user, conversation_id)

    cnt_q = select(func.count(Message.id)).where(Message.conversation_id == conv.id)
    msg_count = (await db.execute(cnt_q)).scalar() or 0
    return _conv_to_response(conv, msg_count)


@router.post("/conversations/{conversation_id}/summarize-title", response_model=SummarizeTitleResponse)
async def summarize_title(
    conversation_id: str,
    request: SummarizeTitleRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    from services.llm_summary_service import summarize_conversation_title

    conv_id = UUID(conversation_id)
    conv = await get_owned_conversation(db, user, conversation_id)

    msgs_q = (
        select(Message)
        .where(Message.conversation_id == conv_id)
        .order_by(Message.created_at.asc())
        .limit(4)
    )
    msgs = (await db.execute(msgs_q)).scalars().all()
    msg_data = [
        {"role": m.role, "content": _extract_text(m.content)}
        for m in msgs
    ]

    title = await summarize_conversation_title(
        db=db, user_id=user.id, model=DEFAULT_HELPER_MODEL_ID, messages=msg_data
    )
    conv.title = title
    await db.commit()
    return SummarizeTitleResponse(title=title)


@router.patch("/conversations/{conversation_id}/mode", response_model=ConversationResponse)
async def update_conversation_mode(
    conversation_id: str,
    request: UpdateConversationModeRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Move a conversation to a different UI surface (chat | work | code)."""
    conv = await get_owned_conversation(db, user, conversation_id)
    conv.mode = _normalize_mode(request.mode)
    await db.commit()
    await db.refresh(conv)
    cnt_q = select(func.count(Message.id)).where(Message.conversation_id == conv.id)
    msg_count = (await db.execute(cnt_q)).scalar() or 0
    logger.info(f"Moved conversation {conversation_id} to mode={conv.mode}")
    return _conv_to_response(conv, msg_count)


@router.patch("/conversations/{conversation_id}/title", response_model=ConversationResponse)
async def rename_conversation(
    conversation_id: str,
    request: RenameConversationRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    conv = await get_owned_conversation(db, user, conversation_id)
    conv.title = request.title.strip()
    conv.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(conv)
    cnt_q = select(func.count(Message.id)).where(Message.conversation_id == conv.id)
    msg_count = (await db.execute(cnt_q)).scalar() or 0
    logger.info(f"Renamed conversation {conversation_id}")
    return _conv_to_response(conv, msg_count)


@router.delete("/conversations/bulk")
async def delete_conversations_bulk(
    request: BulkConversationRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    ids: list[UUID] = []
    for raw_id in request.ids:
        try:
            ids.append(UUID(str(raw_id)))
        except ValueError:
            continue
    if not ids:
        return {"status": "deleted", "conversation_count": 0, "ids": []}

    uid = _user_uuid(user)
    rows = (
        await db.execute(
            select(Conversation.id).where(
                Conversation.user_id == uid,
                Conversation.id.in_(ids),
            )
        )
    ).scalars().all()
    if not rows:
        return {"status": "deleted", "conversation_count": 0, "ids": []}

    purge_count = await _enqueue_external_purges(
        db,
        user_id=uid,
        conversation_ids=list(rows),
        reason="bulk conversation deletion",
    )

    await db.execute(
        delete(Conversation).where(
            Conversation.user_id == uid,
            Conversation.id.in_(rows),
        )
    )
    await db.commit()
    for conv_id in rows:
        await _delete_conversation_workspace(str(conv_id))
    logger.info(f"Bulk deleted {len(rows)} conversation(s)")
    return {
        "status": "deleted",
        "conversation_count": len(rows),
        "ids": [str(item) for item in rows],
        "external_purge_enqueued": purge_count,
    }


@router.delete("/conversations/{conversation_id}")
async def delete_conversation(
    conversation_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    conv_id = UUID(conversation_id)
    conv = await get_owned_conversation(db, user, conversation_id)

    purge_count = await _enqueue_external_purges(
        db,
        user_id=_user_uuid(user),
        conversation_ids=[conv_id],
        reason="conversation deleted",
    )

    await db.delete(conv)
    await db.commit()

    # Clean up workspace directory on disk
    await _delete_conversation_workspace(conversation_id)

    logger.info(f"Deleted conversation: {conversation_id}")
    return {
        "status": "deleted",
        "conversation_id": conversation_id,
        "external_purge_enqueued": purge_count,
    }


@router.post("/conversations/{conversation_id}/clear")
async def clear_conversation(
    conversation_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    conv_id = UUID(conversation_id)
    conv = await get_owned_conversation(db, user, conversation_id)

    purge_count = await _enqueue_external_purges(
        db,
        user_id=_user_uuid(user),
        conversation_ids=[conv_id],
        reason="conversation cleared",
    )

    del_q = delete(Message).where(Message.conversation_id == conv_id)
    await db.execute(del_q)
    conv.updated_at = datetime.now(timezone.utc)
    await db.commit()
    logger.info(f"Cleared conversation: {conversation_id}")
    return {
        "status": "cleared",
        "conversation_id": conversation_id,
        "external_purge_enqueued": purge_count,
    }


# ---------------------------------------------------------------------------
# Messages Endpoint
# ---------------------------------------------------------------------------


class MessageItem(BaseModel):
    id: str
    role: str
    content: str
    thinking: str | None = None
    segments: list[dict[str, Any]] | None = None
    tool_calls: list[dict[str, Any]] | None = None
    files: list[dict[str, Any]] | None = None
    references: list[dict[str, Any]] | None = None
    modes: list[str] | None = None
    timestamp: str


class MessagesResponse(BaseModel):
    messages: list[MessageItem]
    conversation_id: str


def _extract_text(content: Any) -> str:
    """Extract plain text from content blocks, segments, or return string directly."""
    try:
        return _extract_text_unsafe(content)
    except Exception:
        logger.exception(f"_extract_text crashed for content type={type(content).__name__}")
        return str(content) if content else ""


def _extract_text_unsafe(content: Any) -> str:
    if not content:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        texts: list[str] = []
        for block in content:
            try:
                if not isinstance(block, dict):
                    continue
                btype = str(block.get("type", ""))
                if btype == "text":
                    texts.append(str(block.get("text", "")))
                elif btype == "files":
                    files = block.get("files")
                    if isinstance(files, list):
                        for file in files:
                            if isinstance(file, dict):
                                name = file.get("originalName") or file.get("title") or file.get("workspacePath") or "file"
                                path = file.get("workspacePath") or file.get("uri") or ""
                                texts.append(f"[文件] {name} {path}")
                elif btype == "references":
                    refs = block.get("references")
                    if isinstance(refs, list):
                        for ref in refs:
                            if isinstance(ref, dict):
                                title = ref.get("title") or ref.get("sourceType") or "reference"
                                preview = str(ref.get("preview") or "")[:1200]
                                texts.append(f"[引用] {title}\n{preview}")
                elif btype == "modes":
                    modes = block.get("modes")
                    if isinstance(modes, list) and modes:
                        texts.append(f"[能力卡片] {', '.join(str(mode) for mode in modes)}")
                elif btype == "segments":
                    segs = block.get("segments")
                    if not isinstance(segs, list):
                        continue
                    for seg in segs:
                        if not isinstance(seg, dict):
                            continue
                        try:
                            stype = str(seg.get("type", ""))
                            if stype == "text":
                                texts.append(str(seg.get("content", "")))
                            elif stype == "thinking":
                                texts.append(f"[思考] {str(seg.get('content', ''))}")
                            elif stype == "tool":
                                tc = seg.get("tool")
                                if isinstance(tc, dict):
                                    _append_tool_result(texts, tc)
                            elif stype == "execution":
                                exe = seg.get("execution")
                                if isinstance(exe, dict):
                                    summary = exe.get("summary")
                                    if summary:
                                        texts.append(f"[区间] {str(summary)}")
                                    # Recurse into execution steps
                                    steps = exe.get("steps")
                                    if isinstance(steps, list):
                                        for step in steps:
                                            if isinstance(step, dict):
                                                _append_step(texts, step)
                        except Exception:
                            continue
                elif btype == "tool_calls":
                    tcs = block.get("tool_calls")
                    if isinstance(tcs, list):
                        for tc in tcs:
                            if isinstance(tc, dict):
                                _append_tool_result(texts, tc)
            except Exception:
                continue
        return "\n\n".join(t for t in texts if t.strip())
    return str(content)


def _append_tool_result(texts: list[str], tc: dict) -> None:
    tname = str(tc.get("name", ""))
    tstatus = str(tc.get("status", ""))
    if tstatus == "success":
        tresult = tc.get("result")
        if tresult is not None:
            texts.append(f"[工具 {tname}] {str(tresult)[:500]}")
        else:
            texts.append(f"[工具 {tname}] (empty result)")
    elif tstatus == "error":
        texts.append(f"[工具 {tname} 失败] {str(tc.get('error', ''))}")
    elif tstatus == "running":
        texts.append(f"[工具 {tname}] (interrupted)")
    else:
        texts.append(f"[工具调用] {tname}")


def _append_step(texts: list[str], step: dict) -> None:
    st = str(step.get("type", ""))
    title = str(step.get("title", ""))
    content = str(step.get("content", "") or "")
    output = str(step.get("outputPreview", "") or "")
    body = output or content
    body_short = body[:300] if body else ""

    if st == "tool_call":
        tn = str(step.get("toolName", ""))
        texts.append(f"[工具 {tn}: {title}] {body_short}")
    elif st == "thinking":
        texts.append(f"[思考: {title}] {body_short}")
    elif st == "command":
        texts.append(f"[命令: {title}] {body_short}")
    elif st in ("file_read", "file_write", "file_edit"):
        texts.append(f"[文件: {title}] {body_short}")
    elif st in ("web_search", "web_fetch"):
        texts.append(f"[网页: {title}] {body_short}")
    elif st == "user_interaction":
        texts.append(f"[交互: {title}]")
    elif st == "system_notice":
        texts.append(f"[系统: {title}]")
    elif st == "error_notice":
        texts.append(f"[错误: {title}]")


def _extract_segments(content: list[dict] | None) -> list[dict[str, Any]] | None:
    """Extract persisted ordered assistant timeline segments."""
    if not content:
        return None
    for block in content:
        if block.get("type") == "segments" and isinstance(block.get("segments"), list):
            return block["segments"]
    return None


def _extract_tool_calls(content: list[dict] | None) -> list[dict[str, Any]] | None:
    """Extract persisted tool calls for compatibility with older UI paths."""
    if not content:
        return None
    for block in content:
        if block.get("type") == "tool_calls" and isinstance(block.get("tool_calls"), list):
            return block["tool_calls"]
    return None


def _extract_files(content: list[dict] | None) -> list[dict[str, Any]] | None:
    """Extract files attached to a message."""
    if not content:
        return None
    for block in content:
        if block.get("type") == "files" and isinstance(block.get("files"), list):
            return block["files"]
    return None


def _extract_references(content: list[dict] | None) -> list[dict[str, Any]] | None:
    """Extract user-selected references attached to a message."""
    if not content:
        return None
    for block in content:
        if block.get("type") == "references" and isinstance(block.get("references"), list):
            return block["references"]
    return None


def _extract_modes(content: list[dict] | None) -> list[str] | None:
    """Extract one-shot capability cards attached to a user message."""
    if not content:
        return None
    for block in content:
        if block.get("type") == "modes" and isinstance(block.get("modes"), list):
            return [str(mode) for mode in block["modes"] if str(mode).strip()]
    return None


def _make_snippet(text: str, query_lower: str, snippet_len: int = 60) -> tuple[str, list[list[int]]]:
    """Extract snippet around first match and compute highlight ranges.

    Returns (snippet_text, [[start, end], ...]).
    """
    text_lower = text.lower()
    idx = text_lower.find(query_lower)
    if idx == -1:
        return (text[:snippet_len] + "..." if len(text) > snippet_len else text), []

    start = max(0, idx - snippet_len // 2)
    end = min(len(text), idx + len(query_lower) + snippet_len // 2)
    snippet = text[start:end]
    if start > 0:
        snippet = "..." + snippet
    if end < len(text):
        snippet = snippet + "..."

    # Recompute highlight positions within snippet
    ranges: list[list[int]] = []
    s_lower = snippet.lower()
    pos = 0
    while True:
        p = s_lower.find(query_lower, pos)
        if p == -1:
            break
        ranges.append([p, p + len(query_lower)])
        pos = p + len(query_lower)
    return snippet, ranges


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _glob_to_like(value: str) -> str:
    parts: list[str] = []
    for char in value:
        if char == "*":
            parts.append("%")
        elif char == "?":
            parts.append("_")
        elif char in ("\\", "%", "_"):
            parts.append(f"\\{char}")
        else:
            parts.append(char)
    return "".join(parts)


def _highlight_needle(query: str, use_glob: bool) -> str:
    if not use_glob:
        return query.lower().strip()
    parts = [part.strip().lower() for part in re.split(r"[*?]+", query) if part.strip()]
    return max(parts, key=len) if parts else ""


@router.get("/conversations/{conversation_id}/messages", response_model=MessagesResponse)
async def get_conversation_messages(
    conversation_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    conv_id = UUID(conversation_id)
    conv = await get_owned_conversation(db, user, conversation_id)

    msgs_q = (
        select(Message)
        .where(Message.conversation_id == conv_id)
        .order_by(Message.created_at.asc())
    )
    msgs = (await db.execute(msgs_q)).scalars().all()
    archived_ids = {
        str(item)
        for item in ((conv.metadata_ or {}).get("archived_message_ids") or [])
    }
    msgs = [m for m in msgs if str(m.id) not in archived_ids]
    # system_event 标记行（如自动恢复）只面向导出/审计；前端消息流只认 user/assistant，
    # 其他角色会被渲染成异常气泡，这里在读取侧过滤掉。
    msgs = [m for m in msgs if m.role in {"user", "assistant"}]

    items = [
        MessageItem(
            id=str(m.id),
            role=m.role,
            content=_extract_text(m.content),
            thinking=m.thinking_content,
            segments=_extract_segments(m.content),
            tool_calls=_extract_tool_calls(m.content),
            files=_extract_files(m.content),
            references=_extract_references(m.content),
            modes=_extract_modes(m.content),
            timestamp=m.created_at.isoformat() if m.created_at else "",
        )
        for m in msgs
    ]
    return MessagesResponse(messages=items, conversation_id=conversation_id)

@router.get("/conversation-search", response_model=ConversationSearchResponse)
async def search_conversations(
    q: str = Query(..., min_length=1, description="Search query"),
    mode: str | None = Query(default=None, description="Filter by UI surface: chat | build | design"),
    glob: bool = Query(default=False, description="Treat * and ? as glob wildcards"),
    limit: int = Query(default=80, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Search conversations by title and message content.

    Returns conversations whose title or any message content matches the query,
    along with matching message snippets and highlight ranges.
    """
    uid = _user_uuid(user)
    raw_query = q.strip()
    query_lower = raw_query.lower()
    if not query_lower:
        return ConversationSearchResponse(results=[], total=0)

    mode_filter = _normalize_mode(mode) if mode else None
    use_glob = glob or any(ch in raw_query for ch in "*?")
    show_all = raw_query in {"*", "**"}
    like_pattern = "%" if show_all else (_glob_to_like(raw_query) if use_glob else f"%{_escape_like(raw_query)}%")
    highlight_needle = _highlight_needle(raw_query, use_glob)

    base_filters = [Conversation.user_id == uid]
    if mode_filter:
        base_filters.append(Conversation.mode.in_(_mode_db_values(mode_filter)))

    conv_map: dict[UUID, Conversation] = {}
    conv_matches: dict[UUID, list[SearchMatch]] = {}

    if show_all:
        conv_rows = (
            await db.execute(
                select(Conversation)
                .where(*base_filters)
                .order_by(Conversation.updated_at.desc())
                .limit(limit)
            )
        ).scalars().all()
        conv_map.update({conv.id: conv for conv in conv_rows})
    else:
        title_rows = (
            await db.execute(
                select(Conversation)
                .where(*base_filters, Conversation.title.ilike(like_pattern, escape="\\"))
                .order_by(Conversation.updated_at.desc())
                .limit(limit)
            )
        ).scalars().all()
        conv_map.update({conv.id: conv for conv in title_rows})

        message_rows = (
            await db.execute(
                select(Message, Conversation)
                .join(Conversation, Message.conversation_id == Conversation.id)
                .where(
                    *base_filters,
                    Message.role.in_(["user", "assistant"]),
                    cast(Message.content, Text).ilike(like_pattern, escape="\\"),
                )
                .order_by(Conversation.updated_at.desc(), Message.created_at.asc())
                .limit(limit * 4)
            )
        ).all()
        for message, conv in message_rows:
            conv_map.setdefault(conv.id, conv)
            if len(conv_matches.get(conv.id, [])) >= 3:
                continue
            text = _extract_text(message.content)
            if not text:
                continue
            snippet, ranges = _make_snippet(text, highlight_needle) if highlight_needle else (
                text[:120] + ("..." if len(text) > 120 else ""),
                [],
            )
            conv_matches.setdefault(conv.id, []).append(
                SearchMatch(
                    message_id=str(message.id),
                    role=message.role,
                    snippet=snippet,
                    highlight_ranges=ranges,
                )
            )

    if not conv_map:
        return ConversationSearchResponse(results=[], total=0)

    msg_counts: dict[UUID, int] = {}
    counts_q = (
        select(Message.conversation_id, func.count(Message.id))
        .where(Message.conversation_id.in_(list(conv_map.keys())))
        .group_by(Message.conversation_id)
    )
    for cid, cnt in (await db.execute(counts_q)).all():
        msg_counts[cid] = int(cnt or 0)

    results: list[ConversationSearchResult] = []
    for cid, conv in sorted(
        conv_map.items(),
        key=lambda item: item[1].updated_at or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )[:limit]:
        results.append(
            ConversationSearchResult(
                conversation_id=str(cid),
                title=conv.title,
                mode=_normalize_mode(getattr(conv, "mode", None)),
                updated_at=conv.updated_at.isoformat() if conv.updated_at else "",
                message_count=msg_counts.get(cid, 0),
                matches=conv_matches.get(cid, []),
            )
        )

    return ConversationSearchResponse(results=results, total=len(results))


# ── Export ──────────────────────────────────────────────────────────────────

class ExportRequest(BaseModel):
    format: str = Field(default="md", description="Export format: md, html, txt")
    anonymize: bool = Field(default=False)
    includeBasicInfo: bool = Field(default=True)
    includeModelName: bool = Field(default=True)
    modelNameMode: str = Field(default="actual", description="actual, generic, custom, hidden")
    customModelName: str | None = None
    includeUserMessages: bool = Field(default=True)
    includeAssistantMessages: bool = Field(default=True)
    includeFinalText: bool = Field(default=True)
    includeThinking: bool = Field(default=True)
    includeExecution: bool = Field(default=True)
    includeToolCalls: bool = Field(default=True)
    includeToolPayload: bool = Field(default=False)
    includeToolResult: bool = Field(default=True)
    includeToolErrors: bool = Field(default=True)
    includeAttachments: bool = Field(default=True)
    includeWorkspace: bool = Field(default=True)
    includeSystemEvents: bool = Field(default=True)
    customTitle: str | None = None


def _anonymize(text: str, conversation_id: str) -> str:
    # 路径匹配只允许路径合法字符（白名单），并用负向后行断言保证左边界：
    # 避免吃掉 JSON 的收尾引号/逗号、反引号、中文标点，也避免命中 https:// 里的 "s:/"。
    # 白名单包含 CJK 文字（汉字/假名/谚文），否则 C:\Users\李明\报告.docx 会泄露中文段；
    # 但空格与中文标点（，。、）仍然终止匹配，路径后面的正文不会被吞掉。
    # workspace 规则必须先于通用规则执行。
    _cjk = '㐀-鿿぀-ヿ가-힣'  # 汉字 / 假名 / 谚文
    text = re.sub(r'(?<![A-Za-z0-9])[A-Za-z]:[\\/][A-Za-z0-9_.\-\\/' + _cjk + r']*?workspaces[\\/][A-Za-z0-9_.\-\\/' + _cjk + r']+', '<LOCAL_WORKSPACE_PATH>', text)
    text = re.sub(r'(?<![A-Za-z0-9])[A-Za-z]:[\\/][A-Za-z0-9_.\-\\/~+()#%' + _cjk + r']{6,}', '<LOCAL_PATH>', text)
    text = re.sub(r'[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}', '<UUID>', text, flags=re.IGNORECASE)
    text = re.sub(r'[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}', '<EMAIL>', text)
    text = re.sub(r'(api[_-]?key|token|secret|password)["\']?\s*[:=]\s*["\']?[^"\'\s,}]+', r'\1=<REDACTED>', text, flags=re.IGNORECASE)
    # Credentials embedded in a connection-string URL userinfo (scheme://user:PASSWORD@host)
    # — e.g. DATABASE_URL=postgresql+asyncpg://vonishapp:<pw>@postgres:5432/db. The key
    # here is DATABASE_URL (no api_key/token/secret/password token) and the value is a URL,
    # so the rule above misses it; redact the password segment between ':' and '@'.
    text = re.sub(r'(://[^\s:/@]*:)[^\s/@]+(@)', r'\1<REDACTED>\2', text)
    text = text.replace(conversation_id, '<CONVERSATION_ID>')
    return text


def _export_value(value: Any, limit: int = 2500) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        text = value
    else:
        import json
        text = json.dumps(value, ensure_ascii=False, indent=2, default=str)
    return text if len(text) <= limit else text[:limit] + "\n... <truncated>"


def _message_plain_text(message: Message) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    texts: list[str] = []
    seg_texts: list[str] = []
    if isinstance(content, list):
        for block in content:
            if not isinstance(block, dict):
                continue
            btype = str(block.get("type", ""))
            if btype == "text":
                texts.append(str(block.get("text", "")))
            elif btype == "segments":
                for seg in block.get("segments") or []:
                    if isinstance(seg, dict) and seg.get("type") == "text":
                        seg_texts.append(str(seg.get("content", "")))
    # 优先使用 segments 里按段落分界的 text（顶层 text block 是流式增量的直接拼接，
    # 没有分隔符，多段叙述会粘成一长串）；没有 segment text 时才回退到顶层 text。
    # 两者只取其一，同一段回复不会被 text block + segment text 各算一遍。
    chosen = seg_texts if any(t.strip() for t in seg_texts) else texts
    return "\n\n".join(text for text in chosen if text.strip())


def _model_label(conversation: Conversation, opts: dict[str, Any]) -> str:
    if not opts.get("includeModelName", True):
        return ""
    mode = str(opts.get("modelNameMode") or "actual")
    if mode == "hidden":
        return ""
    if mode == "generic":
        return "Agent model"
    if mode == "custom":
        return str(opts.get("customModelName") or "Custom model")
    return conversation.model


def _maybe_anonymize(text: str, conversation: Conversation, opts: dict[str, Any]) -> str:
    if opts.get("anonymize"):
        return _anonymize(text, str(conversation.id))
    return text


def _md_code(text: str) -> list[str]:
    return ["```text", text.rstrip(), "```", ""] if text.strip() else []


def _format_duration_ms(value: Any) -> str:
    try:
        return f"{round(float(value))}ms"
    except (TypeError, ValueError):
        return f"{value}ms"


def _append_tool_md(lines: list[str], tool: dict[str, Any], conversation: Conversation, opts: dict[str, Any], title: str = "Tool") -> None:
    if not opts.get("includeToolCalls", True):
        return
    name = str(tool.get("name") or tool.get("toolName") or title)
    status = str(tool.get("status") or "")
    lines += [f"#### {title}: `{name}`", "", f"- 状态: {status or 'unknown'}"]
    if opts.get("includeToolPayload"):
        args = _maybe_anonymize(_export_value(tool.get("arguments") or tool.get("input") or {}), conversation, opts)
        lines += ["- 参数:", "", *_md_code(args)]
    if status == "error" and opts.get("includeToolErrors", True):
        error = _maybe_anonymize(str(tool.get("error") or ""), conversation, opts)
        lines += ["- 错误:", "", *_md_code(error)]
    elif opts.get("includeToolResult", True):
        result = _maybe_anonymize(_export_value(tool.get("result") or tool.get("outputPreview") or ""), conversation, opts)
        if result.strip():
            lines += ["- 结果:", "", *_md_code(result)]


def _append_execution_step_md(lines: list[str], step: dict[str, Any], conversation: Conversation, opts: dict[str, Any]) -> None:
    stype = str(step.get("type") or "")
    if stype == "thinking" and not opts.get("includeThinking", True):
        return
    if stype in {"tool_call", "tool_result", "command", "web_search", "web_fetch", "file_read", "file_write", "file_edit"} and not opts.get("includeToolCalls", True):
        return
    if stype in {"system_notice", "error_notice", "user_interaction"} and not opts.get("includeSystemEvents", True):
        return
    title = str(step.get("title") or stype or "step")
    status = str(step.get("status") or "")
    lines += [f"#### {title}", "", f"- 类型: `{stype or 'unknown'}`", f"- 状态: {status or 'unknown'}"]
    if step.get("durationMs") is not None:
        lines.append(f"- 耗时: {_format_duration_ms(step.get('durationMs'))}")
    body = str(step.get("content") or step.get("outputPreview") or step.get("error") or "")
    if body.strip():
        body = _maybe_anonymize(body, conversation, opts)
        lines += ["", *_md_code(body)]
    if opts.get("includeToolResult", True):
        step_meta = step.get("metadata") if isinstance(step.get("metadata"), dict) else {}
        # 优先取完整 result；老数据可能两个 key 都没有，也可能只有截断的 result_preview。
        payload = step_meta.get("result")
        if payload in (None, ""):
            payload = step_meta.get("result_preview")
        if payload not in (None, ""):
            result_text = _maybe_anonymize(_export_value(payload), conversation, opts)
            if result_text.strip():
                lines += ["- 结果:", "", *_md_code(result_text)]
    if opts.get("includeToolPayload") and step.get("metadata"):
        meta = _maybe_anonymize(_export_value(step.get("metadata")), conversation, opts)
        lines += ["- 元数据:", "", *_md_code(meta)]


def _append_segment_md(lines: list[str], segment: dict[str, Any], conversation: Conversation, opts: dict[str, Any]) -> None:
    stype = str(segment.get("type") or "")
    if stype == "text":
        # 回复正文已由 _message_plain_text 在消息开头统一输出一次；此处不再重复输出 segment
        # 里的 text，否则同一段回复会在导出里出现多份（流式累积 + 最终消息 + 处理区间事件回放）。
        return
    if stype == "thinking":
        if opts.get("includeThinking", True):
            text = _maybe_anonymize(str(segment.get("content") or ""), conversation, opts)
            lines += ["#### Thinking", "", *_md_code(text)]
        return
    if stype == "tool":
        tool = segment.get("tool") if isinstance(segment.get("tool"), dict) else {}
        _append_tool_md(lines, tool, conversation, opts)
        return
    if stype == "workflow_error":
        if opts.get("includeSystemEvents", True):
            error = segment.get("error") if isinstance(segment.get("error"), dict) else {}
            text = _maybe_anonymize(str(error.get("message") or ""), conversation, opts)
            lines += [f"#### Workflow Error: {error.get('title') or '工作流异常'}", "", *_md_code(text)]
        return
    if stype == "execution" and opts.get("includeExecution", True):
        execution = segment.get("execution") if isinstance(segment.get("execution"), dict) else {}
        title = str(execution.get("title") or execution.get("summary") or "处理回合")
        lines += [f"### {title}", ""]
        goal = str(execution.get("goal") or "")
        if goal:
            lines += [f"- 目标: {_maybe_anonymize(goal, conversation, opts)}"]
        if execution.get("durationMs") is not None:
            lines += [f"- 耗时: {_format_duration_ms(execution.get('durationMs'))}"]
        lines.append("")
        for step in execution.get("steps") or []:
            if isinstance(step, dict):
                _append_execution_step_md(lines, step, conversation, opts)
        return


def _format_md(conversation: Conversation, msgs: list[Message], opts: dict[str, Any]) -> str:
    title = opts.get("customTitle") or (conversation.title or "export")
    now = datetime.now(timezone.utc).isoformat()
    model_label = _model_label(conversation, opts)
    lines = [
        f"# {title}",
        "",
        "> VonishAgent conversation export",
        "",
    ]
    if opts.get("includeBasicInfo"):
        lines += [
            "## Overview",
            "",
            f"- 会话标题: {title}",
            f"- 会话 ID: <CONVERSATION_ID>" if opts["anonymize"] else f"- 会话 ID: {conversation.id}",
            f"- 创建时间: {conversation.created_at.isoformat() if conversation.created_at else '—'}",
            f"- 导出时间: {now}",
            f"- 匿名化: {'是' if opts['anonymize'] else '否'}",
        ]
        if model_label:
            lines.append(f"- 模型: {model_label}")
        if opts.get("includeWorkspace"):
            meta = conversation.metadata_ or {}
            workspace_id = meta.get("workspace_id") or meta.get("project_id") or str(conversation.id)
            directory_path = meta.get("directory_path") or ""
            lines.append(f"- Workspace: {_maybe_anonymize(str(workspace_id), conversation, opts)}")
            if directory_path:
                lines.append(f"- 目录: {_maybe_anonymize(str(directory_path), conversation, opts)}")
        lines += ["", "---", ""]

    lines += ["## Conversation", ""]
    for i, m in enumerate(msgs):
        if m.role == "user" and not opts.get("includeUserMessages", True):
            continue
        if m.role == "assistant" and not opts.get("includeAssistantMessages", True):
            continue
        if m.role not in {"user", "assistant"} and not opts.get("includeSystemEvents", True):
            continue
        role = "User" if m.role == "user" else "Assistant" if m.role == "assistant" else m.role.title()
        lines += [
            f"### {i + 1}. {role}",
            "",
            f"**时间**: {m.created_at.isoformat() if m.created_at else '—'}",
            "",
        ]
        text = _maybe_anonymize(_message_plain_text(m), conversation, opts)
        if text and (m.role != "assistant" or opts.get("includeFinalText", True)):
            lines += [text, ""]
        segments = _extract_segments(m.content)
        # 消息级 thinking_content 是所有 thinking 增量的汇总；有 segments 时每段 thinking
        # 已经由对应 segment/execution step 各输出一次，这里再输出就是第 2-3 份重复。
        if opts.get("includeThinking") and m.thinking_content and not segments:
            thinking = _maybe_anonymize(m.thinking_content, conversation, opts)
            lines += ["#### Thinking", "", *_md_code(thinking)]
        if segments:
            for seg in segments:
                if isinstance(seg, dict):
                    _append_segment_md(lines, seg, conversation, opts)
        elif opts.get("includeToolCalls", True):
            for tool in _extract_tool_calls(m.content) or []:
                if isinstance(tool, dict):
                    _append_tool_md(lines, tool, conversation, opts)
        if opts.get("includeAttachments", True):
            files = _extract_files(m.content) or []
            if files:
                lines += ["#### Attachments", ""]
                for file in files:
                    if not isinstance(file, dict):
                        continue
                    name = _maybe_anonymize(str(file.get("originalName") or file.get("file_name") or "file"), conversation, opts)
                    path = _maybe_anonymize(str(file.get("workspacePath") or file.get("workspace_path") or ""), conversation, opts)
                    lines.append(f"- {name}{f' ({path})' if path else ''}")
                lines.append("")
        lines += ["---", ""]
    return "\n".join(lines)


def _format_txt(conversation: Conversation, msgs: list[Message], opts: dict[str, Any]) -> str:
    md = _format_md(conversation, msgs, opts)
    text = re.sub(r"```text\n|```", "", md)
    text = re.sub(r"^#{1,6}\s+", "", text, flags=re.MULTILINE)
    return text.replace("**", "")


def _format_html(conversation: Conversation, msgs: list[Message], opts: dict[str, Any]) -> str:
    md = _format_md(conversation, msgs, opts)
    safe_title = html.escape(str(opts.get("customTitle") or conversation.title or "export"))
    body = html.escape(md)
    body = re.sub(r"^# (.+)$", r"<h1>\1</h1>", body, flags=re.MULTILINE)
    body = re.sub(r"^## (.+)$", r"<h2>\1</h2>", body, flags=re.MULTILINE)
    body = re.sub(r"^### (.+)$", r"<h3>\1</h3>", body, flags=re.MULTILINE)
    body = re.sub(r"^#### (.+)$", r"<h4>\1</h4>", body, flags=re.MULTILINE)
    body = body.replace("&gt; VonishAgent conversation export", "<p class=\"badge\">VonishAgent conversation export</p>")
    body = body.replace("```text\n", "<pre>").replace("\n```", "</pre>")
    body = body.replace("\n", "<br />\n")
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <title>{safe_title}</title>
  <style>
    body {{ margin: 0; background: #0d0d0d; color: #e8e8e8; font: 15px/1.7 Inter, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif; }}
    main {{ max-width: 880px; margin: 0 auto; padding: 48px 32px 72px; }}
    h1 {{ font-size: 30px; line-height: 1.2; margin: 0 0 10px; letter-spacing: 0; }}
    h2 {{ margin-top: 34px; padding-top: 22px; border-top: 1px solid #2f2f2f; color: #f5f5f5; }}
    h3 {{ margin-top: 28px; color: #ffffff; }}
    h4 {{ margin: 18px 0 8px; color: #c7b7ff; }}
    .badge {{ display: inline-block; border: 1px solid #3b3b3b; border-radius: 999px; padding: 4px 10px; color: #a6a6a6; background: #181818; }}
    pre {{ white-space: pre-wrap; overflow-wrap: anywhere; background: #191919; border: 1px solid #333; border-radius: 10px; padding: 14px; color: #d6d6d6; }}
    code {{ background: #252525; border-radius: 5px; padding: 1px 5px; }}
    hr {{ border: 0; border-top: 1px solid #262626; margin: 24px 0; }}
  </style>
</head>
<body><main>{body}</main></body>
</html>"""


@router.post("/conversations/{conversation_id}/export")
async def export_conversation(
    conversation_id: str,
    request: ExportRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    conv_id = UUID(conversation_id)
    conv = await get_owned_conversation(db, user, conversation_id)

    msgs_q = (
        select(Message)
        .where(Message.conversation_id == conv_id)
        .order_by(Message.created_at.asc())
    )
    msgs = (await db.execute(msgs_q)).scalars().all()

    try:
        opts = request.model_dump()
    except Exception:
        opts = {k: getattr(request, k, None) for k in request.model_fields}
    try:
        fmt = request.format.lower().strip()
        if fmt == "txt":
            content = _format_txt(conv, msgs, opts)
            mime = "text/plain"
            ext = "txt"
        elif fmt == "html":
            content = _format_html(conv, msgs, opts)
            mime = "text/html"
            ext = "html"
        else:
            content = _format_md(conv, msgs, opts)
            mime = "text/markdown"
            ext = "md"
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Export formatting failed: {str(e)}")

    from urllib.parse import quote
    raw_title = request.customTitle or conv.title or "export"
    display_title = "".join(c for c in raw_title if c.isalnum() or c in " _-").strip()[:40] or "conversation"
    ascii_title = re.sub(r"[^A-Za-z0-9_-]+", "_", raw_title).strip("_")[:40] or "conversation"
    ts = datetime.now().strftime("%Y%m%d_%H%M")
    filename = f"{display_title}_{ts}.{ext}"
    ascii_filename = f"{ascii_title}_{ts}.{ext}"

    from fastapi.responses import Response
    return Response(
        content=content.encode("utf-8"),
        media_type=mime,
        headers={"Content-Disposition": f'attachment; filename="{ascii_filename}"; filename*=UTF-8\'\'{quote(filename)}'},
    )


# Keep backward-compat alias for chat.py
_messages: dict[str, list[dict[str, Any]]] = {}
