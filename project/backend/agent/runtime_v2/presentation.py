"""Stable conversation-node adapters for Runtime V2 projections.

The event journal and projections are durable facts.  Conversation nodes are a
bounded presentation contract: clients can render known node kinds richly and
fall back to the generic title/summary fields for future projection types.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from pydantic import BaseModel, Field


NodeKind = Literal[
    "runtime",
    "turn",
    "tool_group",
    "interaction",
    "artifact",
    "browser",
    "research",
    "todo",
    "generic",
]


class ConversationNode(BaseModel):
    id: str
    kind: NodeKind
    projection_key: str
    title: str
    summary: str = ""
    status: str = "idle"
    tone: str = "neutral"
    expandable: bool = False
    as_of_seq: int = 0
    payload: dict[str, Any] = Field(default_factory=dict)


def _stable_id(projection_key: str, value: Any, suffix: str = "") -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode(
        "utf-8"
    )
    digest = hashlib.sha256(encoded).hexdigest()[:16]
    tail = f":{suffix}" if suffix else ""
    return f"{projection_key}:{digest}{tail}"


def _tone(status: str) -> str:
    if status in {"failed", "interrupted", "cancelled", "timed_out", "unknown_outcome"}:
        return "error"
    if status in {"waiting_user", "blocked", "skipped"}:
        return "warning"
    if status in {"completed", "succeeded", "success"}:
        return "success"
    if status == "running":
        return "active"
    return "neutral"


def _summary(value: dict[str, Any]) -> str:
    for key in ("summary", "message", "description", "title", "end_reason"):
        candidate = value.get(key)
        if candidate:
            return str(candidate)[:320]
    return ""


def _node(
    *,
    projection_key: str,
    as_of_seq: int,
    kind: NodeKind,
    title: str,
    value: dict[str, Any],
    suffix: str = "",
    status: str | None = None,
    expandable: bool = False,
) -> ConversationNode:
    resolved_status = str(status or value.get("status") or "idle")
    return ConversationNode(
        id=_stable_id(projection_key, value, suffix),
        kind=kind,
        projection_key=projection_key,
        title=title,
        summary=_summary(value),
        status=resolved_status,
        tone=_tone(resolved_status),
        expandable=expandable,
        as_of_seq=as_of_seq,
        payload=value,
    )


def build_conversation_nodes(projection_bundle: dict[str, Any]) -> list[dict[str, Any]]:
    """Convert every projection into one or more forward-compatible nodes."""

    nodes: list[ConversationNode] = []
    views = projection_bundle.get("views") or {}
    for projection_key in sorted(views):
        envelope = views.get(projection_key) or {}
        as_of_seq = int(envelope.get("as_of_seq") or 0)
        value = envelope.get("value") or {}
        if not isinstance(value, dict):
            value = {"value": value}

        if projection_key == "runtime.status":
            nodes.append(
                _node(
                    projection_key=projection_key,
                    as_of_seq=as_of_seq,
                    kind="runtime",
                    title="Agent runtime",
                    value=value,
                    status=str(value.get("status") or "idle"),
                    expandable=bool(value.get("error")),
                )
            )
            continue

        if projection_key == "turn.summary":
            current = value.get("current")
            if isinstance(current, dict):
                nodes.append(
                    _node(
                        projection_key=projection_key,
                        as_of_seq=as_of_seq,
                        kind="turn",
                        title="Current turn",
                        value=current,
                        suffix=str(current.get("turn_id") or "current"),
                        expandable=True,
                    )
                )
            for item in value.get("recent") or []:
                if isinstance(item, dict):
                    nodes.append(
                        _node(
                            projection_key=projection_key,
                            as_of_seq=as_of_seq,
                            kind="turn",
                            title=f"Turn {item.get('ordinal') or ''}".strip(),
                            value=item,
                            suffix=str(item.get("turn_id") or item.get("ordinal") or "turn"),
                            expandable=True,
                        )
                    )
            continue

        if projection_key == "tool.groups":
            for item in value.get("groups") or []:
                if not isinstance(item, dict):
                    continue
                count = len(item.get("call_ids") or [])
                title = f"{count} tool{'s' if count != 1 else ''}"
                nodes.append(
                    _node(
                        projection_key=projection_key,
                        as_of_seq=as_of_seq,
                        kind="tool_group",
                        title=title,
                        value=item,
                        suffix=str(item.get("id") or "tools"),
                        expandable=True,
                    )
                )
            continue

        if projection_key == "interaction.pending":
            pending = value.get("pending")
            if isinstance(pending, dict):
                nodes.append(
                    _node(
                        projection_key=projection_key,
                        as_of_seq=as_of_seq,
                        kind="interaction",
                        title=str(pending.get("title") or "Input required"),
                        value=pending,
                        suffix=str(pending.get("interaction_id") or "pending"),
                        status="waiting_user",
                        expandable=True,
                    )
                )
            continue

        domain_kinds: dict[str, tuple[NodeKind, str]] = {
            "artifact.index": ("artifact", "Artifact"),
            "browser.sessions": ("browser", "Browser session"),
            "research.run": ("research", "Research"),
            "todo.current": ("todo", "Task list"),
        }
        domain = domain_kinds.get(projection_key)
        if domain:
            kind, default_title = domain
            items = value.get("items")
            if projection_key == "todo.current":
                items = [value.get("current")] if value.get("current") else []
            for index, item in enumerate(items or []):
                if not isinstance(item, dict):
                    continue
                presentation = item.get("presentation") or {}
                materialized = {
                    **item,
                    "summary": presentation.get("summary") or _summary(item),
                }
                nodes.append(
                    _node(
                        projection_key=projection_key,
                        as_of_seq=as_of_seq,
                        kind=kind,
                        title=str(presentation.get("title") or default_title),
                        value=materialized,
                        suffix=str(item.get("call_id") or index),
                        status=str(item.get("status") or "completed"),
                        expandable=True,
                    )
                )
            continue

        # Unknown projections remain visible and inspectable.  New backend
        # features therefore degrade to one generic node on older frontends.
        nodes.append(
            _node(
                projection_key=projection_key,
                as_of_seq=as_of_seq,
                kind="generic",
                title=projection_key.replace(".", " ").replace("_", " ").title(),
                value=value,
                expandable=True,
            )
        )

    return [node.model_dump(mode="json") for node in nodes]
