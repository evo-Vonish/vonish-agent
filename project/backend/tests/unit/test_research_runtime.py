import pytest

from agent.tool_executor import ToolCallRequest, ToolExecutor
from agent.tool_registry import register_default_tools
from api.prompt import get_enabled_tools, set_tool_enabled
from tools.research_runtime_client import HollowSearchCoreClient


@pytest.mark.anyio
async def test_research_fetch_returns_reference_not_full_text(monkeypatch):
    async def fake_ready(self):
        return {"status": "ok", "engines": ["duckduckgo"]}

    async def fake_request(self, method, path, *, json_data=None, timeout=None):
        return {
            "pages": [
                {
                    "url": "https://example.com/a",
                    "title": "Example",
                    "text": "Long page body " * 200,
                    "status": "success",
                    "charCount": 3000,
                }
            ],
            "stats": {"total": 1, "succeeded": 1, "failed": 0},
        }

    monkeypatch.setattr(HollowSearchCoreClient, "ensure_ready", fake_ready)
    monkeypatch.setattr(HollowSearchCoreClient, "_request", fake_request)

    result = await HollowSearchCoreClient().fetch("https://example.com/a")

    assert result["success"] is True
    assert result["content_ref"].startswith("research_")
    assert "text" not in result
    assert len(result["summary"]) < 1000
    assert result["char_count"] == 3000


@pytest.mark.anyio
async def test_web_search_uses_hollow_search_client(monkeypatch):
    """web_search now calls the hollow-search-core client directly (no research_search alias)."""
    register_default_tools()

    async def fake_search(self, query, mode="overview", max_results=20, language=None, timeout_ms=None):
        return {
            "success": True,
            "query": query,
            "mode": mode,
            "results": [{"title": "Result", "url": "https://example.com", "snippet": "ok"}],
            "timing_ms": 1,
        }

    monkeypatch.setattr(HollowSearchCoreClient, "search", fake_search)

    result = await ToolExecutor().execute(
        ToolCallRequest(
            tool_name="web_search",
            arguments={"query": "example", "max_results": 1},
            call_id="call_ws",
        )
    )

    assert result.success is True
    assert result.result["results"][0]["title"] == "Result"


@pytest.mark.anyio
async def test_web_fetch_batch_uses_fetch_pages(monkeypatch):
    """web_fetch now batch-crawls multiple urls via fetch_pages."""
    register_default_tools()

    async def fake_ready(self):
        return {"status": "ok", "engines": ["duckduckgo"]}

    async def fake_request(self, method, path, *, json_data=None, timeout=None):
        urls = (json_data or {}).get("urls", [])
        return {
            "pages": [
                {"url": u, "title": "T", "text": "body " * 100, "status": "success", "charCount": 500}
                for u in urls
            ],
            "stats": {"total": len(urls), "succeeded": len(urls), "failed": 0},
        }

    monkeypatch.setattr(HollowSearchCoreClient, "ensure_ready", fake_ready)
    monkeypatch.setattr(HollowSearchCoreClient, "_request", fake_request)

    result = await ToolExecutor().execute(
        ToolCallRequest(
            tool_name="web_fetch",
            arguments={"urls": ["https://a.com", "https://b.com"]},
            call_id="call_wf",
        )
    )

    assert result.success is True
    assert result.result["succeeded"] == 2
    assert len(result.result["pages"]) == 2
    assert result.result["pages"][0]["content_ref"].startswith("research_")


def test_web_tools_consolidated_to_three():
    """The always-resident (no modes loaded) search surface stays consolidated to
    web_search / web_fetch. The low-level research_* tools are registered (the
    research mode manifest advertises them, so they must exist) but are gated
    behind load_mode('research') and never appear in the core schema."""
    import uuid

    register_default_tools()
    from agent.tool_registry import ToolRegistry
    from context.context_builder import fetch_enabled_tool_definitions

    names = set(ToolRegistry().list_all())
    assert {"web_search", "web_fetch", "deep_research"} <= names
    # manifest ⊆ registry: the research mode's low-level tools must be registered
    assert {"research_search", "research_fetch", "research_status"} <= names

    enabled = set(get_enabled_tools())
    assert {"web_search", "web_fetch", "deep_research"} <= enabled

    # …but the default exposed schema (fresh conversation, no modes) stays slim
    core = {d["name"] for d in fetch_enabled_tool_definitions(f"consolidated-{uuid.uuid4().hex}")}
    assert {"web_search", "web_fetch"} <= core
    assert "research_search" not in core
    assert "research_fetch" not in core
    assert "research_status" not in core
    assert "deep_research" not in core
