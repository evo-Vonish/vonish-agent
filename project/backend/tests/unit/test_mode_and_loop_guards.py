"""Tests for the mode-system / agent-loop hardening fixes:

- FIX 1: load_mode must refresh the effective tool schema (helper level)
- FIX 3: MODES manifest ⊆ ToolRegistry invariant
- FIX 4: duplicate identical-call guard (skip on 3rd identical, reset on change)
- FIX 7: _extract_tool_error aggregates nested pages[].error + guidance
- FIX 8: set_todo_list mode defaults to 'update'; update inserts unknown ids
- FIX 12: loaded modes persist across a simulated restart
"""
import uuid

import pytest

from agent.agent_loop import AgentContext, AgentLoop
from agent.tool_executor import ToolCallResult, ToolExecutor
from agent.tool_registry import ToolRegistry, register_default_tools, validate_mode_manifest
from core.config import settings


# ── FIX 3: manifest invariant ─────────────────────────────────────────────────


def test_mode_manifest_tools_all_registered() -> None:
    register_default_tools()
    assert validate_mode_manifest() == []


def test_mode_manifest_tools_all_resolve_to_executor_handlers() -> None:
    """Every tool advertised in a MODES manifest must have a ToolExecutor handler —
    otherwise every call fails with 'registered but no handler available'
    (the research_search/research_fetch/research_status regression)."""
    register_default_tools()
    from agent.mode_registry import MODES

    executor = ToolExecutor()
    unhandled = sorted(
        tool
        for mode in MODES.values()
        for tool in mode.tools
        if executor._get_default_handler(tool) is None and tool not in executor._handlers
    )
    assert unhandled == []


# ── FIX 1: schema refresh after load_mode (helper level) ─────────────────────


def test_composer_capability_card_does_not_preload_mode(tmp_path, monkeypatch) -> None:
    """Selecting a composer card only emits a tail hint; load_mode owns state."""
    monkeypatch.setattr(settings, "workspace_root", str(tmp_path))
    from agent.mode_registry import clear_modes, get_loaded_modes
    from api.chat import _format_modes

    conversation_id = f"capability-card-{uuid.uuid4().hex}"
    clear_modes(conversation_id)
    before = get_loaded_modes(conversation_id)
    note = _format_modes(["research", "deck", "unknown"])
    after = get_loaded_modes(conversation_id)

    assert before == after == set()
    assert "load_mode" in note
    assert "research" in note and "deck" in note
    assert "unknown" not in note


def test_load_mode_unlocks_mode_tools_in_schema(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "workspace_root", str(tmp_path))
    register_default_tools()
    from agent.mode_registry import load_modes
    from context.context_builder import fetch_enabled_tool_definitions

    conversation_id = f"modeconv-{uuid.uuid4().hex}"
    before = {d["name"] for d in fetch_enabled_tool_definitions(conversation_id)}
    assert "generate_document" not in before
    assert "research_search" not in before
    assert "web_search" in before  # core tools always exposed

    load_modes(conversation_id, ["doc", "research"])
    after = {d["name"] for d in fetch_enabled_tool_definitions(conversation_id)}
    assert {"generate_document", "list_document_options"} <= after
    assert {"research_search", "research_fetch", "research_status"} <= after


def test_refresh_context_after_mode_load_updates_tools_in_place(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "workspace_root", str(tmp_path))
    register_default_tools()
    from agent.mode_registry import load_modes

    conversation_id = f"modeconv-{uuid.uuid4().hex}"
    loop = AgentLoop()
    suffix = "\n## Workspace status\n(stub suffix)"
    context = AgentContext(
        messages=[],
        system_prompt="old base" + suffix,
        tools=[],
        conversation_id=conversation_id,
        prompt_suffix=suffix,
    )

    load_modes(conversation_id, ["deck"])
    loop._refresh_context_after_mode_load(conversation_id, context)

    names = {t.name for t in context.tools}
    assert "generate_presentation" in names
    assert "patch_presentation" in names
    # base prompt was rebuilt; the non-mode-dependent suffix is preserved verbatim
    assert context.system_prompt.endswith(suffix)
    assert context.system_prompt != "old base" + suffix
    # accumulated messages untouched
    assert context.messages == []


def test_refresh_context_is_noop_for_system_prompt_override_path() -> None:
    loop = AgentLoop()
    context = AgentContext(
        messages=[],
        system_prompt="custom override",
        tools=[],
        conversation_id=f"override-{uuid.uuid4().hex}",
        prompt_suffix=None,
    )
    loop._refresh_context_after_mode_load(context.conversation_id, context)
    assert context.system_prompt == "custom override"
    assert context.tools == []


# ── FIX 4: duplicate identical-call guard ─────────────────────────────────────


def _result(tool_name: str, args: dict, payload: dict) -> ToolCallResult:
    return ToolCallResult(
        tool_name=tool_name,
        call_id=f"c_{uuid.uuid4().hex[:6]}",
        success=True,
        result=payload,
        execution_time_ms=0.0,
        arguments=args,
    )


def test_dup_guard_skips_third_identical_call_and_lists_tools() -> None:
    loop = AgentLoop()
    conversation_id = f"dup-{uuid.uuid4().hex}"
    # description/timeout are universal meta-params and must not defeat the guard
    args_a = {"query": "x", "description": "第一次"}
    args_b = {"query": "x", "description": "第二次"}

    loop._record_dup_result(conversation_id, _result("web_search", args_a, {"n": 1}))
    assert loop._dup_skip_reason(conversation_id, "web_search", args_b, ["web_search"]) is None

    loop._record_dup_result(conversation_id, _result("web_search", args_b, {"n": 1}))
    reason = loop._dup_skip_reason(
        conversation_id, "web_search", {"query": "x"}, ["web_search", "load_mode"]
    )
    assert reason is not None
    assert "web_search" in reason
    assert "load_mode" in reason  # the actual callable-tool list is included


def test_dup_guard_resets_when_result_changes() -> None:
    loop = AgentLoop()
    conversation_id = f"dup-{uuid.uuid4().hex}"
    args = {"session_id": "s1"}

    loop._record_dup_result(conversation_id, _result("browser_snapshot", args, {"state": 1}))
    loop._record_dup_result(conversation_id, _result("browser_snapshot", args, {"state": 1}))
    assert loop._dup_skip_reason(conversation_id, "browser_snapshot", args, []) is not None

    # legitimate polling: the result changed → counter resets, call allowed again
    loop._record_dup_result(conversation_id, _result("browser_snapshot", args, {"state": 2}))
    assert loop._dup_skip_reason(conversation_id, "browser_snapshot", args, []) is None


def test_dup_guard_resets_after_skip_so_next_call_executes() -> None:
    """A skip must RESET the key's counter: skipped calls never execute, so without
    the reset the key would be permanently blocked (breaking read-after-edit
    verification and polling). At most every 3rd identical call is skipped."""
    loop = AgentLoop()
    conversation_id = f"dup-{uuid.uuid4().hex}"
    args = {"path": "a.txt"}

    loop._record_dup_result(conversation_id, _result("file_read", args, {"n": 1}))
    loop._record_dup_result(conversation_id, _result("file_read", args, {"n": 1}))
    # 3rd identical call → skipped once...
    assert loop._dup_skip_reason(conversation_id, "file_read", args, []) is not None
    # ...and the very next identical call executes again (no permanent dead-end)
    assert loop._dup_skip_reason(conversation_id, "file_read", args, []) is None

    # if it keeps returning the identical result, the guard re-arms after two more
    loop._record_dup_result(conversation_id, _result("file_read", args, {"n": 1}))
    assert loop._dup_skip_reason(conversation_id, "file_read", args, []) is None
    loop._record_dup_result(conversation_id, _result("file_read", args, {"n": 1}))
    assert loop._dup_skip_reason(conversation_id, "file_read", args, []) is not None


def test_dup_guard_different_args_are_independent() -> None:
    loop = AgentLoop()
    conversation_id = f"dup-{uuid.uuid4().hex}"
    for _ in range(2):
        loop._record_dup_result(conversation_id, _result("web_search", {"query": "a"}, {"r": 1}))
    assert loop._dup_skip_reason(conversation_id, "web_search", {"query": "b"}, []) is None


# ── Native meta-params: timeout/description must reach handlers that declare them ──


def test_native_timeout_and_description_tools_recorded() -> None:
    register_default_tools()
    from agent.tool_registry import NATIVE_DESCRIPTION_TOOLS, NATIVE_TIMEOUT_TOOLS

    # shell tools drive the inner process kill with their own timeout param
    assert {"shell_command", "powershell", "cmd"} <= NATIVE_TIMEOUT_TOOLS
    # interaction cards / artifact envelope carry a functional description param
    assert {"ask_user_question", "request_approval", "open_artifact"} <= NATIVE_DESCRIPTION_TOOLS
    # plain tools must NOT be flagged — their timeout/description are pure meta-params
    assert "file_read" not in NATIVE_TIMEOUT_TOOLS
    assert "file_read" not in NATIVE_DESCRIPTION_TOOLS


# ── FIX 7: nested batch error extraction ─────────────────────────────────────


def test_extract_tool_error_aggregates_page_errors_and_guidance() -> None:
    error = ToolExecutor._extract_tool_error(
        {
            "success": False,
            "pages": [
                {"url": "https://a.example", "error": "HTTP 403"},
                {"url": "https://b.example", "error": "timeout"},
                {"url": "https://ok.example", "text": "fine"},
            ],
            "guidance": "Try web_scrape with stealth=true.",
        }
    )
    assert error is not None
    assert "https://a.example: HTTP 403" in error
    assert "https://b.example: timeout" in error
    assert "Try web_scrape" in error
    assert len(error) <= 2000


def test_extract_tool_error_falls_back_to_guidance() -> None:
    assert (
        ToolExecutor._extract_tool_error({"success": False, "guidance": "use another source"})
        == "use another source"
    )


def test_extract_tool_error_flat_keys_still_win() -> None:
    assert (
        ToolExecutor._extract_tool_error(
            {"success": False, "error": "boom", "pages": [{"url": "u", "error": "x"}]}
        )
        == "boom"
    )


# ── FIX 8: set_todo_list mode default + insert semantics ─────────────────────


def test_set_todo_list_schema_mode_defaults_to_update() -> None:
    register_default_tools()
    validation = ToolRegistry().validate_call(
        "set_todo_list",
        {"items": [{"id": "t1", "title": "A", "status": "todo"}]},
    )
    assert validation.valid
    assert validation.normalized_arguments["mode"] == "update"


@pytest.mark.anyio
async def test_set_todo_list_update_inserts_and_first_write_replaces(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "workspace_root", str(tmp_path))
    from agent.interaction_tools import handle_set_todo_list

    conversation_id = f"todo-{uuid.uuid4().hex}"
    # no list yet + items + default mode → behaves like a first replace
    first = await handle_set_todo_list(
        conversation_id=conversation_id,
        items=[{"id": "t1", "title": "A", "status": "todo"}],
    )
    assert first["success"] is True
    assert first["count"] == 1

    # update with an unknown id must insert, keeping existing items
    second = await handle_set_todo_list(
        mode="update",
        conversation_id=conversation_id,
        items=[{"id": "t2", "title": "B", "status": "doing"}],
    )
    assert second["success"] is True
    assert {item["id"] for item in second["items"]} == {"t1", "t2"}


@pytest.mark.anyio
async def test_set_todo_list_update_never_keyerrors_on_idless_items(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "workspace_root", str(tmp_path))
    from agent.interaction_tools import handle_set_todo_list

    conversation_id = f"todo-{uuid.uuid4().hex}"
    first = await handle_set_todo_list(
        conversation_id=conversation_id,
        items=[{"id": "t1", "title": "A", "status": "todo"}],
    )
    assert first["success"] is True

    # an id-less item must be appended with a generated id, never raise KeyError
    second = await handle_set_todo_list(
        mode="update",
        conversation_id=conversation_id,
        items=[{"title": "无 id 的任务", "status": "todo"}],
    )
    assert second["success"] is True
    assert second["count"] == 2
    ids = {item["id"] for item in second["items"]}
    assert "t1" in ids
    assert any(i != "t1" and i for i in ids)
    titles = {item["title"] for item in second["items"]}
    assert "无 id 的任务" in titles


# ── FIX 12: loaded modes survive a restart ────────────────────────────────────


def test_loaded_modes_persist_across_restart(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "workspace_root", str(tmp_path))
    import agent.mode_registry as mode_registry

    conversation_id = f"persist-{uuid.uuid4().hex}"
    mode_registry.load_modes(conversation_id, ["git"])
    assert (tmp_path / conversation_id / ".agent" / "loaded_modes.json").exists()

    # simulate a backend restart: drop the in-memory cache
    mode_registry._loaded_modes.pop(conversation_id, None)
    mode_registry._hydrated.discard(conversation_id)

    assert "git" in mode_registry.get_loaded_modes(conversation_id)


def test_clear_modes_drops_memory_and_sidecar(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "workspace_root", str(tmp_path))
    import agent.mode_registry as mode_registry

    conversation_id = f"clear-{uuid.uuid4().hex}"
    mode_registry.load_modes(conversation_id, ["git"])
    sidecar = tmp_path / conversation_id / ".agent" / "loaded_modes.json"
    assert sidecar.exists()

    mode_registry.clear_modes(conversation_id)
    assert not sidecar.exists()
    assert conversation_id not in mode_registry._loaded_modes
    assert conversation_id not in mode_registry._hydrated
    assert mode_registry.get_loaded_modes(conversation_id) == set()
