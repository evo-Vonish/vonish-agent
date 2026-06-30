"""Visual Asset Engine (图片供应链) — local-first, in-process image supply chain.

A standalone module that gives the agent a license-aware way to source images:

    visual_asset_search   find candidates (thumbnail + metadata only, no bytes)
    visual_asset_fetch    download a chosen candidate into the CAS asset store
    visual_asset_prepare  crop / scale / darken a stored asset with Pillow

MVP is local-first and zero-key: ``LocalAssetProvider`` serves bundled seed
images and any ``<workspace>/assets/`` files, so the whole chain runs offline.
External providers (Pexels / Pixabay / Openverse) are interface stubs that only
activate when their .env key is present (see providers.available_providers).

A 4th tool, ``visual_asset_inspect`` (feed an image into model context), is
deferred — the tool-result->context path is text-only and needs a vision path.
"""

from __future__ import annotations

from .license_guard import LicenseGuard
from .models import AssetCandidate, LicenseDecision, StoredAsset
from .providers import (
    ImageProvider,
    LocalAssetProvider,
    ProviderNotConfigured,
    available_providers,
    provider_status,
)
from .store import AssetStore
from .tools import visual_asset_fetch, visual_asset_prepare, visual_asset_search

__all__ = [
    "AssetCandidate",
    "StoredAsset",
    "LicenseDecision",
    "LicenseGuard",
    "AssetStore",
    "ImageProvider",
    "LocalAssetProvider",
    "ProviderNotConfigured",
    "available_providers",
    "provider_status",
    "visual_asset_search",
    "visual_asset_fetch",
    "visual_asset_prepare",
]
