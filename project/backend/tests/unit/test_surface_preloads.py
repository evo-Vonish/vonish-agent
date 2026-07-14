"""Surface preloads — packs auto-loaded for a UI surface's conversations.

The design surface preloads the visual pack (image sourcing + text-to-image)
from turn one. Pure-constant tests: no filesystem, no endpoint client.
"""
from agent.mode_registry import CORE_TOOLS, MODES, SURFACE_PRELOADS, effective_tools


def test_design_surface_preloads_visual_pack() -> None:
    assert SURFACE_PRELOADS["design"] == ("visual",)


def test_every_preloaded_pack_exists() -> None:
    for surface, packs in SURFACE_PRELOADS.items():
        for pack in packs:
            assert pack in MODES, f"surface '{surface}' preloads unknown pack '{pack}'"


def test_effective_tools_unlock_image_generation_for_design() -> None:
    enabled = set(CORE_TOOLS) | set(MODES["visual"].tools)
    tools = effective_tools({"visual"}, enabled)
    assert "image_generate" in tools
    assert "visual_asset_fetch" in tools
    # core stays present alongside the pack
    assert "file_read" in tools


def test_preload_never_leaks_into_other_surfaces() -> None:
    # Only 'design' has a preload today — chat/build conversations must start
    # with the bare core set (packs load on demand via load_mode).
    assert set(SURFACE_PRELOADS.keys()) == {"design"}
