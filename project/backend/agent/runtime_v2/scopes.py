"""Typed Agent/Turn/Invocation scope overlays.

Scopes may narrow root capabilities and contribute prompt/presentation metadata.
They cannot replace identity, tenant ownership, event storage, secret storage,
fencing, or schema validation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


TRUSTED_ROOT_CAPABILITIES = frozenset(
    {
        "identity",
        "tenant_root",
        "event_store",
        "secret_store",
        "lease_fencing",
        "schema_validation",
    }
)


class ScopeLayer(StrEnum):
    APPLICATION = "application"
    LOCATION = "location"
    AGENT = "agent"
    TURN = "turn"
    INVOCATION = "invocation"


@dataclass(frozen=True, slots=True)
class AgentProfile:
    profile_id: str
    version: int
    interaction_style: str
    workspace_requirement: str
    prompt_contributions: tuple[str, ...] = ()
    preferred_tool_categories: tuple[str, ...] = ()
    projection_keys: tuple[str, ...] = ()
    permission_baseline: str = "full_access"


PROFILES: dict[str, AgentProfile] = {
    "chat": AgentProfile(
        profile_id="chat",
        version=2,
        interaction_style="conversation_first",
        workspace_requirement="optional",
        prompt_contributions=(
            "Give a self-contained user-facing answer after tool work; keep runtime narration out of the final answer.",
        ),
        preferred_tool_categories=("general", "web", "research", "browser"),
        projection_keys=("runtime.status", "turn.summary", "tool.groups"),
    ),
    "work": AgentProfile(
        profile_id="work",
        version=2,
        interaction_style="artifact_first",
        workspace_requirement="project_or_optional",
        prompt_contributions=(
            "Plan, inspect source material, produce the requested office artifact, validate it, and announce the final artifact handle.",
        ),
        preferred_tool_categories=("research", "document", "artifact", "web", "browser"),
        projection_keys=(
            "runtime.status",
            "turn.summary",
            "tool.groups",
            "artifact.index",
            "research.run",
            "todo.current",
        ),
    ),
    "code": AgentProfile(
        profile_id="code",
        version=2,
        interaction_style="repository_task_first",
        workspace_requirement="required",
        prompt_contributions=(
            "Read the repository before editing, make scoped changes, and verify the affected behavior with concrete commands.",
        ),
        preferred_tool_categories=("filesystem", "command", "git", "browser", "general"),
        projection_keys=(
            "runtime.status",
            "turn.summary",
            "tool.groups",
            "todo.current",
            "browser.sessions",
        ),
    ),
    "design": AgentProfile(
        profile_id="design",
        version=1,
        interaction_style="visual_artifact_first",
        workspace_requirement="project_or_optional",
        prompt_contributions=(
            "Create and inspect visual artifacts on the design surface; validate layout before delivery.",
        ),
        preferred_tool_categories=("artifact", "browser", "filesystem"),
        projection_keys=("runtime.status", "artifact.index", "tool.groups"),
    ),
}

PROFILE_ALIASES = {
    "build": "work",
    "cowork": "work",
    "coding": "code",
}


def resolve_agent_profile(profile_id: str | None) -> AgentProfile:
    key = str(profile_id or "chat").strip().lower()
    key = PROFILE_ALIASES.get(key, key)
    return PROFILES.get(key, PROFILES["chat"])


@dataclass(frozen=True, slots=True)
class RuntimeScope:
    layer: ScopeLayer
    profile: AgentProfile
    root_tools: frozenset[str]
    allowed_tools: frozenset[str]
    prompt_contributions: tuple[str, ...] = ()
    policy: dict[str, Any] = field(default_factory=dict)
    projection_keys: tuple[str, ...] = ()
    parent: "RuntimeScope | None" = None

    def derive(
        self,
        *,
        layer: ScopeLayer,
        allow_tools: set[str] | frozenset[str] | None = None,
        prompt_contributions: tuple[str, ...] = (),
        policy: dict[str, Any] | None = None,
        projection_keys: tuple[str, ...] = (),
    ) -> "RuntimeScope":
        requested = self.allowed_tools if allow_tools is None else frozenset(allow_tools)
        # Monotonic capability rule: descendants can only narrow. An attempted
        # addition that was not root-authorized is silently absent, never promoted.
        allowed = self.allowed_tools.intersection(requested).intersection(self.root_tools)
        child_policy = {**self.policy, **(policy or {})}
        for trusted in TRUSTED_ROOT_CAPABILITIES:
            if trusted in child_policy and child_policy[trusted] != self.policy.get(trusted):
                raise PermissionError(f"Scope {layer.value} cannot replace trusted capability {trusted}")
        return RuntimeScope(
            layer=layer,
            profile=self.profile,
            root_tools=self.root_tools,
            allowed_tools=allowed,
            prompt_contributions=(*self.prompt_contributions, *prompt_contributions),
            policy=child_policy,
            projection_keys=tuple(dict.fromkeys((*self.projection_keys, *projection_keys))),
            parent=self,
        )


def build_scope_stack(
    *,
    profile_id: str,
    root_tools: set[str] | frozenset[str],
    workspace_id: str | None,
    permission_mode: str,
    directory_access_mode: str,
) -> RuntimeScope:
    profile = resolve_agent_profile(profile_id)
    root = frozenset(root_tools)
    application = RuntimeScope(
        layer=ScopeLayer.APPLICATION,
        profile=profile,
        root_tools=root,
        allowed_tools=root,
        policy={
            capability: "root-owned" for capability in TRUSTED_ROOT_CAPABILITIES
        },
    )
    location = application.derive(
        layer=ScopeLayer.LOCATION,
        policy={
            "workspace_id": workspace_id,
            "directory_access_mode": directory_access_mode,
        },
    )
    agent = location.derive(
        layer=ScopeLayer.AGENT,
        prompt_contributions=profile.prompt_contributions,
        policy={"permission_mode": permission_mode, "profile_version": profile.version},
        projection_keys=profile.projection_keys,
    )
    return agent.derive(layer=ScopeLayer.TURN)


@dataclass(frozen=True, slots=True)
class InvocationScope:
    turn_scope: RuntimeScope
    call_id: str
    tool_name: str
    registration_generation: int
    registration_identity: str
    timeout_seconds: float
    approved: bool

    def assert_allowed(self, latest_enabled_tools: set[str]) -> None:
        if self.tool_name not in self.turn_scope.allowed_tools:
            raise PermissionError(
                f"Tool {self.tool_name} was not advertised in this Turn scope."
            )
        if self.tool_name not in latest_enabled_tools:
            raise PermissionError(
                f"Tool {self.tool_name} was disabled after request preparation."
            )
