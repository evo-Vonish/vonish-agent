"""Pure, versioned runtime projections and their registry."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class ProjectionEvent:
    seq: int
    event_type: str
    turn_id: str | None
    step_id: str | None
    fence: int
    payload: dict[str, Any]
    created_at: str


class ProjectionDefinition(Protocol):
    key: str
    state_version: int

    def init(self) -> dict[str, Any]: ...
    def apply(self, previous: dict[str, Any], event: ProjectionEvent) -> dict[str, Any]: ...
    def view(self, state: dict[str, Any]) -> dict[str, Any]: ...


class ProjectionRegistry:
    def __init__(self) -> None:
        self._definitions: dict[str, ProjectionDefinition] = {}

    def register(self, definition: ProjectionDefinition) -> None:
        existing = self._definitions.get(definition.key)
        if existing and existing.state_version == definition.state_version:
            return
        self._definitions[definition.key] = definition

    def definitions(self) -> tuple[ProjectionDefinition, ...]:
        return tuple(self._definitions[key] for key in sorted(self._definitions))

    def get(self, key: str) -> ProjectionDefinition | None:
        return self._definitions.get(key)

    def unregister(self, key: str) -> ProjectionDefinition | None:
        """Remove a projection definition without deleting its rebuildable data."""

        return self._definitions.pop(key, None)

    def fold(
        self,
        definition: ProjectionDefinition,
        events: list[ProjectionEvent],
        initial: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        state = initial if initial is not None else definition.init()
        for event in events:
            state = definition.apply(state, event)
        view = definition.view(state)
        if not isinstance(view, dict):
            raise TypeError(f"Projection {definition.key} returned a non-object view")
        return state, view


class RuntimeStatusProjection:
    key = "runtime.status"
    state_version = 2

    def init(self) -> dict[str, Any]:
        return {"running": False, "status": "idle", "error": None}

    def apply(self, previous: dict[str, Any], event: ProjectionEvent) -> dict[str, Any]:
        if event.event_type == "turn_started":
            return {
                "running": True,
                "status": "running",
                "turn_id": event.turn_id,
                "turn_ordinal": event.payload.get("ordinal"),
                "fence": event.fence,
                "started_at": event.created_at,
                "error": None,
            }
        if event.event_type == "runtime_status_changed":
            return {
                **previous,
                **event.payload,
                "running": True,
                "status": event.payload.get("status", previous.get("status", "running")),
                "turn_id": event.turn_id,
                "fence": event.fence,
            }
        if event.event_type in {"turn_ended", "runtime_repaired"}:
            return {
                **previous,
                **event.payload,
                "running": False,
                "status": event.payload.get("status", "interrupted"),
                "turn_id": event.turn_id or previous.get("turn_id"),
                "fence": event.fence,
                "ended_at": event.created_at,
            }
        return previous

    def view(self, state: dict[str, Any]) -> dict[str, Any]:
        return dict(state)


class TurnSummaryProjection:
    key = "turn.summary"
    state_version = 1

    def init(self) -> dict[str, Any]:
        return {
            "turns": [],
            "current": None,
        }

    def apply(self, previous: dict[str, Any], event: ProjectionEvent) -> dict[str, Any]:
        if event.event_type == "turn_started":
            current = {
                "turn_id": event.turn_id,
                "ordinal": event.payload.get("ordinal"),
                "status": "running",
                "started_at": event.created_at,
                "step_count": 0,
                "tool_count": 0,
                "failed_tool_count": 0,
            }
            return {"turns": list(previous.get("turns", [])), "current": current}
        current = previous.get("current")
        if not isinstance(current, dict) or current.get("turn_id") != event.turn_id:
            return previous
        if event.event_type == "model_step_started":
            return {
                **previous,
                "current": {**current, "step_count": int(current.get("step_count", 0)) + 1},
            }
        if event.event_type == "tool_batch_settled":
            return {
                **previous,
                "current": {
                    **current,
                    "tool_count": int(current.get("tool_count", 0))
                    + int(event.payload.get("call_count", 0) or 0),
                    "failed_tool_count": int(current.get("failed_tool_count", 0))
                    + int(event.payload.get("failed", 0) or 0),
                },
            }
        if event.event_type == "turn_ended":
            completed = {
                **current,
                "status": event.payload.get("status", "completed"),
                "end_reason": event.payload.get("end_reason"),
                "ended_at": event.created_at,
                "output_message_id": event.payload.get("output_message_id"),
            }
            try:
                started = datetime.fromisoformat(str(current.get("started_at")))
                ended = datetime.fromisoformat(event.created_at)
                completed["duration_ms"] = max(0, int((ended - started).total_seconds() * 1000))
            except (TypeError, ValueError):
                pass
            turns = [*list(previous.get("turns", []))[-49:], completed]
            return {"turns": turns, "current": None}
        return previous

    def view(self, state: dict[str, Any]) -> dict[str, Any]:
        return {
            "current": state.get("current"),
            "recent": list(state.get("turns", []))[-20:],
        }


class ToolGroupsProjection:
    key = "tool.groups"
    state_version = 1

    def init(self) -> dict[str, Any]:
        return {"groups": []}

    @staticmethod
    def _group_id(payload: dict[str, Any], event: ProjectionEvent) -> str:
        call_ids = payload.get("call_ids") or []
        return str(call_ids[0]) if call_ids else f"{event.turn_id}:{event.step_id}:{event.seq}"

    def apply(self, previous: dict[str, Any], event: ProjectionEvent) -> dict[str, Any]:
        groups = list(previous.get("groups", []))
        if event.event_type == "tool_batch_started":
            group = {
                "id": self._group_id(event.payload, event),
                "turn_id": event.turn_id,
                "step_id": event.step_id,
                "status": "running",
                "started_at": event.created_at,
                "call_ids": event.payload.get("call_ids", []),
                "tool_names": event.payload.get("tool_names", []),
                "results": [],
            }
            return {"groups": [*groups[-99:], group]}
        if event.event_type == "tool_batch_settled":
            result_ids = [str(item.get("call_id") or "") for item in event.payload.get("results", [])]
            index = next(
                (
                    idx
                    for idx in range(len(groups) - 1, -1, -1)
                    if groups[idx].get("step_id") == event.step_id
                    or bool(set(groups[idx].get("call_ids", [])) & set(result_ids))
                ),
                -1,
            )
            if index < 0:
                return previous
            groups[index] = {
                **groups[index],
                "status": "failed" if int(event.payload.get("failed", 0) or 0) else "completed",
                "ended_at": event.created_at,
                "succeeded": event.payload.get("succeeded", 0),
                "failed": event.payload.get("failed", 0),
                "results": event.payload.get("results", []),
            }
            return {"groups": groups}
        return previous

    def view(self, state: dict[str, Any]) -> dict[str, Any]:
        return {"groups": list(state.get("groups", []))[-50:]}


class InteractionProjection:
    key = "interaction.pending"
    state_version = 1

    def init(self) -> dict[str, Any]:
        return {"pending": None}

    def apply(self, previous: dict[str, Any], event: ProjectionEvent) -> dict[str, Any]:
        if event.event_type == "runtime_status_changed":
            if event.payload.get("status") == "waiting_user":
                return {"pending": dict(event.payload)}
            if event.payload.get("status") == "running":
                return {"pending": None}
        if event.event_type == "turn_ended":
            return {"pending": None}
        return previous

    def view(self, state: dict[str, Any]) -> dict[str, Any]:
        return dict(state)


class CompactionProjection:
    key = "context.compaction"
    state_version = 1

    def init(self) -> dict[str, Any]:
        return {"latest": None, "count": 0}

    def apply(self, previous: dict[str, Any], event: ProjectionEvent) -> dict[str, Any]:
        if event.event_type not in {
            "compaction_shadow_planned",
            "compaction_shadow_committed",
            "compaction_shadow_abandoned",
        }:
            return previous
        if event.event_type == "compaction_shadow_planned":
            return {
                **previous,
                "pending": {
                    **event.payload,
                    "as_of_seq": event.seq,
                    "created_at": event.created_at,
                },
            }
        if event.event_type == "compaction_shadow_abandoned":
            pending = previous.get("pending")
            if not isinstance(pending, dict) or pending.get("compaction_id") != event.payload.get(
                "compaction_id"
            ):
                return previous
            return {
                **previous,
                "pending": None,
                "last_abandoned": {
                    **event.payload,
                    "as_of_seq": event.seq,
                    "created_at": event.created_at,
                },
            }
        return {
            "latest": {**event.payload, "as_of_seq": event.seq, "created_at": event.created_at},
            "count": int(previous.get("count", 0)) + 1,
            "pending": None,
        }

    def view(self, state: dict[str, Any]) -> dict[str, Any]:
        return dict(state)


class ToolDomainProjection:
    """Generic projection for artifacts, browser, research, and todo surfaces."""

    state_version = 1

    def __init__(self, key: str, accepted_prefixes: tuple[str, ...]) -> None:
        self.key = key
        self.accepted_prefixes = accepted_prefixes

    def init(self) -> dict[str, Any]:
        return {"items": []}

    def apply(self, previous: dict[str, Any], event: ProjectionEvent) -> dict[str, Any]:
        if event.event_type != "tool_batch_settled":
            return previous
        accepted = [
            item
            for item in event.payload.get("results", [])
            if str(item.get("tool_name") or "").startswith(self.accepted_prefixes)
            or (
                self.key == "artifact.index"
                and bool((item.get("presentation") or {}).get("artifact_handles"))
            )
            or (self.key == "todo.current" and item.get("tool_name") == "set_todo_list")
        ]
        if not accepted:
            return previous
        items = [*list(previous.get("items", [])), *accepted]
        return {"items": items[-100:]}

    def view(self, state: dict[str, Any]) -> dict[str, Any]:
        items = list(state.get("items", []))
        if self.key == "todo.current":
            return {"current": items[-1] if items else None}
        return {"items": items[-50:]}


registry = ProjectionRegistry()
registry.register(RuntimeStatusProjection())
registry.register(TurnSummaryProjection())
registry.register(ToolGroupsProjection())
registry.register(InteractionProjection())
registry.register(CompactionProjection())
registry.register(ToolDomainProjection("artifact.index", ("open_artifact", "generate_")))
registry.register(ToolDomainProjection("browser.sessions", ("browser_",)))
registry.register(ToolDomainProjection("research.run", ("research", "deep_research", "web_")))
registry.register(ToolDomainProjection("todo.current", ("set_todo_list",)))
