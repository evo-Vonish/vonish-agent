"""Tool Mode Registry — on-demand tool packs.

Infrequently-used, functionally-cohesive tools are grouped into "modes". Only the
CORE tools are always present in the system prompt + the model's function-calling
schema. A mode's tools are injected ONLY after the model loads that mode with the
`load_mode` tool. This keeps the always-resident prompt small and the tool menu
short (which also improves tool-selection accuracy).

The single gate is the effective enabled-tool set (see `effective_tools`): both the
per-tool prompt blocks and the API tool schemas key off it, so gating one gates both.

Each mode carries a DETAILED, model-facing `description`: this is what the model
reads in the always-resident mode menu to decide whether to load it. Keep them
concrete — say when to load it, what tasks it covers, what it unlocks, and when NOT
to load it (so the model does not over-load packs it does not need).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from core.logging import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class ToolMode:
    id: str
    title: str
    description: str
    tools: tuple[str, ...]


# ── Core tools: always available, never behind a mode ────────────────────────
CORE_TOOLS: frozenset[str] = frozenset(
    {
        # File ops
        "file_read", "write_to_file", "edit_file", "apply_patch", "delete_file",
        # Workspace basics
        "search_workspace", "glob_search", "list_directory", "create_directories", "snapshot", "open_artifact",
        # Execution
        "shell_command", "powershell", "cmd", "ipython",
        # Agent control
        "set_todo_list", "ask_user_question", "request_approval",
        # Skill gateway (lets the model pull any detailed manual on demand)
        "read_artifact_skill", "list_artifact_skills",
        # Basic web lookup (very common — quick search + read stay core)
        "web_search", "web_fetch",
        # The mode meta-tool itself
        "load_mode",
    }
)


# ── Modes: infrequently-used, cohesive tool packs ────────────────────────────
MODES: dict[str, ToolMode] = {
    "research": ToolMode(
        id="research",
        title="深度研究 / Research",
        description=(
            "Load whenever the user asks for research, deep research, investigation, 调研, 深度研究, "
            "research article, or multi-source evidence-backed work. Do not treat those as a single search. "
            "Use it for literature / market / policy / technical comparisons, current or news information, "
            "or preparing a sourced article/report. Unlocks a high-level "
            "`research` workflow tool, `deep_research` (full search -> crawl -> dedupe -> evidence pack with "
            "citations), and the low-level `research_search` / `research_fetch` / `research_status` for direct "
            "control. Loading it also turns on the Planner -> Searcher -> Evidence-Curator -> Skeptic -> Writer "
            "workflow discipline and the pointers to the deep-research-swarm and report-writing skills. If the "
            "user asks for a research article/report, gather evidence first, then create a written file. Do NOT "
            "load it for a single quick fact — the core web_search / web_fetch already cover quick lookups."
        ),
        tools=("research", "deep_research", "research_search", "research_fetch", "research_status"),
    ),
    "browser": ToolMode(
        id="browser",
        title="交互式浏览器 / Browser automation",
        description=(
            "Load when you must drive a real, rendered browser: interactive pages, filling forms, login-gated "
            "or heavily JS-rendered sites, clicking / scrolling / typing, inspecting live DOM or accessibility "
            "state, or capturing screenshots of a live UI. Unlocks `browser_open`, `browser_snapshot`, "
            "`browser_action`, `browser_close`, `browser_status`. Do NOT load it just to read an article's text "
            "— core `web_fetch`, or the `scrape` mode for structured/blocked pages, extract static content far "
            "faster and cheaper than opening a browser."
        ),
        tools=("browser_open", "browser_snapshot", "browser_action", "browser_close", "browser_status"),
    ),
    "deck": ToolMode(
        id="deck",
        title="演示文稿 / Presentations (PPTX)",
        description=(
            "Load whenever the user wants to create, edit, restyle, review, or roll back a slide deck / "
            "presentation (.pptx). Unlocks the PPT Artifact Engine: `list_presentation_options` (themes + "
            "layouts), `generate_presentation`, `patch_presentation` (element-level edits), "
            "`revert_presentation`, `analyze_reference_deck`, `review_presentation`, `experiment_svg_route`. "
            "Loading it also turns on the deck-building rules: design a visual system before generation, "
            "avoid default-looking typography/templates, avoid pure solid-colour backgrounds in polished decks, "
            "vary the per-slide layout, add designed cover/closing bookends, use photos/illustrations/charts/"
            "diagrams when they improve the deck, run validation + auto-repair, and patch a single element "
            "instead of regenerating. "
            "This mode is REQUIRED for any slide work — never hand-write python-pptx in ipython for decks."
        ),
        tools=(
            "list_presentation_options", "generate_presentation", "patch_presentation",
            "revert_presentation", "analyze_reference_deck", "review_presentation", "experiment_svg_route",
        ),
    ),
    "doc": ToolMode(
        id="doc",
        title="文档 / Documents (DOCX)",
        description=(
            "Load whenever the user wants to create a formatted Word document (.docx) — a report, memo, "
            "letter, whitepaper, or any polished prose deliverable. Unlocks the DOCX Artifact Engine: "
            "`list_document_options` (themes + section templates), `generate_document` (headings, "
            "paragraphs, bullets, three-line tables, inline images, charts-as-images, page-level visual "
            "layers, and CJK+Latin font split — the engine owns all typography/spacing), `patch_document` "
            "(CanvasPage-only visual adjustments), `review_document` (advisory quality review), and "
            "`revert_document` (restore an engine snapshot). "
            "Non-letter documents "
            "must have designed cover-page and closing-summary bookends; choose their semantic visual direction "
            "with design_variant (`editorial`, `dossier`, `technical`, or `gallery`) and use chapter-opener for "
            "major transitions. Plan a visual system and include figures/charts/tables "
            "where they clarify the work. REQUIRED for document work — never "
            "hand-write python-docx in ipython. Do NOT load it for slide decks (use `deck`) or "
            "spreadsheets (use `sheet`)."
        ),
        tools=("list_document_options", "generate_document", "patch_document", "review_document", "revert_document"),
    ),
    "sheet": ToolMode(
        id="sheet",
        title="表格 / Spreadsheets (XLSX)",
        description=(
            "Load whenever the user wants a real spreadsheet (.xlsx) — a data table, budget, model, "
            "report with computed columns/subtotals, charts, or conditional formatting. Unlocks the "
            "XLSX Artifact Engine: `list_spreadsheet_options` (themes) and `generate_workbook`, which "
            "writes real Excel FORMULAS (never Python-precomputed numbers), validates them (error "
            "values / circular refs / cross-sheet validity / incompatible functions) + auto-repairs, "
            "and reports deliverable. REQUIRED for spreadsheet work — never hand-write openpyxl in "
            "ipython. Do NOT load it for prose documents (use `doc`) or slide decks (use `deck`)."
        ),
        tools=("list_spreadsheet_options", "generate_workbook", "patch_spreadsheet", "revert_workbook"),
    ),
    "visual": ToolMode(
        id="visual",
        title="图片供应链 / Visual assets",
        description=(
            "Load when you need to source, download, generate, or prepare images for a deliverable (a deck "
            "cover, a document illustration, a hero image). Unlocks `image_search` / `visual_asset_search` "
            "(returns thumbnails + license status from Openverse plus local fallback with zero API key), "
            "`visual_asset_fetch` (downloads the chosen image into the "
            "content-addressed store with a license check), `visual_asset_prepare` (resize / crop / darken "
            "via Pillow), and `image_generate` (synthesize a NEW image from a text prompt via Zhipu "
            "GLM-Image — use when search can't find it, or for original posters/illustrations, incl. exact "
            "CN/EN text rendering). Do NOT load it to look at an image the user already provided — those "
            "images are examined directly in your reasoning, not fetched."
        ),
        tools=("image_search", "visual_asset_search", "visual_asset_fetch", "visual_asset_prepare", "image_generate"),
    ),
    "git": ToolMode(
        id="git",
        title="版本管理 / Version control",
        description=(
            "Load when the task involves inspecting or recording repository history: reviewing changes before "
            "a summary or commit, diffing the working tree / a file / a commit, blaming or logging who changed "
            "what and when, or creating an agent checkpoint in the shadow timeline. Unlocks `git_status`, "
            "`git_diff`, `git_history`, `git_checkpoint`. Do NOT load it for ordinary file edits — the core "
            "edit_file / apply_patch / write_to_file already return a diff of what changed."
        ),
        tools=("git_status", "git_diff", "git_history", "git_checkpoint"),
    ),
    "scrape": ToolMode(
        id="scrape",
        title="网页结构化抓取 / Web scraping",
        description=(
            "Load when you need structured extraction from web pages beyond plain main-text: specific fields "
            "via CSS/XPath selectors, clean ad-stripped reader content, or fetching pages that block normal "
            "requests (anti-bot / Cloudflare) or require JS rendering. Unlocks `web_scrape` (HTTP -> render -> "
            "stealth tiers; reader / extract / raw modes). For a quick, plain main-text read of an ordinary "
            "page, the core `web_fetch` is enough — reserve this mode for selector extraction or blocked/dynamic pages."
        ),
        tools=("web_scrape",),
    ),
    "recall": ToolMode(
        id="recall",
        title="上下文召回 / Deep context recall",
        description=(
            "Auto-loads once the conversation grows long and earlier content has been compressed; you may also "
            "load it manually before a final synthesis, cross-source citation, a large refactor, or complex "
            "debugging where exact earlier detail matters. Unlocks `context_map`, `custom_context_recall`, "
            "`focus_tool_results`, `expand_tool_result`, `recall_maximum`, `CRAZY_for_tool_results`, "
            "`pin_memory`, `unpin_memory`. Loading it also turns on the context-budget, compression-awareness, "
            "and recall-policy guidance. In a short, fresh conversation you do not need it."
        ),
        tools=(
            "context_map", "custom_context_recall", "focus_tool_results", "expand_tool_result",
            "recall_maximum", "CRAZY_for_tool_results", "pin_memory", "unpin_memory",
        ),
    ),
    "memory": ToolMode(
        id="memory",
        title="长期记忆与知识资产 / Memory OS",
        description=(
            "Load when the user explicitly asks to remember/forget/revise durable facts, inspect "
            "cross-conversation memory, manage reusable Skills, use the TencentDB asset Loadout, "
            "query a team Wiki/CodeGraph, or diagnose the memory platform. Unlocks canonical "
            "user-memory tools plus governed TencentDB Skill, ACL asset and read-only Knowledge "
            "tools. Persistent writes/deletes require confirmation. Do NOT load merely because a "
            "normal answer may benefit from automatic recall; ContextBuilder already performs "
            "bounded recall and treats it as untrusted data."
        ),
        tools=(
            "remember_user_memory", "recall_user_memory", "revise_user_memory",
            "forget_user_memory", "memory_skill_read", "memory_skill_write",
            "memory_assets", "memory_knowledge", "memory_platform_status",
        ),
    ),
}


# ── Surface preloads: packs auto-loaded for a UI surface's conversations ─────
# The design workspace constantly sources/generates imagery for its pages
# (hero images, illustrations, posters — incl. exact CN/EN text rendering via
# image_generate), so design conversations carry the visual pack from turn one.
# Preloading at conversation start also means the prompt prefix is stable from
# the FIRST turn — no mid-conversation load_mode cache bust for the common case.
SURFACE_PRELOADS: dict[str, tuple[str, ...]] = {"design": ("visual",)}


def effective_tools(loaded_mode_ids: set[str] | list[str], globally_enabled: set[str]) -> list[str]:
    """The tools actually exposed this turn = core + loaded modes, intersected with the
    global enable/disable config (a mode never re-enables a globally-disabled tool)."""
    tools: set[str] = set(CORE_TOOLS)
    for mid in loaded_mode_ids:
        mode = MODES.get(mid)
        if mode:
            tools.update(mode.tools)
    return sorted(t for t in tools if t in globally_enabled)


def render_mode_menu(loaded_mode_ids: set[str] | list[str] | None = None) -> str:
    """The always-resident menu the model reads to decide what to load.

    NOTE: this is intentionally a CONSTANT (loaded state is NOT baked in). The
    menu sits early in the system prompt, before the big tool-block section, so
    inlining per-conversation [LOADED] markers here used to bust ~57% of the KV
    cache prefix on every load_mode. Which packs are currently loaded is a
    volatile fact and is surfaced at the message TAIL instead (see
    agent.tail_reminders), keeping this menu byte-stable and cache-friendly.
    """
    lines = [
        "Tool modes (on-demand tool packs):",
        "- The tools listed under a mode below are NOT available until you load that mode with "
        "load_mode(mode_id). Loading injects the mode's tools + guidance into your context for the rest of "
        "the conversation. Load a mode as soon as you realise the task needs it; do not load packs you do "
        "not need (loading is idempotent — re-loading an already-loaded pack is a harmless no-op). Core "
        "tools (files, shell, ipython, web_search/web_fetch, todo, skills) are always available. Which packs "
        "are currently loaded is shown in the runtime-status note at the end of the conversation.",
    ]
    for mode in MODES.values():
        lines.append(f"- {mode.id} — {mode.title}: {mode.description}")
    return "\n".join(lines)


# ── Per-conversation loaded state ─────────────────────────────────────────────
# In-memory dict is a cache; the durable copy is a sidecar JSON next to the other
# per-conversation runtime state (workspace/<conv>/.agent/, same place as todo.json),
# so "loading is sticky for the rest of the conversation" survives backend restarts.
_loaded_modes: dict[str, set[str]] = {}
_hydrated: set[str] = set()


def _modes_file(key: str) -> Path:
    from core.config import settings

    return Path(settings.workspace_root) / key / ".agent" / "loaded_modes.json"


def _hydrate(key: str) -> set[str]:
    """Lazy-read the persisted mode set once per process; memory dict is the cache."""
    current = _loaded_modes.setdefault(key, set())
    if key in _hydrated:
        return current
    _hydrated.add(key)
    try:
        path = _modes_file(key)
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            persisted = data.get("modes", [])
            current.update(m for m in persisted if m in MODES)
    except Exception as e:
        logger.warning(f"Failed to read persisted tool modes for '{key}': {e}")
    return current


def _persist(key: str, current: set[str]) -> None:
    """Write-through the loaded-mode set; a failed write only loses restart stickiness."""
    try:
        path = _modes_file(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {"modes": sorted(current), "updated_at": datetime.now(timezone.utc).isoformat()},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    except Exception as e:
        logger.warning(f"Failed to persist tool modes for '{key}': {e}")


def get_loaded_modes(conversation_id: str) -> set[str]:
    return set(_hydrate(conversation_id or "default"))


def load_modes(conversation_id: str, mode_ids: list[str]) -> dict:
    """Mark one or more modes loaded for a conversation. Returns what changed."""
    key = conversation_id or "default"
    current = _hydrate(key)
    newly: list[str] = []
    unknown: list[str] = []
    for mid in mode_ids:
        if mid in MODES:
            if mid not in current:
                newly.append(mid)
            current.add(mid)
        else:
            unknown.append(mid)
    if newly:
        _persist(key, current)
    return {"loaded": sorted(current), "newly_loaded": newly, "unknown": unknown}


def unload_mode(conversation_id: str, mode_id: str) -> None:
    key = conversation_id or "default"
    current = _hydrate(key)
    if mode_id in current:
        current.discard(mode_id)
        _persist(key, current)


def clear_modes(conversation_id: str) -> None:
    """Drop all loaded-mode state for a conversation (call on conversation deletion).

    Pops the in-memory caches and best-effort deletes the sidecar file so a later
    conversation reusing the id never inherits stale modes. Failures degrade to a
    warning — conversation deletion must not be blocked by this cleanup."""
    key = conversation_id or "default"
    _loaded_modes.pop(key, None)
    _hydrated.discard(key)
    try:
        path = _modes_file(key)
        if path.exists():
            path.unlink()
    except Exception as e:
        logger.warning(f"Failed to remove persisted tool modes for '{key}': {e}")
