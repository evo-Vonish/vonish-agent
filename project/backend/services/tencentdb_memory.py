"""Pinned, defensive adapter for the TencentDB Agent Memory v3 APIs.

The upstream Python SDK is not currently published on PyPI, while the v3 HTTP
contract is part of the v2.0.0 release. VonishAgent keeps the wire adapter
behind an anti-corruption boundary instead of coupling model context assembly
to Tencent-specific types. The allowlists below intentionally mirror the
official v2.0.0 Python SDK surface: chat memory L0-L3, Skill, Metadata/ACL,
Loadout and Knowledge discovery/calls.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import httpx

from core.config import settings


_MAX_UPSTREAM_MESSAGE_CHARS = 8192


MEMORY_OPERATIONS: dict[str, str] = {
    "conversation.add": "/v3/conversation/add",
    "conversation.query": "/v3/conversation/query",
    "conversation.search": "/v3/conversation/search",
    "conversation.delete": "/v3/conversation/delete",
    "conversation.count": "/v3/conversation/count",
    "atomic.update": "/v3/atomic/update",
    "atomic.query": "/v3/atomic/query",
    "atomic.search": "/v3/atomic/search",
    "atomic.delete": "/v3/atomic/delete",
    "atomic.count": "/v3/atomic/count",
    "scenario.list": "/v3/scenario/ls",
    "scenario.read": "/v3/scenario/read",
    "scenario.write": "/v3/scenario/write",
    "scenario.delete": "/v3/scenario/rm",
    "scenario.count": "/v3/scenario/count",
    "core.read": "/v3/core/read",
    "core.write": "/v3/core/write",
    "core.count": "/v3/core/count",
}

SKILL_OPERATIONS: dict[str, str] = {
    "create": "/v3/skill/create",
    "update": "/v3/skill/update",
    "patch": "/v3/skill/patch",
    "delete": "/v3/skill/delete",
    "get": "/v3/skill/get",
    "list": "/v3/skill/list",
    "search": "/v3/skill/search",
    "versions": "/v3/skill/versions",
    "files.write": "/v3/skill/files/write",
    "files.remove": "/v3/skill/files/remove",
    "files.read": "/v3/skill/files/read",
    "listing": "/v3/skill/listing",
    "extract": "/v3/skill/extract",
    "conversation.add": "/v3/skill/conversation/add",
    "conversation.force_archive": "/v3/skill/conversation/force-archive",
}

# Management writes are never exposed to an ordinary model tool. They are
# still supported for the operator API/Memory Hub and contract testing.
METADATA_OPERATIONS: dict[str, str] = {
    "user.create": "/v3/meta/user/create",
    "user.get": "/v3/meta/user/get",
    "user.delete": "/v3/meta/user/delete",
    "user.list": "/v3/meta/user/list",
    "user_key.create": "/v3/meta/user-key/create",
    "user_key.get": "/v3/meta/user-key/get",
    "user_key.list": "/v3/meta/user-key/list",
    "user_key.revoke": "/v3/meta/user-key/revoke",
    "user_key.update": "/v3/meta/user-key/update",
    "team.create": "/v3/meta/team/create",
    "team.get": "/v3/meta/team/get",
    "team.list": "/v3/meta/team/list",
    "team.update": "/v3/meta/team/update",
    "team.delete": "/v3/meta/team/delete",
    "team_member.add": "/v3/meta/team-member/add",
    "team_member.get": "/v3/meta/team-member/get",
    "team_member.list": "/v3/meta/team-member/list",
    "team_member.remove": "/v3/meta/team-member/remove",
    "agent.create": "/v3/meta/agent/create",
    "agent.get": "/v3/meta/agent/get",
    "agent.list": "/v3/meta/agent/list",
    "agent.update": "/v3/meta/agent/update",
    "agent.delete": "/v3/meta/agent/delete",
    "agent.archive": "/v3/meta/agent/archive",
    "task.create": "/v3/meta/task/create",
    "task.get": "/v3/meta/task/get",
    "task.list": "/v3/meta/task/list",
    "task.update": "/v3/meta/task/update",
    "task.delete": "/v3/meta/task/delete",
    "task.archive": "/v3/meta/task/archive",
    "task_agent.link": "/v3/meta/task-agent/link",
    "task_agent.list": "/v3/meta/task-agent/list",
    "task_agent.unlink": "/v3/meta/task-agent/unlink",
    "participation_log.append": "/v3/meta/participation-log/append",
    "participation_log.list": "/v3/meta/participation-log/list",
    "asset.create": "/v3/meta/asset/create",
    "asset.get": "/v3/meta/asset/get",
    "asset.list": "/v3/meta/asset/list",
    "asset.list_accessible": "/v3/meta/asset/list-accessible",
    "asset.update": "/v3/meta/asset/update",
    "asset.delete": "/v3/meta/asset/delete",
    "asset.touch_usage": "/v3/meta/asset/touch-usage",
    "loadout.set": "/v3/meta/agent-fixed-asset/set",
    "loadout.list": "/v3/meta/agent-fixed-asset/list",
    "loadout.list_detail": "/v3/meta/agent-fixed-asset/list-with-detail",
    "loadout.summary": "/v3/meta/agent-fixed-asset/summary-by-agents",
    "acl.grant": "/v3/meta/acl/grant",
    "acl.list": "/v3/meta/acl/list",
    "acl.check": "/v3/meta/acl/check",
    "acl.revoke": "/v3/meta/acl/revoke",
    "auth.verify": "/v3/meta/auth/verify",
    "quota.get": "/v3/meta/instance-quota/get",
    "config.get": "/v3/meta/config/user/get",
    "config.set": "/v3/meta/config/user/set",
    "knowledge.create": "/v3/knowledge/create",
    "knowledge.get": "/v3/knowledge/get",
    "knowledge.list": "/v3/knowledge/list",
    "knowledge.update": "/v3/knowledge/update",
    "knowledge.delete": "/v3/knowledge/delete",
}

KNOWLEDGE_MANAGEMENT_OPERATIONS: dict[str, str] = {
    "wiki.create": "/v3/wiki/create",
    "wiki.list": "/v3/wiki/list",
    "wiki.get": "/v3/wiki/get",
    "wiki.update": "/v3/wiki/update-meta",
    "wiki.delete": "/v3/wiki/delete",
    "wiki.ingest": "/v3/wiki/ingest",
    "wiki.raw.list": "/v3/wiki/raw/ls",
    "wiki.raw.read": "/v3/wiki/raw/read",
    "wiki.raw.write": "/v3/wiki/raw/write",
    "wiki.raw.delete": "/v3/wiki/raw/rm",
    "wiki.page.list": "/v3/wiki/page/ls",
    "wiki.page.read": "/v3/wiki/page/read",
    "wiki.page.write": "/v3/wiki/page/write",
    "wiki.page.delete": "/v3/wiki/page/rm",
    "wiki.graph": "/v3/wiki/graph",
    "wiki.search": "/v3/wiki/search",
    "code_graph.create": "/v3/code-graph/create",
    "code_graph.list": "/v3/code-graph/list",
    "code_graph.get": "/v3/code-graph/get",
    "code_graph.update": "/v3/code-graph/update-meta",
    "code_graph.delete": "/v3/code-graph/delete",
    "code_graph.sync": "/v3/code-graph/sync",
}

KNOWLEDGE_READ_TOOLS = frozenset(
    {
        "get_info", "search", "list_pages", "read_page", "get_graph",
        "list_raw", "read_raw", "explore", "callers", "callees",
        "impact", "node", "status", "files",
    }
)


class TencentMemoryError(RuntimeError):
    """A transport or protocol failure from TencentDB Agent Memory."""

    def __init__(self, message: str, *, code: int | None = None, request_id: str = "") -> None:
        super().__init__(message)
        self.code = code
        self.request_id = request_id


@dataclass(frozen=True)
class TencentRecallResult:
    """Normalized subset of the upstream L1/L3 recall response."""

    atomic_items: list[dict[str, Any]] = field(default_factory=list)
    core: dict[str, Any] | None = None
    partial_errors: tuple[str, ...] = ()


def _utf16_units(value: str) -> int:
    """Return JavaScript/Zod string length (UTF-16 code units)."""

    return len(value.encode("utf-16-le", errors="surrogatepass")) // 2


def _slice_utf16(value: str, budget: int, *, from_end: bool = False) -> str:
    low, high = 0, len(value)
    while low < high:
        middle = (low + high + 1) // 2
        candidate = value[-middle:] if from_end else value[:middle]
        if _utf16_units(candidate) <= budget:
            low = middle
        else:
            high = middle - 1
    return value[-low:] if from_end and low else value[:low]


def _trim_upstream_message(value: str) -> str:
    """Fit one L0 message into upstream's 8,192 UTF-16-unit limit."""

    text = str(value or "").strip()
    if _utf16_units(text) <= _MAX_UPSTREAM_MESSAGE_CHARS:
        return text
    marker = "\n\n[... VonishAgent truncated this mirror ...]\n\n"
    head_budget = 6000
    tail_budget = _MAX_UPSTREAM_MESSAGE_CHARS - head_budget - _utf16_units(marker)
    head = _slice_utf16(text, head_budget)
    tail = _slice_utf16(text, tail_budget, from_end=True)
    return f"{head}{marker}{tail}"


class TencentDBMemoryClient:
    """Async client for the complete stable v3 MemoryCore API surface."""

    def __init__(
        self,
        *,
        endpoint: str,
        api_key: str,
        service_id: str,
        team_id: str,
        agent_id: str,
        timeout: float,
        user_key: str = "",
        include_core: bool = True,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.endpoint = endpoint.rstrip("/")
        self.api_key = api_key
        self.service_id = service_id
        self.team_id = team_id
        self.agent_id = agent_id
        self.timeout = timeout
        self.user_key = user_key
        self.include_core = include_core
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout),
            follow_redirects=False,
        )

    @property
    def _headers(self) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "x-tdai-service-id": self.service_id,
            "Content-Type": "application/json",
            "User-Agent": "VonishAgent/tencentdb-memory-v3",
        }
        if self.user_key:
            headers["x-tdai-user-key"] = self.user_key
        return headers

    def _isolation(
        self,
        user_id: str,
        *,
        task_id: str | None = None,
    ) -> dict[str, str]:
        body = {
            "team_id": self.team_id,
            "agent_id": self.agent_id,
            "user_id": user_id,
        }
        if task_id:
            body["task_id"] = task_id
        return body

    async def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        try:
            response = await self._client.post(
                f"{self.endpoint}{path}",
                json=body,
                headers=self._headers,
                timeout=self.timeout,
            )
        except httpx.HTTPError as exc:
            raise TencentMemoryError(
                f"TencentDB memory request failed: {type(exc).__name__}"
            ) from exc

        request_id = (
            response.headers.get("x-qcloud-transaction-id")
            or response.headers.get("x-trace-id", "")
        )
        try:
            envelope = response.json()
        except ValueError as exc:
            raise TencentMemoryError(
                f"TencentDB memory returned non-JSON HTTP {response.status_code}",
                code=response.status_code,
                request_id=request_id,
            ) from exc

        if not isinstance(envelope, dict):
            raise TencentMemoryError("TencentDB memory response is not an object")

        code = envelope.get("code")
        request_id = str(envelope.get("request_id") or request_id)
        if response.is_error or code != 0:
            effective_code = code if isinstance(code, int) and code else response.status_code
            message = str(envelope.get("message") or f"HTTP {response.status_code}")
            raise TencentMemoryError(message, code=effective_code, request_id=request_id)

        data = envelope.get("data") or {}
        if not isinstance(data, dict):
            raise TencentMemoryError(
                "TencentDB memory response data is not an object",
                request_id=request_id,
            )
        return data

    async def health(self) -> dict[str, Any]:
        """Read the unauthenticated upstream health probe without redirects."""

        try:
            response = await self._client.get(
                f"{self.endpoint}/health",
                headers={"User-Agent": "VonishAgent/tencentdb-memory-v3"},
                timeout=self.timeout,
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise TencentMemoryError(
                f"TencentDB memory health failed: {type(exc).__name__}"
            ) from exc
        if not isinstance(payload, dict):
            raise TencentMemoryError("TencentDB memory health is not an object")
        return payload

    async def memory_operation(
        self,
        operation: str,
        *,
        user_id: str,
        payload: dict[str, Any] | None = None,
        task_id: str | None = None,
    ) -> dict[str, Any]:
        """Call one allowlisted L0-L3 operation with server-owned isolation."""

        path = MEMORY_OPERATIONS.get(operation)
        if not path:
            raise ValueError(f"Unsupported memory operation: {operation}")
        body = dict(payload or {})
        for key in ("team_id", "agent_id", "user_id", "task_id"):
            body.pop(key, None)
        return await self._post(
            path,
            {**self._isolation(user_id, task_id=task_id), **body},
        )

    async def skill_operation(
        self,
        operation: str,
        *,
        user_id: str,
        payload: dict[str, Any] | None = None,
        task_id: str | None = None,
    ) -> dict[str, Any]:
        """Call one allowlisted Skill endpoint with server-owned isolation."""

        path = SKILL_OPERATIONS.get(operation)
        if not path:
            raise ValueError(f"Unsupported skill operation: {operation}")
        body = dict(payload or {})
        for key in ("team_id", "agent_id", "user_id", "task_id", "space_id"):
            body.pop(key, None)
        return await self._post(
            path,
            {
                **self._isolation(user_id, task_id=task_id),
                "space_id": self.service_id,
                **body,
            },
        )

    async def metadata_operation(
        self,
        operation: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Call an allowlisted operator/control-plane endpoint.

        Callers must enforce operator authorization. This method deliberately
        does not invent or overwrite entity ids because the management plane
        legitimately manages users, teams and agents other than the caller.
        """

        path = METADATA_OPERATIONS.get(operation)
        if not path:
            raise ValueError(f"Unsupported metadata operation: {operation}")
        return await self._post(path, dict(payload or {}))

    async def capture_turn(
        self,
        *,
        user_id: str,
        session_id: str,
        user_text: str,
        assistant_text: str,
        task_id: str | None = None,
    ) -> dict[str, Any]:
        """Mirror one completed turn into upstream L0.

        This is intentionally a mirror. VonishAgent's Message table remains the
        replayable source, because the upstream API generates its own message ids
        and does not provide an idempotency key.
        """

        # Upstream's z.iso.datetime() contract accepts the canonical UTC form.
        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        messages: list[dict[str, str]] = []
        clean_user = _trim_upstream_message(user_text)
        clean_assistant = _trim_upstream_message(assistant_text)
        if clean_user:
            messages.append({"role": "user", "content": clean_user, "timestamp": now})
        if clean_assistant:
            messages.append({"role": "assistant", "content": clean_assistant, "timestamp": now})
        if not messages:
            return {"accepted_ids": [], "total_count": 0}

        return await self._post(
            MEMORY_OPERATIONS["conversation.add"],
            {
                **self._isolation(user_id, task_id=task_id),
                "session_id": session_id,
                "messages": messages,
            },
        )

    async def recall(
        self,
        *,
        user_id: str,
        query: str,
        limit: int,
        task_id: str | None = None,
    ) -> TencentRecallResult:
        """Recall cross-session L1 items and the L3 Core/Persona concurrently."""

        base = self._isolation(user_id, task_id=task_id)
        calls: list[Any] = []
        atomic_index: int | None = None
        normalized_query = query.strip()[:2048]
        if normalized_query:
            atomic_index = len(calls)
            calls.append(
                self._post(
                    "/v3/atomic/search",
                    {
                        **base,
                        "query": normalized_query,
                        "limit": max(1, min(limit, 100)),
                    },
                )
            )

        core_index: int | None = None
        if self.include_core:
            core_index = len(calls)
            calls.append(self._post("/v3/core/read", base))

        if not calls:
            return TencentRecallResult()

        results = await asyncio.gather(*calls, return_exceptions=True)
        errors: list[str] = []

        atomic_items: list[dict[str, Any]] = []
        if atomic_index is not None:
            atomic_result = results[atomic_index]
            if isinstance(atomic_result, Exception):
                errors.append(f"atomic:{type(atomic_result).__name__}")
            else:
                raw_items = atomic_result.get("items")
                if isinstance(raw_items, list):
                    atomic_items = [item for item in raw_items if isinstance(item, dict)]

        core: dict[str, Any] | None = None
        if core_index is not None:
            core_result = results[core_index]
            if isinstance(core_result, Exception):
                # A new memory space commonly has no L3 file yet. Keep L1 usable.
                errors.append(f"core:{type(core_result).__name__}")
            elif isinstance(core_result, dict) and core_result.get("content"):
                core = core_result

        if not atomic_items and core is None and errors:
            first_error = next((item for item in results if isinstance(item, Exception)), None)
            if isinstance(first_error, TencentMemoryError):
                raise first_error
            raise TencentMemoryError("TencentDB memory recall failed")

        return TencentRecallResult(
            atomic_items=atomic_items,
            core=core,
            partial_errors=tuple(errors),
        )

    async def delete_conversation(self, *, user_id: str, session_id: str) -> int:
        """Delete upstream L0 rows for a session.

        Upstream v2.0.0 does not cascade this operation into L1/L2/L3. Callers
        must not present this as a complete derived-memory purge.
        """

        data = await self._post(
            "/v3/conversation/delete",
            {**self._isolation(user_id), "session_id": session_id},
        )
        return int(data.get("deleted_count") or 0)

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()


class TencentKnowledgeClient:
    """Client for MemoryKnowledge Wiki/CodeGraph and read-only Agent tools."""

    def __init__(
        self,
        *,
        endpoint: str,
        api_key: str,
        service_id: str,
        timeout: float,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.endpoint = endpoint.rstrip("/")
        self.api_key = api_key
        self.service_id = service_id
        self.timeout = timeout
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout), follow_redirects=False
        )

    @property
    def _headers(self) -> dict[str, str]:
        headers = {
            "x-tdai-service-id": self.service_id,
            "Content-Type": "application/json",
            "User-Agent": "VonishAgent/tencentdb-knowledge-v3",
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    async def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            response = await self._client.post(
                f"{self.endpoint}{path}",
                json=payload,
                headers=self._headers,
                timeout=self.timeout,
            )
            envelope = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise TencentMemoryError(
                f"TencentDB knowledge request failed: {type(exc).__name__}"
            ) from exc
        if not isinstance(envelope, dict):
            raise TencentMemoryError("TencentDB knowledge response is not an object")
        code = envelope.get("code")
        if response.is_error or code != 0:
            raise TencentMemoryError(
                str(envelope.get("message") or f"HTTP {response.status_code}"),
                code=code if isinstance(code, int) else response.status_code,
            )
        data = envelope.get("data") or {}
        if not isinstance(data, dict):
            raise TencentMemoryError("TencentDB knowledge response data is not an object")
        return data

    async def health(self) -> dict[str, Any]:
        try:
            response = await self._client.get(
                f"{self.endpoint}/health", timeout=self.timeout
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise TencentMemoryError(
                f"TencentDB knowledge health failed: {type(exc).__name__}"
            ) from exc
        if not isinstance(payload, dict):
            raise TencentMemoryError("TencentDB knowledge health is not an object")
        return payload

    async def tools_list(self, knowledge_id: str) -> dict[str, Any]:
        return await self._post("/v3/tools/list", {"knowledge_id": knowledge_id})

    async def tools_call(
        self,
        knowledge_id: str,
        tool_name: str,
        params: dict[str, Any],
    ) -> dict[str, Any]:
        if tool_name not in KNOWLEDGE_READ_TOOLS:
            raise ValueError(f"Unsupported read-only knowledge tool: {tool_name}")
        return await self._post(
            "/v3/tools/call",
            {"knowledge_id": knowledge_id, "tool_name": tool_name, "params": params},
        )

    async def management_operation(
        self,
        operation: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        path = KNOWLEDGE_MANAGEMENT_OPERATIONS.get(operation)
        if not path:
            raise ValueError(f"Unsupported knowledge operation: {operation}")
        return await self._post(path, dict(payload or {}))

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()


_client: TencentDBMemoryClient | None = None
_knowledge_client: TencentKnowledgeClient | None = None


def get_tencentdb_memory_client() -> TencentDBMemoryClient:
    """Return the process client created from validated application settings."""

    global _client
    if _client is None:
        _client = TencentDBMemoryClient(
            endpoint=settings.tencentdb_memory_endpoint,
            api_key=settings.tencentdb_memory_api_key,
            service_id=settings.tencentdb_memory_service_id,
            team_id=settings.tencentdb_memory_team_id,
            agent_id=settings.tencentdb_memory_agent_id,
            timeout=settings.tencentdb_memory_timeout,
            user_key=settings.tencentdb_memory_control_user_key,
            include_core=settings.tencentdb_memory_include_core,
        )
    return _client


def get_tencentdb_knowledge_client() -> TencentKnowledgeClient:
    global _knowledge_client
    if _knowledge_client is None:
        _knowledge_client = TencentKnowledgeClient(
            endpoint=settings.tencentdb_memory_knowledge_endpoint,
            api_key=settings.tencentdb_memory_api_key,
            service_id=settings.tencentdb_memory_service_id,
            timeout=settings.tencentdb_memory_timeout,
        )
    return _knowledge_client


async def shutdown_tencentdb_memory_client() -> None:
    global _client, _knowledge_client
    if _client is not None:
        await _client.close()
        _client = None
    if _knowledge_client is not None:
        await _knowledge_client.close()
        _knowledge_client = None
