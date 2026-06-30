"""LicenseGuard — the two-gate license check for the Visual Asset Engine.

Two gates, by design:
1. SEARCH gate (coarse filter): runs in visual_asset_search to pre-tag every
   candidate's ``license_status`` so the model can prefer cleared results.
2. FETCH gate (final审): runs in visual_asset_fetch right before bytes are
   written to the CAS. If the license is unknown/ambiguous the asset is still
   stored but flagged ``candidate_only`` so it never silently enters a final
   deliverable.

This MVP uses a simple, transparent rule table over normalized license strings.
It deliberately fails CLOSED: anything it does not positively recognize as a
permissive/public license becomes ``candidate_only`` (not ``cleared``).
"""

from __future__ import annotations

from .models import LicenseDecision, LicenseStatus

# Substrings that, when present in a normalized license string, mark it as a
# known-permissive / safe-for-reuse license. Kept intentionally small and
# auditable for the MVP.
_CLEARED_MARKERS: tuple[str, ...] = (
    "cc0",
    "public domain",
    "publicdomain",
    "pdm",  # CC Public Domain Mark
    "pexels",  # Pexels License (free to use)
    "pixabay",  # Pixabay License (free to use)
    "unsplash",  # Unsplash License (free to use)
    "cc-by",
    "cc by",
    "creativecommons by",
    "apache-2",
    "mit",
    "local-seed",  # our own bundled seed assets are explicitly reuse-cleared
)

# Substrings that hard-block reuse even if other markers appear.
_BLOCKED_MARKERS: tuple[str, ...] = (
    "all rights reserved",
    "rights reserved",
    "noncommercial",
    "non-commercial",
    "editorial",  # 'editorial use only' / 'editorial license' — no commercial reuse
    "rights-managed",
    "getty",
    "copyright",
    "proprietary",
)

# Short CC restriction tokens that must match as WORD TOKENS, not bare
# substrings (otherwise 'nd' would falsely match inside 've-nd-or', etc.).
import re as _re

_BLOCKED_TOKENS = _re.compile(r"(?<![a-z])(nc|nd)(?![a-z])")


def _normalize(license_str: str) -> str:
    return (license_str or "").strip().lower()


class LicenseGuard:
    """Stateless rule-based license clearance check (two gates share one impl)."""

    def evaluate(self, license_str: str) -> LicenseDecision:
        """Classify a single raw license string into a LicenseDecision."""
        norm = _normalize(license_str)
        if not norm or norm in {"unknown", "n/a", "none"}:
            return LicenseDecision(
                status="candidate_only",
                license=license_str or "unknown",
                reason="License unknown/unspecified — usable for preview only, not final delivery.",
                deliverable=False,
            )

        # Hard blocks win first.
        for marker in _BLOCKED_MARKERS:
            if marker in norm:
                return LicenseDecision(
                    status="blocked",
                    license=license_str,
                    reason=f"License contains restricted term '{marker}'; reuse not permitted.",
                    deliverable=False,
                )
        token_match = _BLOCKED_TOKENS.search(norm)
        if token_match:
            return LicenseDecision(
                status="blocked",
                license=license_str,
                reason=f"License has CC restriction token '{token_match.group(0)}' "
                       "(NonCommercial/NoDerivatives); reuse not permitted.",
                deliverable=False,
            )

        for marker in _CLEARED_MARKERS:
            if marker in norm:
                return LicenseDecision(
                    status="cleared",
                    license=license_str,
                    reason=f"Recognized permissive license ('{marker}').",
                    deliverable=True,
                )

        # Recognized-but-uncertain -> fail closed to candidate_only.
        return LicenseDecision(
            status="candidate_only",
            license=license_str,
            reason="License not recognized as clearly permissive — treated as candidate only.",
            deliverable=False,
        )

    def search_gate(self, license_str: str) -> LicenseStatus:
        """Coarse filter for visual_asset_search: return just the status tag."""
        return self.evaluate(license_str).status

    def fetch_gate(self, license_str: str) -> LicenseDecision:
        """Final审 for visual_asset_fetch: full decision incl. deliverability."""
        return self.evaluate(license_str)
