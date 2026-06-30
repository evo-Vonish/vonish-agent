"""Shared image-asset helpers for the renderer, preview and validator.

The PPT engine stays *dumb on purpose*: it only places bitmaps that some upstream
step (usually the Visual Asset Engine's ``visual_asset_prepare``) already produced
under the workspace. This module centralises the two things every consumer needs:

1. ``resolve_image_source`` — turn an :class:`ImageContent` ref (which may be a
   workspace-relative path, an absolute path, or a ``file://`` URI) into a real,
   existing absolute path. Returns ``None`` when the asset is missing/unreadable
   so callers can degrade gracefully instead of crashing.

2. ``fit_image_to_box`` — apply crop + ``cover``/``contain``/``fill`` + opacity
   with Pillow and return PNG bytes sized exactly to the target box, so the
   .pptx renderer and the Pillow preview draw identical pixels.

Nothing here raises on bad input: a missing file yields ``None``; a Pillow error
yields ``None`` from :func:`fit_image_to_box`. Graceful degradation (placeholder
box) is the caller's job.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional
from urllib.parse import unquote, urlparse

from .schema import (
    BBox,
    ElementRole,
    ElementType,
    ImageContent,
    ImageCrop,
    SlideElement,
    SlideIR,
)

# Image extensions we are willing to treat as renderable bitmaps.
_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tiff"}


def _strip_file_uri(ref: str) -> str:
    """Turn a ``file://`` URI into a plain filesystem path; pass others through."""
    if ref.lower().startswith("file://"):
        parsed = urlparse(ref)
        path = unquote(parsed.path)
        # On Windows ``file:///C:/x`` -> ``/C:/x``; drop the leading slash.
        if len(path) >= 3 and path[0] == "/" and path[2] == ":":
            path = path[1:]
        return path
    return ref


def resolve_image_source(
    image: ImageContent | None,
    workspace_root: str | Path | None = None,
) -> Optional[Path]:
    """Resolve an image ref to an existing absolute file path, or ``None``.

    Resolution order for the ref (``path`` wins over ``asset_ref``):
      * ``file://`` URI       -> stripped to a filesystem path
      * absolute path         -> used as-is
      * relative path         -> joined onto ``workspace_root`` (if given),
                                 else resolved against the current directory
    The result must be an existing file with an image-looking suffix; otherwise
    ``None`` is returned and the caller draws a placeholder.
    """
    if image is None:
        return None
    ref = (image.resolved_ref() or "").strip()
    if not ref:
        return None
    ref = _strip_file_uri(ref)

    candidate = Path(ref)
    candidates: list[Path] = []
    if candidate.is_absolute():
        candidates.append(candidate)
    else:
        if workspace_root is not None:
            candidates.append((Path(workspace_root) / candidate))
        candidates.append(candidate)  # last resort: relative to CWD

    for cand in candidates:
        try:
            resolved = cand.resolve()
        except (OSError, ValueError):
            continue
        if resolved.is_file() and resolved.suffix.lower() in _IMAGE_SUFFIXES:
            return resolved
    return None


def fit_image_to_box(
    src_path: Path,
    box_w_px: float,
    box_h_px: float,
    *,
    fit: str = "cover",
    opacity: float = 1.0,
    crop: object | None = None,
    scale: float = 1.0,
):
    """Return a Pillow ``Image`` (RGB/RGBA) fitted to the box, or ``None`` on error.

    ``crop`` is an optional :class:`~ppt_engine.schema.ImageCrop` (or any object
    with ``left/top/right/bottom`` fractions). For ``contain`` the returned image
    is exactly box-sized with transparent letterbox padding; for ``cover`` it is
    box-sized via scale-then-center-crop; for ``fill`` it is stretched to the box.
    ``opacity`` < 1 fades the whole bitmap (alpha multiply).
    """
    try:
        from PIL import Image
    except Exception:
        return None

    tw = max(1, int(round(box_w_px * scale)))
    th = max(1, int(round(box_h_px * scale)))
    try:
        with Image.open(src_path) as im:
            im = im.convert("RGBA")
            # 1. source crop (fractions of the source image)
            if crop is not None:
                im = _apply_crop(im, crop)
            sw, sh = im.size
            if sw <= 0 or sh <= 0:
                return None

            fitm = (fit or "cover").lower()
            if fitm == "fill":
                out = im.resize((tw, th), Image.LANCZOS)
            elif fitm == "contain":
                fitted = im.copy()
                fitted.thumbnail((tw, th), Image.LANCZOS)
                out = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
                ox = (tw - fitted.width) // 2
                oy = (th - fitted.height) // 2
                out.paste(fitted, (ox, oy), fitted)
            else:  # cover (default): scale to fill, center-crop the overflow
                cscale = max(tw / sw, th / sh)
                nw, nh = max(1, round(sw * cscale)), max(1, round(sh * cscale))
                resized = im.resize((nw, nh), Image.LANCZOS)
                left = (nw - tw) // 2
                top = (nh - th) // 2
                out = resized.crop((left, top, left + tw, top + th))

            if opacity is not None and 0.0 <= opacity < 1.0:
                out = _apply_opacity(out, opacity)
            return out
    except Exception:
        return None


def fit_image_to_png_bytes(
    src_path: Path,
    box_w_px: float,
    box_h_px: float,
    *,
    fit: str = "cover",
    opacity: float = 1.0,
    crop: object | None = None,
) -> Optional[bytes]:
    """Fit an image to a box and return PNG bytes (RGBA), or ``None`` on error.

    Used by the .pptx renderer, which feeds bytes to ``add_picture`` so the
    placed picture already has the right aspect / crop baked in.
    """
    out = fit_image_to_box(src_path, box_w_px, box_h_px, fit=fit,
                           opacity=opacity, crop=crop)
    if out is None:
        return None
    try:
        from io import BytesIO

        buf = BytesIO()
        out.save(buf, format="PNG")
        return buf.getvalue()
    except Exception:
        return None


# ---------------------------------------------------------------------------
# SlideIR construction helpers
# ---------------------------------------------------------------------------
def make_image_element(
    bbox,
    image_path: str = "",
    *,
    element_id: str = "",
    asset_ref: str = "",
    fit: str = "cover",
    opacity: float = 1.0,
    crop=None,
    alt_text: str = "",
    z_index: int = 10,
) -> SlideElement:
    """Build an IMAGE :class:`SlideElement` for a given box + source.

    ``bbox`` may be a :class:`~ppt_engine.schema.BBox` or a 4-tuple/list of
    ``[x, y, width, height]`` in canvas pixels. Either ``image_path`` or
    ``asset_ref`` should be set (path wins at render time). The element role is
    fixed to ``IMAGE`` so the validator and renderer treat it as a picture. This
    is the bridge the generation flow uses to drop a ``visual_asset_*`` output
    into a picture slot.
    """
    if not isinstance(bbox, BBox):
        x, y, w, h = bbox
        bbox = BBox(x=float(x), y=float(y), width=float(w), height=float(h))
    fitm = (fit or "cover").lower()
    if fitm not in ("cover", "contain", "fill"):
        fitm = "cover"
    crop_obj = None
    if isinstance(crop, ImageCrop):
        crop_obj = crop
    elif isinstance(crop, dict):
        crop_obj = ImageCrop(**{k: float(v) for k, v in crop.items()
                                if k in ("left", "top", "right", "bottom")})
    image = ImageContent(
        path=image_path or "", asset_ref=asset_ref or "", fit=fitm,
        opacity=max(0.0, min(1.0, float(opacity))), crop=crop_obj, alt_text=alt_text)
    return SlideElement(
        element_id=element_id or f"img-{abs(hash((bbox.x, bbox.y, image_path, asset_ref))) % 10_000_000:07d}",
        role=ElementRole.IMAGE, type=ElementType.IMAGE,
        bbox=bbox, z_index=z_index, image=image)


def add_image_to_slide(
    ir: SlideIR,
    bbox,
    image_path: str = "",
    **kwargs,
) -> SlideElement:
    """Append an IMAGE element to ``ir`` in place and return it.

    Convenience over :func:`make_image_element` for the generation flow: given a
    target slot ``bbox`` and a ``visual_asset`` image path, insert the picture
    into the slide's element list. Returns the created element so the caller can
    further tweak it (z-index, crop, etc.).
    """
    el = make_image_element(bbox, image_path, **kwargs)
    ir.elements.append(el)
    return el


def _apply_crop(im, crop):
    """Crop ``im`` to the fractional region described by ``crop`` (clamped)."""
    try:
        left = max(0.0, min(1.0, float(getattr(crop, "left", 0.0))))
        top = max(0.0, min(1.0, float(getattr(crop, "top", 0.0))))
        right = max(0.0, min(1.0, float(getattr(crop, "right", 1.0))))
        bottom = max(0.0, min(1.0, float(getattr(crop, "bottom", 1.0))))
    except (TypeError, ValueError):
        return im
    if right <= left or bottom <= top:
        return im  # degenerate crop -> ignore
    w, h = im.size
    box = (int(left * w), int(top * h), int(right * w), int(bottom * h))
    if box[2] <= box[0] or box[3] <= box[1]:
        return im
    return im.crop(box)


def _apply_opacity(im, opacity: float):
    """Multiply the alpha channel of an RGBA image by ``opacity``."""
    try:
        from PIL import Image

        im = im.convert("RGBA")
        alpha = im.getchannel("A").point(lambda a: int(a * opacity))
        im.putalpha(alpha)
        return im
    except Exception:
        return im
