"""Stable runtime and tool-result contracts.

These models intentionally sit above provider-specific payloads. The database,
SSE layer, context builder, and frontend may all derive their own projections
without depending on a raw handler return shape.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class RuntimeStatus(StrEnum):
    IDLE = "idle"
    RUNNING = "running"
    WAITING_USER = "waiting_user"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"


class RuntimeEndReason(StrEnum):
    COMPLETED = "completed"
    USER_CANCELLED = "user_cancelled"
    INTERACTION_CANCELLED = "interaction_cancelled"
    PROVIDER_ERROR = "provider_error"
    TOOL_ERROR = "tool_error"
    EMPTY_MODEL_RESPONSE = "empty_model_response"
    MAX_ROUNDS = "max_rounds"
    CONTEXT_LIMIT = "context_limit"
    LEASE_LOST = "lease_lost"
    PROCESS_INTERRUPTED = "process_interrupted"
    RUNTIME_ERROR = "runtime_error"


class ToolExecutionStatus(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    BLOCKED = "blocked"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"
    UNKNOWN_OUTCOME = "unknown_outcome"


class ToolErrorCode(StrEnum):
    VALIDATION = "validation_error"
    UNAVAILABLE = "tool_unavailable"
    APPROVAL_REQUIRED = "approval_required"
    APPROVAL_REJECTED = "approval_rejected"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"
    PERMISSION_DENIED = "permission_denied"
    NOT_FOUND = "not_found"
    RATE_LIMITED = "rate_limited"
    NETWORK = "network_error"
    HANDLER = "handler_error"
    STALE_REGISTRATION = "stale_registration"
    CONFLICT = "version_conflict"
    UNKNOWN_OUTCOME = "unknown_outcome"
    UNKNOWN = "unknown_error"


class ToolPresentation(BaseModel):
    """Small, UI-safe view; never the authoritative raw result."""

    title: str
    summary: str = ""
    tone: str = "neutral"
    expandable: bool = True
    default_expanded: bool = False
    metrics: dict[str, Any] = Field(default_factory=dict)
    artifact_handles: list[dict[str, Any]] = Field(default_factory=list)


class NormalizedToolResult(BaseModel):
    """Provider-agnostic tool outcome used by storage, context, and UI."""

    schema_version: int = 1
    tool_name: str
    call_id: str
    status: ToolExecutionStatus
    success: bool
    data: Any = None
    error_code: ToolErrorCode | None = None
    error_message: str | None = None
    retryable: bool = False
    execution_time_ms: float = 0.0
    attempts: int = 1
    presentation: ToolPresentation
    metadata: dict[str, Any] = Field(default_factory=dict)


def classify_tool_error(message: str | None) -> tuple[ToolErrorCode, bool]:
    """Map unstable handler text to a small, stable error taxonomy."""

    text = str(message or "").lower()
    if "validation" in text or "invalid argument" in text:
        return ToolErrorCode.VALIDATION, False
    if "approval" in text or "confirmation" in text:
        return ToolErrorCode.APPROVAL_REQUIRED, False
    if "timed out" in text or "timeout" in text:
        return ToolErrorCode.TIMEOUT, True
    if "cancel" in text or "aborted" in text:
        return ToolErrorCode.CANCELLED, False
    if "permission" in text or "denied" in text or "forbidden" in text:
        return ToolErrorCode.PERMISSION_DENIED, False
    if "not found" in text or "no handler" in text or "unavailable" in text:
        return ToolErrorCode.NOT_FOUND, False
    if "registration changed" in text or "stale registration" in text:
        return ToolErrorCode.STALE_REGISTRATION, False
    if "file_version_conflict" in text or "version conflict" in text:
        return ToolErrorCode.CONFLICT, True
    if (
        "unknown outcome" in text
        or "settlement was not observed" in text
        or "process_interrupted" in text
    ):
        return ToolErrorCode.UNKNOWN_OUTCOME, False
    if "429" in text or "rate limit" in text:
        return ToolErrorCode.RATE_LIMITED, True
    if any(token in text for token in ("network", "connection", "http 0", "dns")):
        return ToolErrorCode.NETWORK, True
    return ToolErrorCode.HANDLER if text else ToolErrorCode.UNKNOWN, False


def make_tool_presentation(
    *,
    tool_name: str,
    success: bool,
    result: Any,
    error_message: str | None,
    execution_time_ms: float,
) -> ToolPresentation:
    """Produce a bounded summary without leaking a full result into card chrome."""

    if success:
        title = tool_name.replace("_", " ").strip().title() or "Tool"
        summary = "Completed"
        tone = "success"
        if isinstance(result, dict):
            if result.get("skipped"):
                summary = str(result.get("reason") or "Skipped")[:240]
                tone = "warning"
            elif result.get("summary"):
                summary = str(result["summary"])[:240]
            elif result.get("message"):
                summary = str(result["message"])[:240]
        artifacts: list[dict[str, Any]] = []
        if isinstance(result, dict) and isinstance(result.get("artifact"), dict):
            artifacts.append(dict(result["artifact"]))
    else:
        title = f"{tool_name.replace('_', ' ').strip().title() or 'Tool'} failed"
        summary = str(error_message or "Tool execution failed")[:240]
        tone = "error"
        artifacts = []
    return ToolPresentation(
        title=title,
        summary=summary,
        tone=tone,
        metrics={"duration_ms": round(float(execution_time_ms or 0), 2)},
        artifact_handles=artifacts,
    )
