"""Unified structured document reader for the agent's read_file tool.

For pdf/docx/xlsx/pptx this returns a structured JSON envelope (text / table /
chart / image blocks with bbox) instead of flattened plain text. The per-format
structure is reused from ``services/document_preview.py``; embedded images are
exported to files under the workspace and referenced by ``asset_ref`` — raw image
bytes are NEVER put into the result (to actually "see" an image, do a
vision-capable read of ``saved_path``).

Envelope:
    {
      "success": True,
      "format": "pptx",
      "path": "deck.pptx",
      "content": { ... document_preview structure: slides/pages/blocks/sheets ... },
      "assets": [ {"asset_id", "kind":"image", "saved_path", "filename",
                   "bytes", "source", ["element_id"], ["page"]} ],
      "image_count": 3,
      "truncated": bool,
      "note": "..."
    }

Heavy libraries are imported lazily so they never slow server start-up.
"""
from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path
from typing import Any

DOCUMENT_EXTS = {".pdf", ".docx", ".xlsx", ".pptx"}


def is_document(path: str | Path) -> bool:
    """True if the path's extension is one we unpack into structured JSON."""
    return Path(path).suffix.lower() in DOCUMENT_EXTS


# ---------------------------------------------------------------------------
# Asset (image) export helpers
# ---------------------------------------------------------------------------


def _save_asset(extract_dir: Path, blob: bytes, ext: str, source: str) -> dict[str, Any]:
    """Save image bytes content-addressably; return a descriptor (never the bytes)."""
    extract_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(blob).hexdigest()[:16]
    if not ext.startswith("."):
        ext = "." + ext
    ext = ext.split("+")[0].lower()  # image/svg+xml -> .svg
    filename = f"{digest}{ext}"
    fp = extract_dir / filename
    if not fp.exists():
        fp.write_bytes(blob)
    return {
        "asset_id": digest,
        "kind": "image",
        "saved_path": str(fp),
        "filename": filename,
        "bytes": len(blob),
        "source": source,
    }


def _extract_ooxml_media(extract_dir: Path, path: Path) -> list[dict[str, Any]]:
    """Pull every embedded media file out of an OOXML (docx/xlsx/pptx) zip.

    This is format-agnostic and far more robust than per-library image APIs:
    docx/xlsx/pptx all store images under ``word/media/`` / ``xl/media/`` /
    ``ppt/media/`` inside the zip container.
    """
    assets: list[dict[str, Any]] = []
    try:
        with zipfile.ZipFile(str(path)) as zf:
            for name in zf.namelist():
                low = name.lower()
                if "/media/" not in low or low.endswith("/"):
                    continue
                tail = name.rsplit("/", 1)[-1]
                ext = "." + tail.rsplit(".", 1)[-1] if "." in tail else ".bin"
                try:
                    assets.append(_save_asset(extract_dir, zf.read(name), ext, name))
                except Exception:
                    continue
    except Exception:
        pass
    return assets


def _envelope(
    fmt: str,
    rel_path: str,
    content: dict[str, Any],
    assets: list[dict[str, Any]],
    truncated: bool = False,
    note: str = "",
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "success": True,
        "format": fmt,
        "path": rel_path,
        "content": content,
        "assets": assets,
        "image_count": len(assets),
        "truncated": truncated,
    }
    if note:
        out["note"] = note
    return out


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------


def read_document(path: Path, extract_dir: Path, rel_path: str = "") -> dict[str, Any]:
    """Parse a complex document into the structured JSON envelope.

    Args:
        path: absolute, already sandbox-validated path to the document.
        extract_dir: directory under the workspace to export embedded images into.
        rel_path: workspace-relative path used in the result for display.
    """
    suffix = path.suffix.lower()
    rel_path = rel_path or path.name
    try:
        if suffix == ".pdf":
            return _read_pdf(path, extract_dir, rel_path)
        if suffix == ".docx":
            return _read_docx(path, extract_dir, rel_path)
        if suffix == ".xlsx":
            return _read_xlsx(path, extract_dir, rel_path)
        if suffix == ".pptx":
            return _read_pptx(path, extract_dir, rel_path)
        return {
            "success": False, "format": suffix.lstrip("."), "path": rel_path,
            "error": f"Unsupported document type: {suffix}",
        }
    except ImportError as exc:
        return {
            "success": False, "format": suffix.lstrip("."), "path": rel_path,
            "error": (
                f"Parser library not installed for {suffix}: {exc}. "
                "Read the file with encoding=base64, or install the dependency."
            ),
        }
    except Exception as exc:  # never raise into the agent loop — return a structured error
        return {
            "success": False, "format": suffix.lstrip("."), "path": rel_path,
            "error": f"Failed to parse {suffix}: {type(exc).__name__}: {exc}",
        }


# ---------------------------------------------------------------------------
# Per-format readers (structure via document_preview + image export)
# ---------------------------------------------------------------------------


def _read_pdf(path: Path, extract_dir: Path, rel_path: str, max_images: int = 60) -> dict[str, Any]:
    from services.document_preview import preview_pdf
    import fitz  # PyMuPDF

    structure = preview_pdf(path)
    assets: list[dict[str, Any]] = []
    doc = fitz.open(str(path))
    try:
        seen: set[int] = set()
        for i in range(min(doc.page_count, 80)):
            if len(assets) >= max_images:
                break
            page = doc.load_page(i)
            for img in page.get_images(full=True):
                if len(assets) >= max_images:
                    break
                xref = int(img[0])
                if xref in seen:
                    continue
                seen.add(xref)
                try:
                    base = doc.extract_image(xref)
                    a = _save_asset(extract_dir, base["image"], "." + base.get("ext", "png"), f"page{i}")
                    a["page"] = i
                    assets.append(a)
                except Exception:
                    continue
    finally:
        doc.close()
    return _envelope(
        "pdf", rel_path, structure, assets,
        truncated=bool(structure.get("truncated")),
        note="Per-page text blocks with bbox. Embedded images exported to assets[].saved_path.",
    )


def _read_docx(path: Path, extract_dir: Path, rel_path: str) -> dict[str, Any]:
    from services.document_preview import preview_docx

    structure = preview_docx(path)
    assets = _extract_ooxml_media(extract_dir, path)
    return _envelope(
        "docx", rel_path, structure, assets,
        note="Headings/paragraphs/lists/tables(rows). Images exported to assets[].saved_path (not yet correlated to paragraphs).",
    )


def _read_xlsx(path: Path, extract_dir: Path, rel_path: str) -> dict[str, Any]:
    from services.document_preview import preview_xlsx

    structure = preview_xlsx(path)
    assets = _extract_ooxml_media(extract_dir, path)
    truncated = any(bool(s.get("truncated")) for s in structure.get("sheets", []))
    return _envelope(
        "xlsx", rel_path, structure, assets, truncated=truncated,
        note="Sheets as cell-value rows + merged ranges. Charts not extracted yet. Images exported to assets[].",
    )


def _read_pptx(path: Path, extract_dir: Path, rel_path: str) -> dict[str, Any]:
    from services.document_preview import preview_pptx
    from pptx import Presentation

    structure = preview_pptx(path)
    assets: list[dict[str, Any]] = []
    try:
        prs = Presentation(str(path))
        for si, slide in enumerate(prs.slides):
            for shi, shape in enumerate(slide.shapes):
                try:
                    is_pic = int(getattr(shape, "shape_type", 0) or 0) == 13  # MSO_SHAPE_TYPE.PICTURE
                except Exception:
                    is_pic = False
                if not is_pic:
                    continue
                try:
                    image = shape.image
                    a = _save_asset(extract_dir, image.blob, "." + (image.ext or "png"), f"slide{si}/shape{shi}")
                    a["element_id"] = f"s{si}e{shi}"
                    assets.append(a)
                except Exception:
                    continue
    except Exception:
        if not assets:  # fall back to raw zip media extraction
            assets = _extract_ooxml_media(extract_dir, path)

    # correlate asset_ref back onto the matching structured elements
    by_id = {a.get("element_id"): a for a in assets if a.get("element_id")}
    for slide in structure.get("slides", []):
        for el in slide.get("elements", []):
            a = by_id.get(el.get("id"))
            if a:
                el["asset_ref"] = a["asset_id"]
                el["saved_path"] = a["saved_path"]

    return _envelope(
        "pptx", rel_path, structure, assets,
        note="Slides with classified elements (text/title/image/shape) + bbox. Picture bytes exported; image elements carry asset_ref/saved_path.",
    )
