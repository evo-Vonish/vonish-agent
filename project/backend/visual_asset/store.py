"""Content-Addressed Store (CAS) for downloaded image bytes.

The store lives INSIDE the conversation workspace (default
``outputs/visual_assets/``) so artifacts are visible to the user and to the
Workbench. Files are named by the sha256 of their content, giving free
dedup: fetching the same image twice writes one file.

Only ``visual_asset_fetch`` writes here — ``search`` never does.
"""

from __future__ import annotations

import hashlib
import json
from io import BytesIO
from pathlib import Path
from typing import Any

# Default location, relative to the workspace root. Kept under outputs/ so it
# rides along with the rest of a conversation's deliverables.
DEFAULT_CAS_SUBDIR = "outputs/visual_assets"

# Map a few common image mime types to file extensions.
_MIME_EXT = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/bmp": ".bmp",
    "image/tiff": ".tiff",
}


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def ext_for_mime(mime_type: str) -> str:
    return _MIME_EXT.get((mime_type or "").lower(), ".bin")


class AssetStore:
    """Content-addressed image store under a workspace directory."""

    def __init__(self, workspace_root: str | Path, subdir: str = DEFAULT_CAS_SUBDIR) -> None:
        self.workspace_root = Path(workspace_root).resolve()
        self.subdir = subdir
        self.root = (self.workspace_root / subdir).resolve()

    def ensure_dir(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)

    def relative_path(self, abs_path: Path) -> str:
        """Workspace-relative POSIX path, for tool results / Workbench."""
        try:
            return str(abs_path.relative_to(self.workspace_root)).replace("\\", "/")
        except ValueError:
            return str(abs_path).replace("\\", "/")

    def path_for(self, content_hash: str, mime_type: str) -> Path:
        return self.root / f"{content_hash}{ext_for_mime(mime_type)}"

    def exists(self, content_hash: str, mime_type: str) -> Path | None:
        """Return the stored path if this content already exists, else None."""
        candidate = self.path_for(content_hash, mime_type)
        if candidate.is_file():
            return candidate
        # Fall back: any file with this hash stem regardless of extension.
        for p in self.root.glob(f"{content_hash}.*"):
            if p.is_file():
                return p
        return None

    def write(self, data: bytes, mime_type: str) -> tuple[str, Path, bool]:
        """Write bytes content-addressed. Returns (hash, abs_path, deduped).

        ``deduped`` is True when the content already existed and no new write
        happened.
        """
        self.ensure_dir()
        content_hash = sha256_hex(data)
        existing = self.exists(content_hash, mime_type)
        if existing is not None:
            return content_hash, existing, True
        target = self.path_for(content_hash, mime_type)
        target.write_bytes(data)
        return content_hash, target, False

    def write_sidecar(self, content_hash: str, mime_type: str, metadata: dict[str, Any]) -> Path:
        """Persist a tiny JSON sidecar (provenance/license) next to the asset."""
        self.ensure_dir()
        sidecar = self.root / f"{content_hash}.meta.json"
        sidecar.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
        return sidecar

    @staticmethod
    def sniff_image(data: bytes) -> tuple[str, int | None, int | None]:
        """Best-effort (mime, width, height) using Pillow; cheap and offline."""
        try:
            from PIL import Image  # local import keeps module import light

            with Image.open(BytesIO(data)) as im:
                fmt = (im.format or "").lower()
                mime = f"image/{ 'jpeg' if fmt in ('jpeg', 'jpg') else fmt }" if fmt else "application/octet-stream"
                return mime, im.width, im.height
        except Exception:
            return "application/octet-stream", None, None
