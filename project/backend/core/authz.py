"""Authorization helpers for owner-scoped cloud mode."""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.auth import DEV_USER_ID, DEV_USER_UUID, User
from core.config import settings
from db.models import Conversation


def user_uuid(user: User) -> UUID:
    """Return the DB UUID used for Conversation.user_id."""
    if user.id == DEV_USER_ID:
        return DEV_USER_UUID
    try:
        return UUID(str(user.id))
    except ValueError:
        if settings.auth_required:
            raise HTTPException(
                status_code=401,
                detail="Invalid user id in access token",
            ) from None
        return UUID("00000000-0000-0000-0000-000000000001")


def enforce_owner_scope() -> bool:
    """Whether owner checks should be strict.

    Local dev remains permissive unless AUTH_REQUIRED=true. This avoids breaking
    old local conversations created before multi-user hardening.
    """
    return bool(settings.auth_required)


async def get_owned_conversation(
    db: AsyncSession,
    user: User,
    conversation_id: str,
) -> Conversation:
    conv_id = UUID(conversation_id)
    stmt = select(Conversation).where(Conversation.id == conv_id)
    if enforce_owner_scope():
        stmt = stmt.where(Conversation.user_id == user_uuid(user))
    conv = (await db.execute(stmt)).scalar()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conv


async def user_can_access_workspace(
    db: AsyncSession,
    user: User,
    workspace_id: str,
) -> bool:
    """Return true if workspace id belongs to the user.

    A workspace can be either a conversation id or a project/workspace id stored
    in conversation metadata.
    """
    if not enforce_owner_scope():
        return True

    uid = user_uuid(user)
    conditions = []
    try:
        conditions.append(Conversation.id == UUID(workspace_id))
    except ValueError:
        pass
    conditions.extend(
        [
            Conversation.metadata_["workspace_id"].as_string() == workspace_id,
            Conversation.metadata_["project_id"].as_string() == workspace_id,
        ]
    )
    stmt = select(Conversation.id).where(Conversation.user_id == uid).where(or_(*conditions)).limit(1)
    return (await db.execute(stmt)).scalar() is not None


async def require_workspace_access(
    db: AsyncSession,
    user: User,
    workspace_id: str,
) -> None:
    if not await user_can_access_workspace(db, user, workspace_id):
        raise HTTPException(status_code=404, detail="Workspace not found")
