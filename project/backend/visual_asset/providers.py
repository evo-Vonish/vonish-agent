"""Image providers for the Visual Asset Engine.

Provider model
--------------
``ImageProvider`` is the interface every source implements. A provider does two
things and nothing else:
- ``search(query, ...)`` -> list[AssetCandidate]  (metadata + thumbnail only)
- ``download(candidate)`` -> raw bytes            (only called by fetch)

Activation
----------
External providers are activated conservatively. Openverse is public and works
without a key, so it is enabled by default as the first real web image source.
Pexels / Pixabay remain key-gated stubs until their real API integrations are
wired.

The local-first default is ``LocalAssetProvider`` — zero key, fully offline.
"""

from __future__ import annotations

import abc
import hashlib
from pathlib import Path
from typing import Iterable
from urllib.parse import urlparse

from core.config import settings
from core.logging import get_logger

from .license_guard import LicenseGuard
from .models import AssetCandidate

logger = get_logger(__name__)

# Module-bundled seed images live here. Generated on first use if absent so the
# whole chain runs with no external setup.
_SEED_DIR = Path(__file__).resolve().parent / "seed_assets"

_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tiff"}


class ProviderNotConfigured(RuntimeError):
    """Raised when an external provider is used without its API key."""


class ImageProvider(abc.ABC):
    """Interface for every image source."""

    #: short, stable provider key used in AssetCandidate.provider
    key: str = "base"
    #: human label
    label: str = "Base Provider"
    #: whether this provider needs an API key to activate
    requires_key: bool = False

    @abc.abstractmethod
    def search(self, query: str, *, limit: int = 12, **kwargs) -> list[AssetCandidate]:
        ...

    @abc.abstractmethod
    def download(self, candidate: AssetCandidate) -> bytes:
        """Return the full image bytes for a candidate. Only fetch calls this."""
        ...


# ---------------------------------------------------------------------------
# Local (zero-key, offline) provider — the MVP default
# ---------------------------------------------------------------------------


class LocalAssetProvider(ImageProvider):
    """Serves images from a set of local seed directories.

    Scans, in order:
      1. ``<workspace>/assets/`` (user-dropped images, if a workspace is given)
      2. the module's bundled ``seed_assets/`` directory

    Matching is a simple case-insensitive substring/keyword match against the
    filename and parent-folder name. Everything served is treated as
    reuse-cleared (license ``local-seed``).
    """

    key = "local"
    label = "Local Seed Assets"
    requires_key = False

    def __init__(self, workspace_root: str | Path | None = None) -> None:
        self.workspace_root = Path(workspace_root).resolve() if workspace_root else None
        self._guard = LicenseGuard()

    # -- discovery ----------------------------------------------------------

    def _scan_dirs(self) -> list[Path]:
        dirs: list[Path] = []
        if self.workspace_root is not None:
            ws_assets = self.workspace_root / "assets"
            if ws_assets.is_dir():
                dirs.append(ws_assets)
        _ensure_seed_assets()
        if _SEED_DIR.is_dir():
            dirs.append(_SEED_DIR)
        return dirs

    def _iter_images(self) -> Iterable[Path]:
        seen: set[str] = set()
        for d in self._scan_dirs():
            for p in sorted(d.rglob("*")):
                if p.is_file() and p.suffix.lower() in _IMAGE_SUFFIXES:
                    key = str(p.resolve()).lower()
                    if key not in seen:
                        seen.add(key)
                        yield p

    @staticmethod
    def _keywords(path: Path) -> list[str]:
        stem = path.stem.lower().replace("_", " ").replace("-", " ")
        parent = path.parent.name.lower().replace("_", " ").replace("-", " ")
        words = set(stem.split()) | set(parent.split())
        return [w for w in words if w]

    def _to_candidate(self, path: Path) -> AssetCandidate:
        from .store import AssetStore  # local import avoids a cycle at import time

        uri = path.resolve().as_uri()  # file:// URI used as thumbnail + download src
        kws = self._keywords(path)
        mime, width, height = AssetStore.sniff_image(path.read_bytes())
        return AssetCandidate(
            asset_id=f"local:{path.stem}",
            provider=self.key,
            title=path.stem.replace("_", " ").replace("-", " ").title(),
            thumbnail_url=uri,
            source_url=uri,
            download_url=uri,
            license="local-seed",
            license_status=self._guard.search_gate("local-seed"),
            author="local",
            width=width,
            height=height,
            mime_type=mime if mime.startswith("image/") else "image/jpeg",
            tags=kws,
            extra={"local_path": str(path)},
        )

    # -- interface ----------------------------------------------------------

    def search(self, query: str, *, limit: int = 12, **kwargs) -> list[AssetCandidate]:
        terms = [t for t in (query or "").lower().replace("_", " ").replace("-", " ").split() if t]
        scored: list[tuple[int, AssetCandidate]] = []
        for path in self._iter_images():
            cand = self._to_candidate(path)
            hay = " ".join([cand.title.lower(), *cand.tags])
            if not terms:
                score = 1  # no query -> everything is a weak match
            else:
                score = sum(1 for t in terms if t in hay)
            if score > 0:
                scored.append((score, cand))
        scored.sort(key=lambda sc: sc[0], reverse=True)
        return [c for _, c in scored[: max(1, int(limit))]]

    def download(self, candidate: AssetCandidate) -> bytes:
        local = candidate.extra.get("local_path")
        if local and Path(local).is_file():
            return Path(local).read_bytes()
        # candidate.download_url is a file:// URI
        if candidate.download_url.startswith("file://"):
            from urllib.parse import urlparse
            from urllib.request import url2pathname

            p = Path(url2pathname(urlparse(candidate.download_url).path))
            if p.is_file():
                return p.read_bytes()
        raise FileNotFoundError(f"Local asset bytes not found for {candidate.asset_id}")


# ---------------------------------------------------------------------------
# External provider stubs — interface + key-gated activation only (no real API)
# ---------------------------------------------------------------------------


class _ExternalProviderStub(ImageProvider):
    """Base for keyed external providers. Real HTTP is intentionally not wired.

    The activation contract is real: ``available_providers()`` only includes a
    stub when its key is set. Calling search/download without the integration
    raises ``ProviderNotConfigured`` so callers fail loudly rather than silently
    returning fake data.
    """

    requires_key = True
    settings_attr = ""  # e.g. "visual_asset_pexels_key"

    def _key(self) -> str:
        return getattr(settings, self.settings_attr, "") or ""

    def search(self, query: str, *, limit: int = 12, **kwargs) -> list[AssetCandidate]:
        raise ProviderNotConfigured(
            f"{self.label} search is not implemented in the MVP skeleton. "
            f"Key present={bool(self._key())}. Wire the real API in a later phase."
        )

    def download(self, candidate: AssetCandidate) -> bytes:
        raise ProviderNotConfigured(
            f"{self.label} download is not implemented in the MVP skeleton."
        )


class PexelsProvider(_ExternalProviderStub):
    key = "pexels"
    label = "Pexels"
    settings_attr = "visual_asset_pexels_key"


class PixabayProvider(_ExternalProviderStub):
    key = "pixabay"
    label = "Pixabay"
    settings_attr = "visual_asset_pixabay_key"


class OpenverseProvider(ImageProvider):
    """Real Openverse image search provider.

    Openverse exposes a public images endpoint and returns enough metadata for
    our two-step contract: search returns thumbnails/metadata; fetch downloads
    only the selected candidate's image URL.
    """

    key = "openverse"
    label = "Openverse"
    requires_key = False
    endpoint = "https://api.openverse.org/v1/images/"

    @staticmethod
    def _license(raw: object) -> str:
        value = str(raw or "unknown").strip().lower()
        if value in {"by", "by-sa", "by-nc", "by-nd", "by-nc-sa", "by-nc-nd", "sa"}:
            return f"cc-{value}"
        return value

    @staticmethod
    def _safe_int(value: object) -> int | None:
        try:
            if value is None or value == "":
                return None
            return int(value)
        except (TypeError, ValueError):
            return None

    def search(self, query: str, *, limit: int = 12, **kwargs) -> list[AssetCandidate]:
        import httpx

        if not (query or "").strip():
            return []
        page_size = max(1, min(int(limit or 12), 20))
        headers = {
            "User-Agent": "VonishAgent/1.0 (+local visual asset search)",
            "Accept": "application/json",
        }
        params = {
            "q": query,
            "page_size": page_size,
            "mature": "false",
        }
        with httpx.Client(timeout=httpx.Timeout(15.0, connect=6.0), headers=headers, follow_redirects=True, trust_env=True) as client:
            response = client.get(self.endpoint, params=params)
            response.raise_for_status()
            payload = response.json()

        rows = payload.get("results") if isinstance(payload, dict) else []
        if not isinstance(rows, list):
            return []

        guard = LicenseGuard()
        candidates: list[AssetCandidate] = []
        for row in rows[:page_size]:
            if not isinstance(row, dict):
                continue
            image_url = str(row.get("url") or "").strip()
            if not image_url.startswith(("http://", "https://")):
                continue
            thumb = str(row.get("thumbnail") or row.get("thumbnail_url") or image_url).strip()
            source = str(row.get("foreign_landing_url") or row.get("creator_url") or row.get("foreign_identifier") or "").strip()
            license_str = self._license(row.get("license"))
            tags: list[str] = []
            raw_tags = row.get("tags")
            if isinstance(raw_tags, list):
                for tag in raw_tags[:12]:
                    if isinstance(tag, dict):
                        name = tag.get("name")
                    else:
                        name = tag
                    if name:
                        tags.append(str(name))
            title = str(row.get("title") or urlparse(image_url).path.rsplit("/", 1)[-1] or "Openverse image").strip()
            stable_id = row.get("id") or hashlib.sha1(image_url.encode("utf-8", errors="ignore")).hexdigest()[:16]
            mime = str(row.get("filetype") or row.get("mime_type") or "image/jpeg")
            if "/" not in mime:
                mime = f"image/{'jpeg' if mime.lower() in {'jpg', 'jpeg'} else mime.lower()}"
            candidates.append(
                AssetCandidate(
                    asset_id=f"openverse:{stable_id}",
                    provider=self.key,
                    title=title[:180],
                    thumbnail_url=thumb,
                    source_url=source or image_url,
                    download_url=image_url,
                    license=license_str,
                    license_status=guard.search_gate(license_str),
                    author=str(row.get("creator") or row.get("provider") or "openverse"),
                    width=self._safe_int(row.get("width")),
                    height=self._safe_int(row.get("height")),
                    mime_type=mime,
                    tags=tags,
                    extra={"provider": row.get("provider"), "raw_license": row.get("license")},
                )
            )
        return candidates

    def download(self, candidate: AssetCandidate) -> bytes:
        import httpx

        url = candidate.download_url or candidate.thumbnail_url
        if not url.startswith(("http://", "https://")):
            raise FileNotFoundError(f"Openverse candidate has no downloadable URL: {candidate.asset_id}")
        headers = {"User-Agent": "VonishAgent/1.0 (+local visual asset fetch)"}
        with httpx.Client(timeout=httpx.Timeout(30.0, connect=8.0), headers=headers, follow_redirects=True, trust_env=True) as client:
            response = client.get(url)
            response.raise_for_status()
            return response.content


# Key-gated external providers, in priority order.
_KEYED_PROVIDER_CLASSES: tuple[type[_ExternalProviderStub], ...] = (
    PexelsProvider,
    PixabayProvider,
)


def available_providers(workspace_root: str | Path | None = None) -> list[ImageProvider]:
    """Return the live provider set: local always on + key-activated externals."""
    providers: list[ImageProvider] = [OpenverseProvider(), LocalAssetProvider(workspace_root)]
    for cls in _KEYED_PROVIDER_CLASSES:
        inst = cls()
        if inst._key():  # only activate when the .env key is present
            providers.append(inst)
            logger.info(f"visual_asset: activated external provider '{inst.key}' (key present)")
    return providers


def provider_status() -> list[dict]:
    """Lightweight introspection of which providers are active and why."""
    status = [
        {"key": "openverse", "label": "Openverse", "active": True, "requires_key": False},
        {"key": "local", "label": "Local Seed Assets", "active": True, "requires_key": False},
    ]
    for cls in _KEYED_PROVIDER_CLASSES:
        inst = cls()
        status.append({
            "key": inst.key,
            "label": inst.label,
            "active": bool(inst._key()),
            "requires_key": True,
        })
    return status


# ---------------------------------------------------------------------------
# Seed image bootstrap — generates a few placeholder images on first use so the
# whole chain runs offline with zero manual setup.
# ---------------------------------------------------------------------------

# (name, RGB color, label words baked into the filename for keyword matching)
_SEED_SPECS = (
    ("ocean_beach_blue", (40, 110, 180)),
    ("forest_green_nature", (40, 140, 70)),
    ("sunset_orange_sky", (220, 130, 50)),
    ("city_skyline_gray", (90, 95, 110)),
    ("abstract_purple_gradient", (120, 70, 170)),
)


def _ensure_seed_assets() -> None:
    """Create placeholder seed images under seed_assets/ if the dir is empty."""
    try:
        _SEED_DIR.mkdir(parents=True, exist_ok=True)
        has_image = any(
            p.suffix.lower() in _IMAGE_SUFFIXES for p in _SEED_DIR.glob("*") if p.is_file()
        )
        if has_image:
            return
        from PIL import Image, ImageDraw

        for name, color in _SEED_SPECS:
            img = Image.new("RGB", (1024, 768), color)
            draw = ImageDraw.Draw(img)
            label = name.replace("_", " ")
            # cheap visual marker so the placeholders aren't flat
            draw.rectangle([40, 40, 984, 728], outline=(255, 255, 255), width=6)
            draw.text((60, 60), label, fill=(255, 255, 255))
            img.save(_SEED_DIR / f"{name}.jpg", "JPEG", quality=85)
        logger.info(f"visual_asset: bootstrapped {len(_SEED_SPECS)} seed images at {_SEED_DIR}")
    except Exception as exc:  # never block the chain on seed generation
        logger.warning(f"visual_asset: seed bootstrap failed: {exc}")
