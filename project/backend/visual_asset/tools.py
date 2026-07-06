"""Three agent-facing tool functions for the Visual Asset Engine (图片供应链).

    visual_asset_search   -> find candidates (thumbnail + metadata ONLY, no bytes)
    visual_asset_fetch    -> download chosen candidate bytes into the CAS store
    visual_asset_prepare  -> crop / scale / darken a stored asset with Pillow

A planned 4th tool, ``visual_asset_inspect`` ("feed an image into the model
context"), is intentionally NOT implemented this phase: tool-result -> context
is currently plain text and feeding pixels needs a ``supports_vision`` path.
The interface point is documented at the bottom of this file.

All functions are sync and return plain dicts with ``success``/``error`` to
match the existing tool conventions (see tools/file_tools.py + tool_executor).
The async ``_handle_*`` wrappers in agent/tool_executor.py call these via
``asyncio.to_thread`` so blocking IO / Pillow work does not stall the loop.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from core.logging import get_logger

from .license_guard import LicenseGuard
from .models import AssetCandidate
from .providers import ProviderNotConfigured, available_providers, provider_status
from .store import AssetStore

logger = get_logger(__name__)

# Cap how many bytes a single fetch may pull, to keep the CAS sane.
_MAX_FETCH_BYTES = 25 * 1024 * 1024  # 25 MB


# ---------------------------------------------------------------------------
# 1. search
# ---------------------------------------------------------------------------


def visual_asset_search(
    query: str,
    *,
    workspace_root: str | Path,
    limit: int = 8,
    provider: str = "",
) -> dict[str, Any]:
    """Search providers for image candidates. Returns thumbnails + metadata only.

    Hard rule: this never downloads or returns original image bytes — only a
    ``thumbnail_url`` plus title/source/license/size metadata. Each candidate is
    pre-tagged with a coarse LicenseGuard ``license_status`` (search gate).
    """
    if not (query or "").strip():
        return {"success": False, "error": "query is required"}

    guard = LicenseGuard()
    providers = available_providers(workspace_root)
    if provider:
        providers = [p for p in providers if p.key == provider]
        if not providers:
            return {"success": False, "error": f"Unknown/inactive provider: {provider}"}

    candidates: list[dict[str, Any]] = []
    errors: list[str] = []
    for prov in providers:
        try:
            hits = prov.search(query, limit=limit)
        except ProviderNotConfigured as exc:
            errors.append(str(exc))
            continue
        except Exception as exc:  # one bad provider must not kill the search
            logger.warning(f"visual_asset_search: provider '{prov.key}' failed: {exc}")
            errors.append(f"{prov.key}: {exc}")
            continue
        for cand in hits:
            # Re-run the coarse gate so the status reflects the guard, not the provider.
            cand.license_status = guard.search_gate(cand.license)
            candidates.append(_candidate_public_view(cand))

    status_rank = {"cleared": 0, "candidate_only": 1, "blocked": 2}
    provider_rank = {"openverse": 0, "local": 1}
    candidates.sort(key=lambda c: (status_rank.get(str(c.get("license_status")), 1), provider_rank.get(str(c.get("provider")), 2)))
    candidates = candidates[: max(1, int(limit))]
    cleared = sum(1 for c in candidates if c["license_status"] == "cleared")
    return {
        "success": True,
        "query": query,
        "count": len(candidates),
        "candidates": candidates,
        "providers": provider_status(),
        "license_summary": {
            "cleared": cleared,
            "candidate_only": sum(1 for c in candidates if c["license_status"] == "candidate_only"),
            "blocked": sum(1 for c in candidates if c["license_status"] == "blocked"),
        },
        "warnings": errors,
        "guidance": (
            "These are thumbnails + metadata only — no original bytes were downloaded. "
            "Pick an asset_id and call visual_asset_fetch to download it into the workspace. "
            "Prefer license_status='cleared' for anything you will deliver."
        ),
    }


def _candidate_public_view(cand: AssetCandidate) -> dict[str, Any]:
    """Model-facing projection — deliberately excludes download_url/local path."""
    return {
        "asset_id": cand.asset_id,
        "provider": cand.provider,
        "title": cand.title,
        "thumbnail_url": cand.thumbnail_url,
        "source_url": cand.source_url,
        "license": cand.license,
        "license_status": cand.license_status,
        "author": cand.author,
        "width": cand.width,
        "height": cand.height,
        "mime_type": cand.mime_type,
        "tags": cand.tags[:12],
    }


# ---------------------------------------------------------------------------
# 2. fetch
# ---------------------------------------------------------------------------


def visual_asset_fetch(
    asset_id: str,
    *,
    workspace_root: str | Path,
    query: str = "",
    provider: str = "",
) -> dict[str, Any]:
    """Download one candidate's bytes into the content-addressed store.

    Resolves the asset_id by re-running the relevant provider search (the engine
    is stateless between tool calls), downloads the bytes, runs the LicenseGuard
    FETCH gate (final审), and writes content-addressed into
    ``outputs/visual_assets/`` with a JSON provenance sidecar. License-unclear
    assets are still stored but flagged ``candidate_only``.
    """
    if not (asset_id or "").strip():
        return {"success": False, "error": "asset_id is required"}

    target, prov = _resolve_candidate(asset_id, workspace_root, query=query, provider=provider)
    if target is None:
        return {
            "success": False,
            "error": f"Could not resolve asset_id '{asset_id}'. Run visual_asset_search first "
                     f"(optionally pass the same query) so the candidate can be located.",
        }

    guard = LicenseGuard()
    decision = guard.fetch_gate(target.license)
    if decision.status == "blocked":
        return {
            "success": False,
            "asset_id": asset_id,
            "license": target.license,
            "license_status": "blocked",
            "error": f"License blocked: {decision.reason}. Asset was NOT downloaded.",
        }

    try:
        data = prov.download(target)
    except ProviderNotConfigured as exc:
        return {"success": False, "asset_id": asset_id, "error": str(exc)}
    except Exception as exc:
        return {"success": False, "asset_id": asset_id, "error": f"Download failed: {exc}"}

    if not data:
        return {"success": False, "asset_id": asset_id, "error": "Downloaded 0 bytes."}
    if len(data) > _MAX_FETCH_BYTES:
        return {
            "success": False,
            "asset_id": asset_id,
            "error": f"Asset too large ({len(data)} bytes > {_MAX_FETCH_BYTES} limit).",
        }

    store = AssetStore(workspace_root)
    mime, width, height = AssetStore.sniff_image(data)
    if not mime.startswith("image/"):
        mime = target.mime_type or "image/jpeg"
    content_hash, abs_path, deduped = store.write(data, mime)
    rel_path = store.relative_path(abs_path)

    candidate_only = decision.status != "cleared"
    sidecar_meta = {
        "asset_id": asset_id,
        "provider": target.provider,
        "title": target.title,
        "author": target.author,
        "source_url": target.source_url,
        "license": target.license,
        "license_status": decision.status,
        "license_reason": decision.reason,
        "candidate_only": candidate_only,
        "content_hash": content_hash,
        "mime_type": mime,
        "width": width,
        "height": height,
        "size_bytes": len(data),
    }
    try:
        store.write_sidecar(content_hash, mime, sidecar_meta)
    except Exception as exc:
        logger.warning(f"visual_asset_fetch: sidecar write failed: {exc}")

    return {
        "success": True,
        "asset_id": asset_id,
        "content_hash": content_hash,
        "path": rel_path,
        "deduped": deduped,
        "size_bytes": len(data),
        "mime_type": mime,
        "width": width,
        "height": height,
        "provider": target.provider,
        "source_url": target.source_url,
        "license": target.license,
        "license_status": decision.status,
        "candidate_only": candidate_only,
        "guidance": (
            f"Saved to '{rel_path}' (content-addressed, deduped={deduped}). "
            + ("License is CLEARED — safe for final delivery. " if not candidate_only
               else "License is NOT cleared — keep as candidate_only; do not place in a final deliverable. ")
            + "Use visual_asset_prepare to crop/scale/darken this file for a layout."
        ),
    }


def _resolve_candidate(
    asset_id: str,
    workspace_root: str | Path,
    *,
    query: str = "",
    provider: str = "",
) -> tuple[AssetCandidate | None, Any]:
    """Re-locate an AssetCandidate by id via its provider's search."""
    prov_key = provider or (asset_id.split(":", 1)[0] if ":" in asset_id else "")
    providers = available_providers(workspace_root)
    if prov_key:
        providers = [p for p in providers if p.key == prov_key] or providers

    # Search terms: explicit query, else keywords derived from the id.
    terms = query or asset_id.split(":", 1)[-1].replace("_", " ").replace("-", " ")
    for prov in providers:
        try:
            hits = prov.search(terms, limit=64)
        except Exception:
            continue
        for cand in hits:
            if cand.asset_id == asset_id:
                return cand, prov
    # Last resort: empty-query browse to catch ids that don't match their own keywords.
    for prov in providers:
        try:
            hits = prov.search("", limit=256)
        except Exception:
            continue
        for cand in hits:
            if cand.asset_id == asset_id:
                return cand, prov
    return None, None


# ---------------------------------------------------------------------------
# 3. prepare
# ---------------------------------------------------------------------------


def visual_asset_prepare(
    path: str,
    *,
    workspace_root: str | Path,
    width: int | None = None,
    height: int | None = None,
    fit: str = "cover",
    darken: float = 0.0,
    output_format: str = "",
) -> dict[str, Any]:
    """Process a stored asset with Pillow: crop/scale + optional darken.

    Args:
        path: workspace-relative path to a fetched asset (under outputs/visual_assets/).
        width/height: target size in px. If only one is given, aspect is preserved.
        fit: 'cover' (fill+center-crop), 'contain' (fit inside), or 'stretch'.
        darken: 0.0..1.0 overlay strength (e.g. 0.35 to make text readable on top).
        output_format: 'jpeg'|'png'|'webp'; defaults to the source format.

    The processed image is written content-addressed alongside the source so it
    also dedups and is workbench-visible.
    """
    from PIL import Image

    store = AssetStore(workspace_root)
    src_abs = (Path(workspace_root).resolve() / path).resolve()
    # keep prepare inside the workspace
    if not str(src_abs).startswith(str(Path(workspace_root).resolve())):
        return {"success": False, "error": "Path escapes workspace"}
    if not src_abs.is_file():
        return {"success": False, "error": f"Asset not found: {path}"}

    try:
        with Image.open(src_abs) as im:
            im = im.convert("RGB") if im.mode not in ("RGB", "RGBA") else im
            im = _resize(im, width, height, fit)
            if darken and darken > 0:
                im = _darken(im, min(max(float(darken), 0.0), 1.0))
            fmt = (output_format or im.format or src_abs.suffix.lstrip(".") or "jpeg").lower()
            fmt = "jpeg" if fmt in ("jpg", "jpeg") else fmt
            mime = f"image/{fmt}"
            if im.mode == "RGBA" and fmt == "jpeg":
                im = im.convert("RGB")
            from io import BytesIO

            buf = BytesIO()
            save_kwargs = {"quality": 88} if fmt in ("jpeg", "webp") else {}
            im.save(buf, format=fmt.upper(), **save_kwargs)
            data = buf.getvalue()
            out_w, out_h = im.size
    except Exception as exc:
        return {"success": False, "error": f"Image processing failed: {exc}", "path": path}

    content_hash, abs_path, deduped = store.write(data, mime)
    rel_path = store.relative_path(abs_path)
    return {
        "success": True,
        "source": path,
        "path": rel_path,
        "content_hash": content_hash,
        "deduped": deduped,
        "width": out_w,
        "height": out_h,
        "mime_type": mime,
        "size_bytes": len(data),
        "operations": {
            "resize": {"width": width, "height": height, "fit": fit},
            "darken": darken,
            "format": fmt,
        },
        "guidance": (
            f"Processed image saved to '{rel_path}' ({out_w}x{out_h}). "
            "Reference this path in your layout/artifact. The original stays untouched."
        ),
    }


def _resize(im, width: int | None, height: int | None, fit: str):
    from PIL import Image

    src_w, src_h = im.size
    if not width and not height:
        return im
    if width and not height:
        height = max(1, round(src_h * (width / src_w)))
    elif height and not width:
        width = max(1, round(src_w * (height / src_h)))
    width = max(1, int(width))
    height = max(1, int(height))

    if fit == "stretch":
        return im.resize((width, height), Image.LANCZOS)
    if fit == "contain":
        out = im.copy()
        out.thumbnail((width, height), Image.LANCZOS)
        return out
    # default: cover -> scale to fill then center-crop
    scale = max(width / src_w, height / src_h)
    new_w, new_h = max(1, round(src_w * scale)), max(1, round(src_h * scale))
    resized = im.resize((new_w, new_h), Image.LANCZOS)
    left = (new_w - width) // 2
    top = (new_h - height) // 2
    return resized.crop((left, top, left + width, top + height))


def _darken(im, strength: float):
    """Blend a black overlay at the given strength (0..1)."""
    from PIL import Image

    base = im.convert("RGB")
    overlay = Image.new("RGB", base.size, (0, 0, 0))
    return Image.blend(base, overlay, strength)


# ---------------------------------------------------------------------------
# 4. inspect — DEFERRED (vision chain blocked this phase)
# ---------------------------------------------------------------------------
# Planned signature (NOT implemented):
#
#   def visual_asset_inspect(path, *, workspace_root) -> dict:
#       """Feed a stored image into the model context for visual reasoning."""
#
# Why it is deferred:
#   - The tool-result -> model-context path is currently PLAIN TEXT only; there
#     is no image-block injection in the context builder yet.
#   - It depends on the active model's `supports_vision` flag (see
#     core/config.py MODEL_CONFIGS) and a multimodal context-assembly path.
# When the vision pipeline lands, this becomes the 4th tool: it would base64 the
# stored asset (or pass a content_ref) and emit an image content block for a
# vision-capable model, with the same workspace/path guards used above.
