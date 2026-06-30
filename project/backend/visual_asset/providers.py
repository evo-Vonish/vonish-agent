"""Image providers for the Visual Asset Engine.

Provider model
--------------
``ImageProvider`` is the interface every source implements. A provider does two
things and nothing else:
- ``search(query, ...)`` -> list[AssetCandidate]  (metadata + thumbnail only)
- ``download(candidate)`` -> raw bytes            (only called by fetch)

Activation
----------
External providers (Pexels / Pixabay / Openverse) are only *activated* when
their API key is present in settings (.env). ``available_providers()`` reads
``settings`` and returns the live set. In this MVP the external providers are
interface stubs: they declare how they'd be keyed and activated, but raise
``ProviderNotConfigured`` if actually called, because wiring real HTTP calls is
explicitly out of scope for the骨架 phase.

The local-first default is ``LocalAssetProvider`` — zero key, fully offline.
"""

from __future__ import annotations

import abc
from pathlib import Path
from typing import Iterable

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


class OpenverseProvider(_ExternalProviderStub):
    key = "openverse"
    label = "Openverse"
    settings_attr = "visual_asset_openverse_key"


# All key-gated external providers, in priority order.
_EXTERNAL_PROVIDER_CLASSES: tuple[type[_ExternalProviderStub], ...] = (
    PexelsProvider,
    PixabayProvider,
    OpenverseProvider,
)


def available_providers(workspace_root: str | Path | None = None) -> list[ImageProvider]:
    """Return the live provider set: local always on + key-activated externals."""
    providers: list[ImageProvider] = [LocalAssetProvider(workspace_root)]
    for cls in _EXTERNAL_PROVIDER_CLASSES:
        inst = cls()
        if inst._key():  # only activate when the .env key is present
            providers.append(inst)
            logger.info(f"visual_asset: activated external provider '{inst.key}' (key present)")
    return providers


def provider_status() -> list[dict]:
    """Lightweight introspection of which providers are active and why."""
    status = [{"key": "local", "label": "Local Seed Assets", "active": True, "requires_key": False}]
    for cls in _EXTERNAL_PROVIDER_CLASSES:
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
