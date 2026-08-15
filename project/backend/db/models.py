"""SQLAlchemy 2.0 ORM models for the Agent system.

Defines all tables as specified in SPEC.md Section 3.
Uses SQLAlchemy 2.0 declarative style with type annotations.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, List, Optional

from sqlalchemy import (
    ARRAY,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

JSON_DATA = JSON().with_variant(JSONB(), "postgresql")
STRING_LIST = JSON().with_variant(ARRAY(String), "postgresql")
FLOAT_LIST = JSON().with_variant(ARRAY(Float), "postgresql")


# ---------------------------------------------------------------------------
# Base Model
# ---------------------------------------------------------------------------

class Base(DeclarativeBase):
    """Base class for all ORM models."""

    type_annotation_map = {
        dict[str, Any]: JSON_DATA,
        list[str]: STRING_LIST,
    }


def utc_now() -> datetime:
    """Return current UTC datetime."""
    return datetime.now(timezone.utc)


def new_uuid() -> uuid.UUID:
    """Generate a new UUID."""
    return uuid.uuid4()


# ---------------------------------------------------------------------------
# User Model
# ---------------------------------------------------------------------------

class User(Base):
    """User account model."""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=new_uuid
    )
    username: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str | None] = mapped_column(String(255), unique=True, nullable=True)
    avatar_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    preferences: Mapped[dict[str, Any]] = mapped_column(JSON_DATA, default=dict)
    # AI service mode: 'official' (Vonish gateway) | 'custom' (user's own provider key).
    # NULL = not chosen yet -> resolved dynamically (custom if legacy keys exist, else official).
    ai_service_mode: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )

    # Relationships
    conversations: Mapped[List["Conversation"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    memories: Mapped[List["UserMemory"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class OidcTransaction(Base):
    """Short-lived server-side Authorization Code + PKCE transaction."""

    __tablename__ = "oidc_transactions"

    id_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    state_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    verifier: Mapped[str] = mapped_column(Text, nullable=False)
    nonce: Mapped[str] = mapped_column(String(128), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class AccountSession(Base):
    """Opaque browser session backed by encrypted external OIDC tokens."""

    __tablename__ = "account_sessions"

    id_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    issuer: Mapped[str] = mapped_column(String(512), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    username: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    encrypted_tokens: Mapped[str] = mapped_column(Text, nullable=False)
    csrf_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


# ---------------------------------------------------------------------------
# Conversation Model
# ---------------------------------------------------------------------------

class Conversation(Base):
    """Chat conversation model."""

    __tablename__ = "conversations"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=new_uuid
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(255), default="新对话")
    model: Mapped[str] = mapped_column(String(50), default="deepseek-v4-pro")
    context_profile: Mapped[str] = mapped_column(String(20), default="balanced")
    # UI surface the conversation belongs to: 'chat' | 'work' | 'code'.
    # server_default keeps legacy rows / raw inserts valid; index supports per-mode listing.
    mode: Mapped[str] = mapped_column(
        String(20), default="chat", server_default="chat", index=True
    )
    workspace_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON_DATA, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )

    # Relationships
    user: Mapped[Optional["User"]] = relationship(back_populates="conversations")
    messages: Mapped[List["Message"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan"
    )
    workspace_files: Mapped[List["WorkspaceFile"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan"
    )
    resources: Mapped[List["Resource"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan"
    )
    tool_calls: Mapped[List["ToolCall"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan"
    )
    conversation_memories: Mapped[List["ConversationMemory"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan"
    )
    snapshots: Mapped[List["WorkspaceSnapshot"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan"
    )
    token_usages: Mapped[List["TokenUsage"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan"
    )
    context_builds: Mapped[List["ContextBuild"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan"
    )


# ---------------------------------------------------------------------------
# Message Model (content blocks)
# ---------------------------------------------------------------------------

class Message(Base):
    """Chat message model with content blocks support."""

    __tablename__ = "messages"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=new_uuid
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    # Content blocks array: [{"type": "text", "text": "..."}, {"type": "image", ...}]
    content: Mapped[list[dict[str, Any]]] = mapped_column(JSON_DATA, nullable=False)
    thinking_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    token_usage: Mapped[dict[str, Any] | None] = mapped_column(
        JSON_DATA, nullable=True
    )  # {input_tokens, output_tokens, cached_tokens}
    model: Mapped[str | None] = mapped_column(String(50), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    conversation: Mapped["Conversation"] = relationship(back_populates="messages")
    tool_calls: Mapped[List["ToolCall"]] = relationship(
        back_populates="message", cascade="all, delete-orphan"
    )
    token_usages: Mapped[List["TokenUsage"]] = relationship(
        back_populates="message", cascade="all, delete-orphan"
    )


# ---------------------------------------------------------------------------
# Workspace File Model
# ---------------------------------------------------------------------------

class WorkspaceFile(Base):
    """Workspace file tracking model."""

    __tablename__ = "workspace_files"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=new_uuid
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    file_size: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    resource_id: Mapped[str | None] = mapped_column(String(100), unique=True, nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), default="uploaded"
    )  # uploaded/parsing/parsed/indexed/failed
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON_DATA, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    conversation: Mapped["Conversation"] = relationship(back_populates="workspace_files")


# ---------------------------------------------------------------------------
# Resource Model
# ---------------------------------------------------------------------------

class Resource(Base):
    """Resource model for uploaded files and tool outputs."""

    __tablename__ = "resources"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=new_uuid
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    resource_type: Mapped[str] = mapped_column(String(50), nullable=False)
    # upload | tool_output | crawl_result
    uri: Mapped[str] = mapped_column(Text, nullable=False)
    mime_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    token_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="active")
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON_DATA, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    conversation: Mapped["Conversation"] = relationship(back_populates="resources")
    chunks: Mapped[List["ResourceChunk"]] = relationship(
        back_populates="resource", cascade="all, delete-orphan"
    )


# ---------------------------------------------------------------------------
# Resource Chunk Model (with vector embedding)
# ---------------------------------------------------------------------------

class ResourceChunk(Base):
    """Resource chunk model for vector recall."""

    __tablename__ = "resource_chunks"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=new_uuid
    )
    resource_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("resources.id", ondelete="CASCADE"), nullable=False
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # Using ARRAY(Float) to simulate pgvector VECTOR(1536)
    # For production: use pgvector extension with proper VECTOR type
    embedding: Mapped[list[float] | None] = mapped_column(
        FLOAT_LIST, nullable=True
    )
    token_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON_DATA, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    resource: Mapped["Resource"] = relationship(back_populates="chunks")


# ---------------------------------------------------------------------------
# Tool Call Model
# ---------------------------------------------------------------------------

class ToolCall(Base):
    """Tool call execution record model."""

    __tablename__ = "tool_calls"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=new_uuid
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True, index=True
    )
    message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("messages.id"), nullable=True
    )
    tool_name: Mapped[str] = mapped_column(String(100), nullable=False)
    external_call_id: Mapped[str | None] = mapped_column(
        String(255), nullable=True, index=True
    )
    arguments: Mapped[dict[str, Any]] = mapped_column(JSON_DATA, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default="pending"
    )  # pending/running/completed/failed
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON_DATA, nullable=True)
    normalized_result: Mapped[dict[str, Any] | None] = mapped_column(
        JSON_DATA, nullable=True
    )
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    retryable: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    execution_time_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    presentation: Mapped[dict[str, Any] | None] = mapped_column(JSON_DATA, nullable=True)
    fence: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    conversation: Mapped["Conversation"] = relationship(back_populates="tool_calls")
    message: Mapped[Optional["Message"]] = relationship(back_populates="tool_calls")


# ---------------------------------------------------------------------------
# Durable Agent Runtime V2
# ---------------------------------------------------------------------------

class AgentRuntimeState(Base):
    """Per-conversation admission, lease, and event-sequence authority.

    This row is the durable replacement for treating an in-process asyncio task
    as the source of truth. ``fence`` is incremented whenever ownership changes;
    stale workers must not settle a newer run with an older fence value.
    """

    __tablename__ = "agent_runtime_states"

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), primary_key=True
    )
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(String(32), default="idle", nullable=False)
    next_seq: Mapped[int] = mapped_column(BigInteger, default=1, nullable=False)
    owner_id: Mapped[str | None] = mapped_column(String(160), nullable=True)
    fence: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    lease_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    heartbeat_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    runtime_generation: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    active_turn_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    active_step_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    last_error: Mapped[dict[str, Any] | None] = mapped_column(JSON_DATA, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    ended_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class AgentRuntimeTurn(Base):
    """One user-to-agent runtime turn with an exactly-once terminal state."""

    __tablename__ = "agent_runtime_turns"
    __table_args__ = (
        UniqueConstraint("conversation_id", "ordinal", name="uq_runtime_turn_ordinal"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=new_uuid
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True, index=True
    )
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    fence: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="running", nullable=False)
    end_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    agent_profile: Mapped[dict[str, Any]] = mapped_column(JSON_DATA, default=dict)
    output_message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL"), nullable=True
    )
    error: Mapped[dict[str, Any] | None] = mapped_column(JSON_DATA, nullable=True)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON_DATA, default=dict)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class AgentRuntimeStep(Base):
    """A prepared model request and its following tool/action phase."""

    __tablename__ = "agent_runtime_steps"
    __table_args__ = (
        UniqueConstraint("turn_id", "ordinal", name="uq_runtime_step_ordinal"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=new_uuid
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True, index=True
    )
    turn_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agent_runtime_turns.id", ondelete="CASCADE"), nullable=False, index=True
    )
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    fence: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="running", nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    provider: Mapped[str | None] = mapped_column(String(100), nullable=True)
    finish_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSON_DATA, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class AgentPreparedRequest(Base):
    """Audit-safe manifest of the exact request shape sent to a provider.

    Large prompt bodies and secrets are deliberately not copied here. Stable
    hashes, counts, context bounds, and redaction metadata make a run debuggable
    without creating a second sensitive conversation store.
    """

    __tablename__ = "agent_prepared_requests"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=new_uuid
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True, index=True
    )
    turn_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agent_runtime_turns.id", ondelete="CASCADE"), nullable=False
    )
    step_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agent_runtime_steps.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    fence: Mapped[int] = mapped_column(BigInteger, nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    provider: Mapped[str | None] = mapped_column(String(100), nullable=True)
    context_epoch: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    message_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tool_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    estimated_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    system_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    messages_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    tools_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    history_bounds: Mapped[dict[str, Any]] = mapped_column(JSON_DATA, default=dict)
    generation: Mapped[dict[str, Any]] = mapped_column(JSON_DATA, default=dict)
    redactions: Mapped[dict[str, Any]] = mapped_column(JSON_DATA, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class AgentRuntimeEvent(Base):
    """Ordered durable lifecycle event journal for one conversation."""

    __tablename__ = "agent_runtime_events"
    __table_args__ = (
        UniqueConstraint("conversation_id", "seq", name="uq_runtime_event_seq"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=new_uuid
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True, index=True
    )
    seq: Mapped[int] = mapped_column(BigInteger, nullable=False)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    turn_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_runtime_turns.id", ondelete="CASCADE"), nullable=True
    )
    step_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_runtime_steps.id", ondelete="CASCADE"), nullable=True
    )
    fence: Mapped[int] = mapped_column(BigInteger, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON_DATA, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class AgentRuntimeProjection(Base):
    """Rebuildable, versioned read model derived from runtime events."""

    __tablename__ = "agent_runtime_projections"
    __table_args__ = (
        UniqueConstraint("conversation_id", "projection_key", name="uq_runtime_projection_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=new_uuid
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True, index=True
    )
    projection_key: Mapped[str] = mapped_column(String(100), nullable=False)
    schema_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    as_of_seq: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    state: Mapped[dict[str, Any]] = mapped_column(JSON_DATA, default=dict)
    value: Mapped[dict[str, Any]] = mapped_column(JSON_DATA, default=dict)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class AgentCompaction(Base):
    """Transactional context-compaction plan and commit record.

    The first release runs in ``shadow`` mode: it records exactly what would be
    protected or reduced without changing immutable message history.  The same
    row contract supports a later active summary commit.
    """

    __tablename__ = "agent_compactions"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=new_uuid
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True, index=True
    )
    turn_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_runtime_turns.id", ondelete="SET NULL"), nullable=True, index=True
    )
    step_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_runtime_steps.id", ondelete="SET NULL"), nullable=True, unique=True
    )
    fence: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="planned", nullable=False)
    mode: Mapped[str] = mapped_column(String(24), default="shadow", nullable=False)
    reason: Mapped[str] = mapped_column(String(120), nullable=False)
    source_as_of_seq: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    token_before: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    token_after_estimate: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    surface_bounds: Mapped[dict[str, Any]] = mapped_column(JSON_DATA, default=dict)
    protected_pairs: Mapped[list[dict[str, Any]]] = mapped_column(JSON_DATA, default=list)
    shadowed_message_ids: Mapped[list[str]] = mapped_column(JSON_DATA, default=list)
    plan: Mapped[dict[str, Any]] = mapped_column(JSON_DATA, default=dict)
    summary_model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    summary_message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL"), nullable=True
    )
    summary_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSON_DATA, nullable=True)
    planned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    committed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


# ---------------------------------------------------------------------------
# User Memory Model (long-term)
# ---------------------------------------------------------------------------

class UserMemory(Base):
    """User long-term memory model."""

    __tablename__ = "user_memories"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=new_uuid
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    memory_type: Mapped[str] = mapped_column(
        String(50), nullable=False
    )  # preference | fact | profile | task
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # Using ARRAY(Float) to simulate pgvector VECTOR(1536)
    embedding: Mapped[list[float] | None] = mapped_column(
        FLOAT_LIST, nullable=True
    )
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    source: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )  # extracted | user_defined | inferred
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON_DATA, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )

    # Relationships
    user: Mapped["User"] = relationship(back_populates="memories")


class MemoryProjectionJob(Base):
    """Transactional outbox row for external memory projections.

    The row intentionally does not foreign-key ``conversation_id``: deletion
    jobs must survive deletion of the canonical local conversation long enough
    to purge the external projection.
    """

    __tablename__ = "memory_projection_jobs"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_memory_projection_idempotency"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=new_uuid
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True, index=True
    )
    session_id: Mapped[str] = mapped_column(String(255), nullable=False)
    operation: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON_DATA, default=dict)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default="pending", server_default="pending", index=True
    )
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    max_attempts: Mapped[int] = mapped_column(Integer, default=8, server_default="8")
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )
    provider_result: Mapped[dict[str, Any]] = mapped_column(JSON_DATA, default=dict)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class MemoryDeletionLedger(Base):
    """Auditable external deletion status, including known partial purges."""

    __tablename__ = "memory_deletion_ledger"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=new_uuid
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    target_kind: Mapped[str] = mapped_column(String(40), nullable=False)
    target_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        String(30), default="requested", server_default="requested", index=True
    )
    details: Mapped[dict[str, Any]] = mapped_column(JSON_DATA, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


# ---------------------------------------------------------------------------
# API Provider Config Model
# ---------------------------------------------------------------------------

class ApiProviderConfig(Base):
    """Persisted API credentials and endpoint configuration."""

    __tablename__ = "api_provider_configs"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=new_uuid
    )
    user_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    api_base: Mapped[str] = mapped_column(Text, nullable=False)
    api_key_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )


# ---------------------------------------------------------------------------
# Conversation Memory Model
# ---------------------------------------------------------------------------

class ConversationMemory(Base):
    """Conversation-level memory model."""

    __tablename__ = "conversation_memories"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=new_uuid
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    memory_type: Mapped[str] = mapped_column(String(50), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # Using ARRAY(Float) to simulate pgvector VECTOR(1536)
    embedding: Mapped[list[float] | None] = mapped_column(
        FLOAT_LIST, nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    conversation: Mapped["Conversation"] = relationship(
        back_populates="conversation_memories"
    )


# ---------------------------------------------------------------------------
# Workspace Snapshot Model
# ---------------------------------------------------------------------------

class WorkspaceSnapshot(Base):
    """Workspace snapshot model."""

    __tablename__ = "workspace_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=new_uuid
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    snapshot_type: Mapped[str] = mapped_column(
        String(20), nullable=False
    )  # before | after
    file_manifest: Mapped[dict[str, Any]] = mapped_column(JSON_DATA, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    conversation: Mapped["Conversation"] = relationship(back_populates="snapshots")


# ---------------------------------------------------------------------------
# Token Usage Model
# ---------------------------------------------------------------------------

class TokenUsage(Base):
    """Token usage tracking model."""

    __tablename__ = "token_usage"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=new_uuid
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("messages.id"), nullable=True
    )
    model: Mapped[str] = mapped_column(String(50), nullable=False)
    cached_input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    uncached_input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    conversation: Mapped["Conversation"] = relationship(back_populates="token_usages")
    message: Mapped[Optional["Message"]] = relationship(back_populates="token_usages")


# ---------------------------------------------------------------------------
# Context Build Model
# ---------------------------------------------------------------------------

class ContextBuild(Base):
    """Context build record model."""

    __tablename__ = "context_builds"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=new_uuid
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    profile: Mapped[str] = mapped_column(String(20), nullable=False)
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    max_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    components: Mapped[dict[str, Any]] = mapped_column(
        JSON_DATA, nullable=False
    )  # component token usage details
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    conversation: Mapped["Conversation"] = relationship(back_populates="context_builds")


# ---------------------------------------------------------------------------
# Git Timeline / Checkpoint Models
# ---------------------------------------------------------------------------

class GitCommitRecord(Base):
    """Hidden Shadow Git checkpoint metadata."""

    __tablename__ = "git_commit_records"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    workspace_id: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True
    )
    turn_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    commit_hash: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    short_hash: Mapped[str] = mapped_column(String(16), nullable=False)
    kind: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[str] = mapped_column(String(40), default="system")
    shadow_path: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON_DATA, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TurnGitState(Base):
    """Maps a user turn to before/after Shadow Git checkpoints."""

    __tablename__ = "turn_git_states"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    turn_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    before_commit_hash: Mapped[str | None] = mapped_column(String(80), nullable=True)
    after_commit_hash: Mapped[str | None] = mapped_column(String(80), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="running")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON_DATA, default=dict)


class ArtifactVersionRecord(Base):
    """Version pointer for a workspace artifact stored in Shadow Git."""

    __tablename__ = "artifact_version_records"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    workspace_id: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True
    )
    artifact_path: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    label: Mapped[str] = mapped_column(String(80), nullable=False)
    commit_hash: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON_DATA, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ConversationBranch(Base):
    """Archived conversation branch created by edit/retry rollback."""

    __tablename__ = "conversation_branches"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    parent_turn_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    branch_type: Mapped[str] = mapped_column(String(30), default="edit")
    archived_message_ids: Mapped[list[str]] = mapped_column(STRING_LIST, default=list)
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", JSON_DATA, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
