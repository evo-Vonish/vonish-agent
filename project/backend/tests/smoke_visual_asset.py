"""Smoke test for the Visual Asset Engine (图片供应链) MVP skeleton.

Runs the full local-first chain end to end with the bundled seed library:

    visual_asset_search  ->  visual_asset_fetch  ->  visual_asset_prepare

Asserts each step reports success and that bytes land in the CAS store.

Run directly with the backend venv (Windows):

    cd project/backend
    .venv/Scripts/python.exe tests/smoke_visual_asset.py

It also works under pytest (``test_visual_asset_chain``).
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

# Allow running as a bare script: ensure the backend dir is importable.
_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from visual_asset import (  # noqa: E402
    provider_status,
    visual_asset_fetch,
    visual_asset_prepare,
    visual_asset_search,
)


def run_chain(workspace_root: str) -> dict:
    """Run search -> fetch -> prepare and return a small result summary."""
    # 1. SEARCH — should return thumbnails + metadata only, never bytes.
    search = visual_asset_search("ocean beach blue", workspace_root=workspace_root, limit=5)
    assert search["success"] is True, f"search failed: {search}"
    assert search["count"] >= 1, f"search returned no candidates: {search}"
    first = search["candidates"][0]
    assert "thumbnail_url" in first and first["thumbnail_url"], "candidate missing thumbnail_url"
    # Hard rule: the model-facing candidate view must not leak raw bytes/download src.
    assert "download_url" not in first, "search leaked download_url (should be thumbnail-only)"
    assert "data" not in first and "bytes" not in first, "search leaked raw bytes"
    assert first["license_status"] == "cleared", f"seed assets should be cleared: {first}"
    asset_id = first["asset_id"]

    # 2. FETCH — first download of bytes into the content-addressed store.
    fetch = visual_asset_fetch(asset_id, workspace_root=workspace_root, query="ocean beach blue")
    assert fetch["success"] is True, f"fetch failed: {fetch}"
    assert fetch["content_hash"], "fetch missing content_hash"
    stored_path = Path(workspace_root) / fetch["path"]
    assert stored_path.is_file(), f"fetched file not on disk: {stored_path}"
    assert fetch["size_bytes"] > 0, "fetched 0 bytes"
    assert fetch["license_status"] == "cleared" and fetch["candidate_only"] is False

    # 2b. FETCH again — must dedup (same content hash, deduped=True).
    fetch2 = visual_asset_fetch(asset_id, workspace_root=workspace_root, query="ocean beach blue")
    assert fetch2["success"] is True and fetch2["content_hash"] == fetch["content_hash"]
    assert fetch2["deduped"] is True, "second fetch of identical content should dedup"

    # 3. PREPARE — crop/scale + darken with Pillow.
    prepare = visual_asset_prepare(
        fetch["path"], workspace_root=workspace_root, width=640, height=360, fit="cover", darken=0.35
    )
    assert prepare["success"] is True, f"prepare failed: {prepare}"
    assert prepare["width"] == 640 and prepare["height"] == 360, f"prepare size wrong: {prepare}"
    prepared_path = Path(workspace_root) / prepare["path"]
    assert prepared_path.is_file(), f"prepared file not on disk: {prepared_path}"

    return {"search": search, "fetch": fetch, "prepare": prepare}


def test_visual_asset_chain(tmp_path) -> None:  # pytest entrypoint
    run_chain(str(tmp_path))


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="va_smoke_") as ws:
        print(f"[visual_asset smoke] workspace = {ws}")
        print(f"[visual_asset smoke] providers = {provider_status()}")
        out = run_chain(ws)
        s, f, p = out["search"], out["fetch"], out["prepare"]
        print(f"[1/3] search  : count={s['count']} license_summary={s['license_summary']}")
        print(f"[2/3] fetch   : path={f['path']} hash={f['content_hash'][:12]} "
              f"size={f['size_bytes']}B status={f['license_status']}")
        print(f"[3/3] prepare : path={p['path']} {p['width']}x{p['height']} "
              f"size={p['size_bytes']}B ops={p['operations']}")
        print("[visual_asset smoke] PASS - full chain succeeded.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
