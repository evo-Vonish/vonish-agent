"""Contract tests for the durable Agent Runtime V2 seams."""

from __future__ import annotations

import asyncio
import os
import sys
from types import SimpleNamespace

import pytest

from agent.runtime_v2.compaction import build_compaction_plan
from agent.runtime_v2.contracts import ToolErrorCode, ToolExecutionStatus
from agent.runtime_v2.execution_providers import (
    CommandRequest,
    LocalSubprocessProvider,
)
from agent.runtime_v2.presentation import build_conversation_nodes
from agent.runtime_v2.projections import (
    ProjectionEvent,
    RuntimeStatusProjection,
    ToolGroupsProjection,
    registry as projection_registry,
)
from agent.runtime_v2.scheduler import BoundedToolScheduler
from agent.runtime_v2.scopes import ScopeLayer, build_scope_stack
from agent.runtime_v2.tool_pipeline import (
    ToolExecutionPipeline,
    get_tool_pipeline,
    normalize_tool_result,
)
from agent.tool_executor import ToolCallRequest, ToolCallResult, ToolExecutor
from agent.tool_registry import ToolDefinition, ToolRegistry


def request(tool_name: str, value: int, **arguments):
    return SimpleNamespace(tool_name=tool_name, value=value, arguments=arguments)


@pytest.mark.anyio
async def test_scheduler_preserves_order_and_honors_mutation_barrier() -> None:
    active_reads = 0
    max_active_reads = 0
    log: list[str] = []

    async def execute(item):
        nonlocal active_reads, max_active_reads
        if item.tool_name == "read_file":
            active_reads += 1
            max_active_reads = max(max_active_reads, active_reads)
            log.append(f"read-start-{item.value}")
            await asyncio.sleep(0.02)
            log.append(f"read-end-{item.value}")
            active_reads -= 1
        else:
            assert active_reads == 0
            log.append(f"write-{item.value}")
        return item.value

    results = await BoundedToolScheduler(max_parallel=2).run(
        [request("read_file", 1), request("read_file", 2), request("write_to_file", 3)],
        execute,
    )

    assert results == [1, 2, 3]
    assert max_active_reads == 2
    assert log.index("write-3") > log.index("read-end-1")
    assert log.index("write-3") > log.index("read-end-2")


@pytest.mark.anyio
async def test_scheduler_serializes_same_concurrency_key_and_drains_on_cancel() -> None:
    active = 0
    max_active = 0
    finalized = 0
    started = asyncio.Event()

    async def execute(item):
        nonlocal active, max_active, finalized
        active += 1
        max_active = max(max_active, active)
        started.set()
        try:
            await asyncio.sleep(10)
            return item.value
        finally:
            active -= 1
            finalized += 1

    task = asyncio.create_task(
        BoundedToolScheduler(max_parallel=4).run(
            [
                request("git_status", 1, workspace_id="same"),
                request("git_diff", 2, workspace_id="same"),
            ],
            execute,
        )
    )
    await started.wait()
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert max_active == 1
    assert active == 0
    assert finalized >= 1


@pytest.mark.anyio
async def test_local_process_timeout_terminates_child_tree(tmp_path) -> None:
    marker = tmp_path / "orphan-child.txt"
    child_code = (
        "import pathlib,time;"
        "time.sleep(2);"
        f"pathlib.Path({str(marker)!r}).write_text('orphan', encoding='utf-8')"
    )
    parent_code = (
        "import subprocess,sys,time;"
        "time.sleep(0.25);"
        f"subprocess.Popen([sys.executable, '-c', {child_code!r}]);"
        "time.sleep(30)"
    )

    result = await LocalSubprocessProvider().run(
        CommandRequest(
            argv=[sys.executable, "-c", parent_code],
            cwd=tmp_path,
            env=dict(os.environ),
            timeout_seconds=1,
        )
    )
    await asyncio.sleep(2.25)

    assert result.timed_out is True
    assert not marker.exists(), "child process escaped timeout tree cancellation"


class RecordingHook:
    def __init__(self, log: list[str]) -> None:
        self.log = log

    async def prepare(self, value):
        self.log.append("prepare")
        return value + 1

    async def authorize(self, value):
        self.log.append(f"authorize:{value}")

    async def guard(self, value):
        self.log.append(f"guard:{value}")

    async def around(self, value, invoke):
        self.log.append("around-in")
        result = await invoke(value)
        self.log.append("around-out")
        return result

    async def postprocess(self, value, result):
        self.log.append("postprocess")
        return result + 1

    async def on_error(self, value, error):
        self.log.append(f"error:{type(error).__name__}")

    async def finalize(self, value, result, error):
        self.log.append(f"finalize:{error is not None}")


@pytest.mark.anyio
async def test_pipeline_order_and_error_observation() -> None:
    log: list[str] = []
    pipeline = ToolExecutionPipeline([RecordingHook(log)])

    result = await pipeline.execute(1, lambda value: asyncio.sleep(0, result=value * 2))
    assert result == 5
    assert log == [
        "prepare",
        "authorize:2",
        "guard:2",
        "around-in",
        "around-out",
        "postprocess",
        "finalize:False",
    ]

    log.clear()

    async def fail(_value):
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        await pipeline.execute(1, fail)
    assert "error:RuntimeError" in log
    assert log[-1] == "finalize:True"


@pytest.mark.anyio
async def test_hot_replacement_keeps_captured_schema_and_handler(monkeypatch) -> None:
    name = "runtime_v2_hot_swap_test"
    registry = ToolRegistry()
    executor = ToolExecutor()
    pipeline = get_tool_pipeline()
    original_hooks = list(pipeline.hooks)
    prepare_entered = asyncio.Event()
    release_prepare = asyncio.Event()

    class BlockingPrepare:
        async def prepare(self, current):
            prepare_entered.set()
            await release_prepare.wait()
            return current

    old_definition = ToolDefinition(
        name=name,
        description="old",
        parameters={
            "type": "object",
            "properties": {"value": {"type": "integer"}},
            "required": ["value"],
        },
    )
    new_definition = ToolDefinition(
        name=name,
        description="new",
        parameters={
            "type": "object",
            "properties": {"value": {"type": "string"}},
            "required": ["value"],
        },
    )

    async def old_handler(value, **_runtime):
        return {"success": True, "handler": "old", "value": value}

    async def new_handler(value, **_runtime):
        return {"success": True, "handler": "new", "value": value}

    monkeypatch.setattr("api.prompt.get_enabled_tools", lambda: {name})
    registry.register(old_definition)
    executor.register_handler(name, old_handler)
    pipeline.hooks = [BlockingPrepare()]
    try:
        old_task = asyncio.create_task(
            executor.execute(
                ToolCallRequest(
                    tool_name=name,
                    arguments={"value": 7},
                    call_id="old-call",
                )
            )
        )
        await prepare_entered.wait()
        registry.register(new_definition)
        executor.register_handler(name, new_handler)
        release_prepare.set()

        old_result = await old_task
        pipeline.hooks = []
        new_result = await executor.execute(
            ToolCallRequest(
                tool_name=name,
                arguments={"value": "seven"},
                call_id="new-call",
            )
        )

        assert old_result.success is True
        assert old_result.result["handler"] == "old"
        assert old_result.result["value"] == 7
        assert new_result.success is True
        assert new_result.result["handler"] == "new"
        assert new_result.result["value"] == "seven"
    finally:
        pipeline.hooks = original_hooks
        executor.unregister_handler(name)
        registry.unregister(name)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "stage",
    ["prepare", "authorize", "guard", "around", "postprocess", "finalize"],
)
async def test_pipeline_stage_failure_is_a_normalized_tool_result(
    stage,
    monkeypatch,
) -> None:
    name = f"runtime_v2_pipeline_failure_{stage}"
    registry = ToolRegistry()
    executor = ToolExecutor()
    pipeline = get_tool_pipeline()
    original_hooks = list(pipeline.hooks)

    class ExplodingHook:
        async def _maybe(self, current_stage):
            if stage == current_stage:
                raise RuntimeError(f"{stage} exploded")

        async def prepare(self, current):
            await self._maybe("prepare")
            return current

        async def authorize(self, _current):
            await self._maybe("authorize")

        async def guard(self, _current):
            await self._maybe("guard")

        async def around(self, current, invoke):
            await self._maybe("around")
            return await invoke(current)

        async def postprocess(self, _current, result):
            await self._maybe("postprocess")
            return result

        async def on_error(self, _current, _error):
            return None

        async def finalize(self, _current, _result, _error):
            await self._maybe("finalize")

    async def handler(**_runtime):
        return {"success": True}

    monkeypatch.setattr("api.prompt.get_enabled_tools", lambda: {name})
    registry.register(
        ToolDefinition(
            name=name,
            description="pipeline failure test",
            parameters={"type": "object", "properties": {}},
        )
    )
    executor.register_handler(name, handler)
    pipeline.hooks = [ExplodingHook()]
    try:
        result = await executor.execute(
            ToolCallRequest(tool_name=name, arguments={}, call_id=f"{stage}-call")
        )
        assert result.success is False
        assert result.status == ToolExecutionStatus.FAILED.value
        assert result.error_code == ToolErrorCode.HANDLER.value
        assert result.metadata["pipeline_failure"] is True
        assert stage in str(result.error_message)
    finally:
        pipeline.hooks = original_hooks
        executor.unregister_handler(name)
        registry.unregister(name)


@pytest.mark.anyio
async def test_normalized_result_writer_can_roll_back_independently(monkeypatch) -> None:
    name = "runtime_v2_legacy_result_test"
    registry = ToolRegistry()
    executor = ToolExecutor()

    async def handler(**_runtime):
        return {"success": True, "value": 7}

    monkeypatch.setattr("api.prompt.get_enabled_tools", lambda: {name})
    monkeypatch.setattr(
        "agent.tool_executor.settings.runtime_v2_normalized_results_enabled",
        False,
    )
    registry.register(
        ToolDefinition(
            name=name,
            description="legacy result rollback test",
            parameters={"type": "object", "properties": {}},
        )
    )
    executor.register_handler(name, handler)
    try:
        result = await executor.execute(
            ToolCallRequest(tool_name=name, arguments={}, call_id="legacy-call")
        )
        assert result.success is True
        assert result.status == ""
        assert result.presentation == {}
        assert "runtime_v2" not in result.metadata
    finally:
        executor.unregister_handler(name)
        registry.unregister(name)


def test_unknown_outcome_is_not_collapsed_to_failure() -> None:
    normalized = normalize_tool_result(
        ToolCallResult(
            tool_name="write_to_file",
            call_id="call-1",
            success=False,
            result=None,
            execution_time_ms=3,
            error_message="Tool settlement was not observed; unknown outcome.",
        )
    )
    assert normalized.status == ToolExecutionStatus.UNKNOWN_OUTCOME
    assert normalized.error_code == ToolErrorCode.UNKNOWN_OUTCOME
    assert normalized.retryable is False


def test_legacy_windows_command_output_decodes_without_mojibake(monkeypatch) -> None:
    source = "中文命令输出"
    monkeypatch.setattr("agent.tool_executor.os.name", "nt")
    monkeypatch.setattr("agent.tool_executor.locale.getpreferredencoding", lambda _do_setlocale=False: "ascii")
    assert ToolExecutor._decode_process_bytes(source.encode("gb18030")) == source


def test_scope_overlays_can_only_narrow_root_capabilities() -> None:
    turn = build_scope_stack(
        profile_id="code",
        root_tools={"read_file", "edit_file"},
        workspace_id="workspace",
        permission_mode="full_access",
        directory_access_mode="request_external",
    )
    child = turn.derive(
        layer=ScopeLayer.INVOCATION,
        allow_tools={"read_file", "shell_command"},
    )
    assert child.allowed_tools == frozenset({"read_file"})
    with pytest.raises(PermissionError):
        turn.derive(layer=ScopeLayer.INVOCATION, policy={"tenant_root": "replaced"})


def test_projection_replay_and_unknown_node_fallback() -> None:
    events = [
        ProjectionEvent(1, "turn_started", "turn-1", None, 2, {"ordinal": 1}, "2026-01-01T00:00:00+00:00"),
        ProjectionEvent(2, "tool_batch_started", "turn-1", "step-1", 2, {"call_ids": ["a"], "tool_names": ["read_file"]}, "2026-01-01T00:00:01+00:00"),
        ProjectionEvent(3, "tool_batch_settled", "turn-1", "step-1", 2, {"call_count": 1, "call_ids": ["a"], "results": [{"call_id": "a", "status": "succeeded"}]}, "2026-01-01T00:00:02+00:00"),
        ProjectionEvent(4, "turn_ended", "turn-1", None, 2, {"status": "completed", "end_reason": "completed"}, "2026-01-01T00:00:03+00:00"),
    ]
    runtime = RuntimeStatusProjection()
    state = runtime.init()
    for event in events:
        state = runtime.apply(state, event)
    assert runtime.view(state)["status"] == "completed"

    tools = ToolGroupsProjection()
    tool_state = tools.init()
    for event in events:
        tool_state = tools.apply(tool_state, event)
    assert tools.view(tool_state)["groups"][0]["status"] == "completed"

    nodes = build_conversation_nodes(
        {
            "views": {
                "future.capability": {
                    "as_of_seq": 9,
                    "value": {"status": "running", "summary": "forward compatible"},
                }
            }
        }
    )
    assert nodes[0]["kind"] == "generic"
    assert nodes[0]["as_of_seq"] == 9

    full_state, full_view = projection_registry.fold(runtime, events)
    checkpoint_state, _ = projection_registry.fold(runtime, events[:2])
    tail_state, tail_view = projection_registry.fold(
        runtime,
        events[2:],
        initial=checkpoint_state,
    )
    assert tail_state == full_state
    assert tail_view == full_view


def test_compaction_keeps_native_tool_pairs_and_recent_turns() -> None:
    messages = [
        {"id": "u-old", "role": "user", "content": "old"},
        {
            "id": "a-tool",
            "role": "assistant",
            "content": None,
            "tool_calls": [{"id": "call-1", "function": {"name": "read_file"}}],
        },
        {"id": "t-tool", "role": "tool", "tool_call_id": "call-1", "name": "read_file", "content": "x" * 60000},
        {"id": "u-new", "role": "user", "content": "new"},
        {"id": "a-new", "role": "assistant", "content": "answer"},
    ]
    plan = build_compaction_plan(messages, token_before=230000, retain_user_turns=1)

    pair = plan.protected_pairs[0]
    assert pair["complete"] is True
    assert pair["protected"] is False
    assert plan.surface_bounds["protected_from_index"] == 3
    assert plan.plan["tool_result_reductions"][0]["message_id"] == "t-tool"
