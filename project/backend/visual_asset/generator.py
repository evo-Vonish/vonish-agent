"""GLM-Image text-to-image generation (图像生成) for the Visual Asset Engine.

    image_generate -> call the Zhipu BigModel image API, download the result
                      and persist it into the same content-addressed store
                      used by visual_asset_fetch.

The API returns a TEMPORARY url (documented validity ~30 days), so the bytes
are always downloaded and stored locally right away. Generated files land in
``outputs/visual_assets/`` with a provenance sidecar, dedup by content hash,
show up in the Workbench, and can be post-processed with
``visual_asset_prepare`` exactly like fetched assets.

Sync function returning a plain ``success``/``error`` dict — same conventions
as visual_asset/tools.py. The async ``_handle_image_generate`` wrapper in
agent/tool_executor.py calls it via ``asyncio.to_thread``.

API reference (docs.bigmodel.cn):
    POST {GLM_API_BASE}/images/generations
      model: glm-image | cogview-4-250304 | cogview-4 | cogview-3-flash
      prompt: <= 1000 chars
      quality: hd (~20s) | standard (~5-10s)   [omit -> per-model default]
      size: WxH                                 [omit -> 1280x1280]
      watermark_enabled: bool                   [omit -> true]
    -> {"created": <unix>, "data": [{"url": ...}], "content_filter": [...]}
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from core.config import settings
from core.logging import get_logger

from .store import AssetStore

logger = get_logger(__name__)

# Same cap as visual_asset_fetch, to keep the CAS sane.
_MAX_DOWNLOAD_BYTES = 25 * 1024 * 1024  # 25 MB

# Prompt limit documented for glm-image ("输入文本最大 1000 字符").
_MAX_PROMPT_CHARS = 1000

_ALLOWED_MODELS = ("glm-image", "cogview-4-250304", "cogview-4", "cogview-3-flash")

# Sizes the docs recommend per model family (any other WxH is validated below).
_GLM_IMAGE_SIZES = {
    "1280x1280", "1568x1056", "1056x1568", "1472x1088",
    "1088x1472", "1728x960", "960x1728",
}
_SIZE_RE = re.compile(r"^(\d{3,4})x(\d{3,4})$")

# Custom-size constraints for glm-image: 512-2048 per side, multiples of 32,
# and at most 2^22 total pixels (the async-API documented ceiling).
_GLM_SIDE_MIN, _GLM_SIDE_MAX = 512, 2048
_GLM_MAX_PIXELS = 2**22

_GENERATION_PATH = "/images/generations"


def _validate_size(size: str, model: str) -> str | None:
    """Return an error string when the size is invalid for the model, else None."""
    match = _SIZE_RE.match(size)
    if not match:
        return f"size must look like '1280x1280' (got '{size}')."
    if model != "glm-image":
        # cogview families accept their own catalogue; let the API be the judge.
        return None
    if size in _GLM_IMAGE_SIZES:
        return None
    width, height = int(match.group(1)), int(match.group(2))
    for side in (width, height):
        if not (_GLM_SIDE_MIN <= side <= _GLM_SIDE_MAX):
            return (
                f"glm-image custom size sides must be {_GLM_SIDE_MIN}-{_GLM_SIDE_MAX}px "
                f"(got {size}). Recommended: {', '.join(sorted(_GLM_IMAGE_SIZES))}."
            )
        if side % 32 != 0:
            return f"glm-image custom size sides must be multiples of 32 (got {size})."
    if width * height > _GLM_MAX_PIXELS:
        return f"glm-image size exceeds the {_GLM_MAX_PIXELS} max pixel budget (got {size})."
    return None


def _api_error_detail(payload: Any) -> str:
    """Best-effort human-readable detail from a BigModel error body."""
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict):
            code = str(error.get("code") or "").strip()
            message = str(error.get("message") or "").strip()
            if code or message:
                return f"[{code}] {message}" if code else message
        if payload.get("msg"):
            return str(payload["msg"])
    return ""


def image_generate(
    prompt: str,
    *,
    workspace_root: str | Path,
    size: str = "",
    quality: str = "",
    model: str = "glm-image",
    watermark: bool | None = None,
) -> dict[str, Any]:
    """Generate one image from a text prompt and store it in the CAS store.

    Args:
        prompt: text description, <= 1000 chars (Chinese or English).
        size: 'WxH'; empty -> API default (1280x1280 for glm-image).
        quality: 'hd' | 'standard'; empty -> per-model API default.
        model: one of _ALLOWED_MODELS; default glm-image.
        watermark: None -> API default (True); explicit bool is passed through.
    """
    import httpx

    prompt = (prompt or "").strip()
    if not prompt:
        return {"success": False, "error": "prompt is required"}
    if len(prompt) > _MAX_PROMPT_CHARS:
        return {
            "success": False,
            "error": (
                f"prompt exceeds {_MAX_PROMPT_CHARS} characters (got {len(prompt)}). "
                "Shorten it — keep the subject, style, composition and any exact text to render."
            ),
        }

    model = (model or "glm-image").strip() or "glm-image"
    if model not in _ALLOWED_MODELS:
        return {
            "success": False,
            "error": f"Unknown image model '{model}'. Allowed: {', '.join(_ALLOWED_MODELS)}.",
        }

    quality = (quality or "").strip().lower()
    if quality and quality not in ("hd", "standard"):
        return {"success": False, "error": f"quality must be 'hd' or 'standard' (got '{quality}')."}

    size = (size or "").strip().lower().replace("×", "x")
    if size:
        size_error = _validate_size(size, model)
        if size_error:
            return {"success": False, "error": size_error}

    api_key = (settings.glm_api_key or "").strip()
    if not api_key:
        return {
            "success": False,
            "error": (
                "GLM_API_KEY is not configured. Add it to the backend .env "
                "(from https://open.bigmodel.cn) to enable image generation."
            ),
        }
    base = (settings.glm_api_base or "https://open.bigmodel.cn/api/paas/v4").rstrip("/")

    payload: dict[str, Any] = {"model": model, "prompt": prompt}
    if size:
        payload["size"] = size
    if quality:
        payload["quality"] = quality
    if watermark is not None:
        payload["watermark_enabled"] = bool(watermark)

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "User-Agent": "VonishAgent/1.0 (+visual asset image generation)",
    }

    # hd generations are documented at ~20s; leave generous read headroom.
    try:
        with httpx.Client(
            timeout=httpx.Timeout(120.0, connect=10.0), headers=headers, trust_env=True
        ) as client:
            response = client.post(f"{base}{_GENERATION_PATH}", json=payload)
            try:
                body = response.json()
            except Exception:
                body = {}
            if response.status_code != 200:
                detail = _api_error_detail(body) or f"HTTP {response.status_code}"
                hint = " Check that GLM_API_KEY is valid." if response.status_code in (401, 403) else ""
                return {
                    "success": False,
                    "model": model,
                    "error": f"Image generation failed: {detail}.{hint}",
                }
    except httpx.HTTPError as exc:
        return {"success": False, "model": model, "error": f"Image generation request failed: {exc}"}

    data = body.get("data") if isinstance(body, dict) else None
    image_url = ""
    if isinstance(data, list) and data and isinstance(data[0], dict):
        image_url = str(data[0].get("url") or "").strip()
    content_filter = body.get("content_filter") if isinstance(body, dict) else None
    if not image_url:
        filtered = isinstance(content_filter, list) and len(content_filter) > 0
        return {
            "success": False,
            "model": model,
            "content_filter": content_filter,
            "error": (
                "The API returned no image"
                + (" (content_filter triggered — rephrase the prompt to avoid sensitive content)"
                   if filtered else "")
                + "."
            ),
        }

    # The url is temporary (~30 days) — download and persist immediately.
    try:
        with httpx.Client(
            timeout=httpx.Timeout(60.0, connect=10.0), follow_redirects=True, trust_env=True
        ) as client:
            download = client.get(image_url)
            download.raise_for_status()
            image_bytes = download.content
    except httpx.HTTPError as exc:
        return {
            "success": False,
            "model": model,
            "error": f"Image was generated but downloading it failed: {exc}",
        }

    if not image_bytes:
        return {"success": False, "model": model, "error": "Downloaded 0 bytes for the generated image."}
    if len(image_bytes) > _MAX_DOWNLOAD_BYTES:
        return {
            "success": False,
            "model": model,
            "error": f"Generated image too large ({len(image_bytes)} bytes > {_MAX_DOWNLOAD_BYTES} limit).",
        }

    store = AssetStore(workspace_root)
    mime, width, height = AssetStore.sniff_image(image_bytes)
    if not mime.startswith("image/"):
        mime = "image/png"
    content_hash, abs_path, deduped = store.write(image_bytes, mime)
    rel_path = store.relative_path(abs_path)

    watermark_effective = True if watermark is None else bool(watermark)
    sidecar_meta = {
        "generated": True,
        "provider": "glm",
        "model": model,
        "prompt": prompt,
        "requested_size": size or "(api default)",
        "quality": quality or "(api default)",
        "watermark": watermark_effective,
        "created": body.get("created") if isinstance(body, dict) else None,
        "content_filter": content_filter,
        # Model-generated content: no third-party rights holder -> deliverable.
        "license": "generated",
        "license_status": "cleared",
        "content_hash": content_hash,
        "mime_type": mime,
        "width": width,
        "height": height,
        "size_bytes": len(image_bytes),
    }
    try:
        store.write_sidecar(content_hash, mime, sidecar_meta)
    except Exception as exc:
        logger.warning(f"image_generate: sidecar write failed: {exc}")

    return {
        "success": True,
        "path": rel_path,
        "content_hash": content_hash,
        "deduped": deduped,
        "width": width,
        "height": height,
        "mime_type": mime,
        "size_bytes": len(image_bytes),
        "model": model,
        "prompt": prompt if len(prompt) <= 200 else prompt[:200] + "…",
        "requested_size": size or "(api default)",
        "quality": quality or "(api default)",
        "watermark": watermark_effective,
        "content_filter": content_filter,
        "license_status": "cleared",
        "guidance": (
            f"Generated image saved to '{rel_path}' ({width}x{height}, deduped={deduped}). "
            "It is model-generated (license cleared for delivery"
            + (", provider watermark ON" if watermark_effective else ", watermark off")
            + "). Use visual_asset_prepare to resize/crop/darken it for a layout, reference "
            "the path in a deck/document, or open_artifact to show it to the user."
        ),
    }
