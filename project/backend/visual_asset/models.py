"""Shared data models for the Visual Asset Engine (图片供应链).

These pydantic models are the in-process contract between the provider layer,
the CAS asset store, the LicenseGuard, and the three agent tools
(visual_asset_search / fetch / prepare).

Design rules baked into the types:
- ``AssetCandidate`` carries ONLY a ``thumbnail_url`` + metadata — never raw
  original-image bytes. ``search`` returns these.
- ``StoredAsset`` describes bytes that have actually been downloaded into the
  content-addressed store (CAS) by ``fetch``.
- ``LicenseDecision`` is the verdict produced by the LicenseGuard at either the
  search gate (coarse filter) or the fetch gate (final审).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

# License clearance levels used across both guard gates.
#   cleared        -> license is known-permissive, may enter final delivery
#   candidate_only -> license unknown/ambiguous, usable for preview/ideas only
#   blocked        -> license forbids reuse, must not be fetched/delivered
LicenseStatus = Literal["cleared", "candidate_only", "blocked"]


class AssetCandidate(BaseModel):
    """A single search hit. Metadata + thumbnail only — NO original bytes."""

    asset_id: str = Field(description="Stable id within the provider, e.g. 'local:beach-01'.")
    provider: str = Field(description="Provider key, e.g. 'local', 'pexels'.")
    title: str = ""
    thumbnail_url: str = Field(
        description="Small preview URL or local file:// path. The ONLY image reference search returns.",
    )
    source_url: str = Field(default="", description="Canonical page / attribution URL.")
    download_url: str = Field(
        default="",
        description="Where fetch should pull the full bytes from (http(s):// or file://). Internal-ish.",
    )
    license: str = Field(default="unknown", description="Raw license string from the provider.")
    license_status: LicenseStatus = "candidate_only"
    author: str = ""
    width: int | None = None
    height: int | None = None
    mime_type: str = "image/jpeg"
    tags: list[str] = Field(default_factory=list)
    extra: dict[str, Any] = Field(default_factory=dict)


class StoredAsset(BaseModel):
    """An asset whose bytes now live in the content-addressed store."""

    content_hash: str = Field(description="sha256 (hex) of the file bytes — also the file stem.")
    relative_path: str = Field(description="Workspace-relative path, e.g. 'outputs/visual_assets/ab12...jpg'.")
    absolute_path: str
    size_bytes: int
    mime_type: str
    width: int | None = None
    height: int | None = None
    provider: str = ""
    source_url: str = ""
    license: str = "unknown"
    license_status: LicenseStatus = "candidate_only"
    candidate_only: bool = Field(
        default=False,
        description="True when license is unresolved — keep out of final delivery.",
    )
    title: str = ""
    author: str = ""


class LicenseDecision(BaseModel):
    """Verdict returned by the LicenseGuard for one candidate/asset."""

    status: LicenseStatus
    license: str
    reason: str = ""
    deliverable: bool = Field(
        default=False,
        description="True only when status == 'cleared' (safe for final hand-off).",
    )
