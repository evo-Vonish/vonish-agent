"""Tests for visual_asset.generator.image_generate (GLM-Image text-to-image).

The HTTP boundary (httpx.Client) is faked so no network is touched. A real
tiny PNG is generated with Pillow so AssetStore.sniff_image sees true bytes.
"""

from __future__ import annotations

from io import BytesIO
from json import loads
from pathlib import Path
from unittest.mock import patch

import pytest

import visual_asset.generator as generator
from core.config import settings
from visual_asset import image_generate


# ── fakes ─────────────────────────────────────────────────────────────────────


def _png_bytes(size: tuple[int, int] = (64, 48), color: str = "red") -> bytes:
    from PIL import Image

    buf = BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


class _FakeResponse:
    def __init__(self, status_code: int = 200, json_data: dict | None = None, content: bytes = b""):
        self.status_code = status_code
        self._json = json_data
        self.content = content

    def json(self):
        if self._json is None:
            raise ValueError("no json body")
        return self._json

    def raise_for_status(self):
        if self.status_code >= 400:
            import httpx

            raise httpx.HTTPStatusError(
                f"HTTP {self.status_code}", request=None, response=None  # type: ignore[arg-type]
            )


class _FakeClient:
    """Stands in for httpx.Client; records calls, serves queued responses."""

    post_response: _FakeResponse = _FakeResponse()
    get_response: _FakeResponse = _FakeResponse()
    last_post: dict = {}

    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def post(self, url, json=None, **kwargs):
        type(self).last_post = {"url": url, "json": json}
        return type(self).post_response

    def get(self, url, **kwargs):
        return type(self).get_response


@pytest.fixture()
def glm_env(monkeypatch, tmp_path):
    """Configured key + faked httpx.Client. Yields (workspace, FakeClient)."""
    monkeypatch.setattr(settings, "glm_api_key", "test-key-123")
    monkeypatch.setattr(settings, "glm_api_base", "https://open.bigmodel.cn/api/paas/v4")
    _FakeClient.post_response = _FakeResponse(
        200, {"created": 1751700000, "data": [{"url": "https://cdn.example/img.png"}]}
    )
    _FakeClient.get_response = _FakeResponse(200, content=_png_bytes())
    _FakeClient.last_post = {}
    with patch("httpx.Client", _FakeClient):
        yield tmp_path, _FakeClient


# ── happy path ────────────────────────────────────────────────────────────────


def test_generate_success_stores_into_cas(glm_env):
    ws, fake = glm_env
    result = image_generate("一张深蓝色科技感海报，标题“VONISH”", workspace_root=ws)

    assert result["success"] is True
    assert result["path"].startswith("outputs/visual_assets/")
    assert result["mime_type"] == "image/png"
    assert (result["width"], result["height"]) == (64, 48)
    assert result["license_status"] == "cleared"
    assert result["deduped"] is False
    assert (ws / result["path"]).is_file()

    # request payload: model default + prompt, no size/quality unless given
    assert fake.last_post["url"].endswith("/images/generations")
    assert fake.last_post["json"]["model"] == "glm-image"
    assert "size" not in fake.last_post["json"]
    assert "quality" not in fake.last_post["json"]
    assert "watermark_enabled" not in fake.last_post["json"]

    # provenance sidecar rides along in the CAS
    sidecar = ws / "outputs/visual_assets" / f"{result['content_hash']}.meta.json"
    meta = loads(sidecar.read_text(encoding="utf-8"))
    assert meta["generated"] is True
    assert meta["model"] == "glm-image"
    assert meta["license_status"] == "cleared"


def test_generate_passes_explicit_params_through(glm_env):
    ws, fake = glm_env
    result = image_generate(
        "poster", workspace_root=ws, size="1568x1056", quality="standard",
        model="glm-image", watermark=False,
    )
    assert result["success"] is True
    sent = fake.last_post["json"]
    assert sent["size"] == "1568x1056"
    assert sent["quality"] == "standard"
    assert sent["watermark_enabled"] is False
    assert result["watermark"] is False


def test_generate_dedups_identical_bytes(glm_env):
    ws, _ = glm_env
    first = image_generate("同一张图", workspace_root=ws)
    second = image_generate("同一张图 v2", workspace_root=ws)
    assert first["success"] and second["success"]
    assert first["content_hash"] == second["content_hash"]
    assert second["deduped"] is True


# ── validation failures (no network needed) ───────────────────────────────────


def test_generate_requires_prompt(glm_env):
    ws, _ = glm_env
    assert image_generate("", workspace_root=ws)["success"] is False
    assert image_generate("   ", workspace_root=ws)["success"] is False


def test_generate_rejects_overlong_prompt(glm_env):
    ws, _ = glm_env
    result = image_generate("字" * 1001, workspace_root=ws)
    assert result["success"] is False
    assert "1000" in result["error"]


def test_generate_rejects_unknown_model(glm_env):
    ws, _ = glm_env
    result = image_generate("x", workspace_root=ws, model="dall-e-3")
    assert result["success"] is False
    assert "glm-image" in result["error"]


def test_generate_rejects_bad_sizes_for_glm_image(glm_env):
    ws, _ = glm_env
    # not WxH at all
    assert image_generate("x", workspace_root=ws, size="big")["success"] is False
    # below the 512 minimum
    assert image_generate("x", workspace_root=ws, size="480x512")["success"] is False
    # not a multiple of 32
    result = image_generate("x", workspace_root=ws, size="1000x1000")
    assert result["success"] is False
    assert "32" in result["error"]


def test_generate_rejects_bad_quality(glm_env):
    ws, _ = glm_env
    result = image_generate("x", workspace_root=ws, quality="ultra")
    assert result["success"] is False
    assert "quality" in result["error"]


def test_generate_without_key_fails_cleanly(glm_env, monkeypatch):
    ws, _ = glm_env
    monkeypatch.setattr(settings, "glm_api_key", "")
    result = image_generate("x", workspace_root=ws)
    assert result["success"] is False
    assert "GLM_API_KEY" in result["error"]


# ── API failure modes ─────────────────────────────────────────────────────────


def test_generate_surfaces_api_error_detail(glm_env):
    ws, fake = glm_env
    fake.post_response = _FakeResponse(
        401, {"error": {"code": "1002", "message": "Invalid API key"}}
    )
    result = image_generate("x", workspace_root=ws)
    assert result["success"] is False
    assert "1002" in result["error"]
    assert "Invalid API key" in result["error"]
    assert "GLM_API_KEY" in result["error"]  # 401 hint


def test_generate_content_filter_without_image(glm_env):
    ws, fake = glm_env
    fake.post_response = _FakeResponse(
        200, {"created": 1, "data": [], "content_filter": [{"role": "assistant", "level": 0}]}
    )
    result = image_generate("x", workspace_root=ws)
    assert result["success"] is False
    assert "content_filter" in result["error"]


def test_generate_download_size_cap(glm_env, monkeypatch):
    ws, fake = glm_env
    monkeypatch.setattr(generator, "_MAX_DOWNLOAD_BYTES", 10)
    result = image_generate("x", workspace_root=ws)
    assert result["success"] is False
    assert "too large" in result["error"]
    # nothing must have been written to the CAS
    cas = ws / "outputs/visual_assets"
    assert not cas.exists() or not any(cas.iterdir())


def test_generate_download_failure_is_reported(glm_env):
    ws, fake = glm_env
    fake.get_response = _FakeResponse(500)
    result = image_generate("x", workspace_root=ws)
    assert result["success"] is False
    assert "download" in result["error"].lower()


# ── wiring: registry + mode + prompt + executor stay in sync ─────────────────


def test_image_generate_is_fully_wired():
    from agent.mode_registry import MODES
    from agent.tool_executor import ToolExecutor
    from agent.tool_registry import ToolRegistry, register_default_tools
    from prompt.tool_prompt_registry import ToolPromptRegistry

    register_default_tools()
    assert ToolRegistry().get("image_generate") is not None
    assert "image_generate" in MODES["visual"].tools
    assert ToolExecutor()._get_default_handler("image_generate") is not None
    assert "image_generate" in ToolPromptRegistry.TOOL_PROMPTS
