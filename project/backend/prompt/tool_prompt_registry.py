"""Tool Prompt Registry — maps enabled tools to PromptBlocks."""
from __future__ import annotations

from prompt.prompt_blocks import PromptBlock, BLOCK_TYPE_PRIORITY


class ToolPromptRegistry:
    """Registry that generates prompt blocks for enabled tools."""

    TOOL_PROMPTS: dict[str, dict] = {
        "web_scrape": {
            "intro": (
                "## Tool: web_scrape\n"
                "Fetch a page with Scrapling and return structured content for in-app reading or data extraction.\n"
                "Modes:\n"
                "- reader (default): clean reading view — title, byline, main text, ordered blocks, de-duplicated images & links, ads/nav stripped, plus ready-to-render markdown. Use for the 'open a link inside the app' reading experience and whenever the user wants a page cleaned up / laid out by AI.\n"
                "- extract: pass selectors={name: css}; returns the text each CSS selector matches (supports ::text and ::attr(href)). Use to scrape specific fields.\n"
                "- raw: cleaned full-page text only.\n"
                "Tiers — escalate only when needed, each is slower:\n"
                "- default = fast HTTP, no browser; good for most articles/blogs/docs.\n"
                "- render=true = render JavaScript (SPA / content loaded by JS).\n"
                "- stealth=true = bypass anti-bot / Cloudflare (HTTP 0 / 403 blocks).\n"
                "Prefer web_scrape over web_fetch when you need CSS-selector extraction, a reader view with images/links, or to get past anti-bot blocks. The full reader text is stored and returned via content_ref like web_fetch.\n"
            ),
        },
        "file_read": {
            "intro": (
                "## Tool: file_read\n"
                "Read a workspace file. This is the canonical file-reading tool (the model-facing name is file_read).\n"
                "Rules:\n"
                "- Read a file before you edit it. Never build an edit from memory or assumption.\n"
                "- Large files are returned with line numbers and paging; pass start_line/max_lines to read only the region you need.\n"
                "- To find where something lives across many files, run search_workspace first, then file_read the specific lines.\n"
                "- pdf/docx/xlsx/pptx are UNPACKED for you into structured JSON — text, tables (rows/spans), charts (series/values), slides, shapes, speaker notes, animations, cell formulas, and image metadata — each tagged with its source location. Just file_read the file; the result IS the parsed structure.\n"
                "- NEVER hand-extract these formats yourself: do NOT open them via ipython / python-pptx / python-docx / openpyxl / PyMuPDF to walk shapes or pull text. file_read already did it, more completely and with provenance. Use ipython only to further process data you already file_read.\n"
                "- Text is decoded as utf-8/utf-8-sig/gbk/gb18030 automatically (see metadata.encoding); for raw binary request encoding=base64.\n"
            ),
        },
        "edit_file": {
            "intro": (
                "## Tool: edit_file\n"
                "Make ONE precise change to an EXISTING file via exact string replace (old_string -> new_string).\n"
                "Rules:\n"
                "- Read the file with file_read first; old_string must match the current file exactly, including whitespace and indentation.\n"
                "- old_string must be UNIQUE in the file. If it matches zero or several places the call fails — add surrounding context until it is unique.\n"
                "- One file, one edit per call. For a brand-new file use write_to_file; to change many files at once use apply_patch.\n"
                "- The result already returns a unified diff, so you do not need to re-read the file just to confirm the edit landed.\n"
            ),
        },
        "write_to_file": {
            "intro": (
                "## Tool: write_to_file\n"
                "Create a new file, or fully OVERWRITE an existing one, with the complete content you provide.\n"
                "Rules:\n"
                "- Use for new files or a full rewrite. To change part of an existing file use edit_file instead — write_to_file replaces the whole file with no merge.\n"
                "- Provide the entire final content; anything omitted is lost.\n"
                "- Files are written as UTF-8. Paths are relative to the workspace.\n"
            ),
        },
        "apply_patch": {
            "intro": (
                "## Tool: apply_patch\n"
                "Apply a unified-diff patch across one or more files in a single transaction.\n"
                "Rules:\n"
                "- Use when you need to touch several files or several hunks at once; for a single precise change prefer edit_file.\n"
                "- Hunks are located by their context lines, so the patch context must match the current file. If any hunk fails to apply, the whole patch is rolled back.\n"
                "- The result returns the applied diff.\n"
            ),
        },
        "delete_file": {
            "intro": (
                "## Tool: delete_file\n"
                "Delete a single workspace file. This is destructive, irreversible, and requires confirmation.\n"
                "Rules:\n"
                "- Only deletes a regular file inside the workspace — not directories, not the workspace root or system folders.\n"
            ),
        },
        "list_directory": {
            "intro": (
                "## Tool: list_directory\n"
                "List files and subdirectories of a workspace directory.\n"
                "Rules:\n"
                "- Use to discover layout before reading. Set recursive=true to walk the whole tree.\n"
                "- Paths are relative to the workspace root.\n"
            ),
        },
        "create_directories": {
            "intro": (
                "## Tool: create_directories\n"
                "Create one or more directories (batch), cross-platform safe.\n"
                "Rules:\n"
                "- Prefer this over shell mkdir, especially on Windows. Pass a list of relative paths; parent directories are created as needed.\n"
            ),
        },
        "search_workspace": {
            "intro": (
                "## Tool: search_workspace\n"
                "Search file contents across the workspace (literal or regex) with surrounding context.\n"
                "Rules:\n"
                "- Use this to locate code, config, symbols, or errors BEFORE reading whole files — then file_read the exact lines it points to.\n"
                "- Narrow with include_globs/exclude_globs; results are capped by max_results.\n"
            ),
        },
        "snapshot": {
            "intro": (
                "## Tool: snapshot\n"
                "Capture a snapshot of the workspace file tree (paths, sizes, modified times) to compare before/after code execution.\n"
            ),
        },
        "shell_command": {
            "intro": (
                "## Tool: shell_command\n"
                "Execute a command in the workspace. This is a compatibility wrapper; on Windows it defaults to PowerShell.\n"
                "Rules:\n"
                "- Commands run in the conversation workspace directory.\n"
                "- Prefer the dedicated `powershell` tool for normal Windows command work.\n"
                "- Pass shell='cmd' or use the dedicated `cmd` tool only for .bat/.cmd scripts, percent-variable syntax, or legacy CMD commands.\n"
                "- Output is truncated (stdout/stderr limit).\n"
                "- Avoid destructive commands. Use with caution.\n"
                "- On Windows, use PowerShell syntax such as Get-ChildItem; do not use Unix-only commands like ls -la or Bash brace expansion.\n"
                "- A failed command is a normal tool result. Read stderr/hint, change strategy, and continue instead of treating it as workflow failure.\n"
            ),
        },
        "powershell": {
            "intro": (
                "## Tool: powershell\n"
                "Execute a Windows PowerShell command directly through powershell.exe with UTF-8 output.\n"
                "Rules:\n"
                "- Use this as the default command tool on Windows.\n"
                "- Prefer native PowerShell cmdlets: Get-ChildItem, Get-Content -Encoding UTF8, Select-String, Test-Path, Remove-Item, Copy-Item, Move-Item.\n"
                "- Use explicit paths and quote paths containing spaces.\n"
                "- For .bat/.cmd scripts or percent variables like %CD%, use the `cmd` tool instead.\n"
                "- A non-zero exit code is a normal tool result. Read stderr/hint and continue with a corrected command.\n"
            ),
        },
        "cmd": {
            "intro": (
                "## Tool: cmd\n"
                "Execute a Windows CMD command through cmd.exe.\n"
                "Rules:\n"
                "- Use this for .bat/.cmd scripts, legacy commands, and CMD percent-variable syntax.\n"
                "- For normal filesystem/process work, prefer `powershell`.\n"
                "- Use `&&`/`||` carefully; keep commands short and inspect stderr on failure.\n"
                "- A non-zero exit code is a normal tool result. Read stderr/hint and continue with a corrected command.\n"
            ),
        },
        "ipython": {
            "intro": (
                "## Tool: ipython\n"
                "Execute Python code in a persistent IPython kernel bound to the workspace.\n"
                "Session modes: continue (default, variables persist), new, reset, ephemeral.\n"
                "Rules:\n"
                "- Variable state persists across calls in continue mode.\n"
                "- Use outputs/ directory for generated files.\n"
                "- Matplotlib charts are saved to outputs/.\n"
                "- Do not use subprocess or network calls (sandboxed).\n"
            ),
        },
        "open_artifact": {
            "intro": (
                "## Tool: open_artifact\n"
                "Open a generated or modified workspace file in the user's right-side Workbench preview/editor.\n"
                "Use after creating deliverables such as reports, PDFs, PPTX, DOCX, XLSX, HTML pages, images, or code files.\n"
                "This is a handoff tool: it lets the user inspect the artifact, select text/elements/pages/ranges, quote them into the composer, and request targeted edits.\n"
                "Call it with the relative workspace path after the file exists; then briefly tell the user what was opened.\n"
                "If it reports missing file, do not retry the same path blindly. List the output directory, resolve the actual path/name, then open the existing artifact.\n"
            ),
        },
        "list_artifact_skills": {
            "intro": (
                "## Tool: list_artifact_skills\n"
                "List bundled production skills: artifact deliverables (DOCX/XLSX/PDF/PPTX) and research workflow skills.\n"
                "Use when planning polished files or evidence-heavy research and you need to confirm available skill files.\n"
            ),
        },
        "read_artifact_skill": {
            "intro": (
                "## Tool: read_artifact_skill\n"
                "Read bundled production skill instructions. It supports artifact skills (pdf; docx/xlsx/pptx are native engines and return guidance if requested) and research skills (deep-research-swarm, report-writing, research-advisor).\n"
                "Mandatory before creating or heavily editing polished deliverables. For complex research, read deep-research-swarm; for written reports, read report-writing; for research-system critique, read research-advisor.\n"
                "Choose the skill matching the target output or workflow.\n"
                "Default files include SKILL.md, procedure.yaml, validators.yaml, and design_tokens.yaml; include_shared also loads Artifact Plan, Priority System, Visual Review, and Context Recall guidance.\n"
                "For research skills, files may include markdown references and style guides instead of artifact YAML files. After reading, follow the skill's procedure graph, P0/P1 gates, visual review/research checks, and recall checkpoints. If a referenced CLI or route file is missing, adapt using available tools and clearly avoid pretending it ran.\n"
            ),
        },
        "web_fetch": {
            "intro": (
                "## Tool: web_fetch\n"
                "Deep-fetch and analyze a web page.\n"
                "Extracts: main content (text/markdown), frontend source (buttons, forms, "
                "interactive elements), page resources.\n"
                "Modes: auto (default), static (HTTP), dynamic (browser render for SPA).\n"
            ),
        },
        "web_search": {
            "intro": (
                "## Tool: web_search\n"
                "Deprecated compatibility wrapper. Prefer research_search.\n"
            ),
        },
        "research_search": {
            "intro": (
                "## Tool: research_search\n"
                "Use for web search. It routes intent, searches multiple engines, cleans URLs, ranks quality, and deduplicates.\n"
                "Returns compact snippets only. It is NOT a complete research workflow by itself. If the user asked for research / deep research / research article, follow with research/deep_research and evidence synthesis instead of stopping here.\n"
                "If downstream fetch/extract fails repeatedly, stop retrying the same query path and summarize available successful evidence.\n"
            ),
        },
        "research": {
            "intro": (
                "## Tool: research\n"
                "High-level research workflow over the existing search/fetch/evidence pipeline.\n"
                "Use it whenever the user says research / deep research / investigate / 调研 / 深度研究, or when several independent sources and citations are needed.\n"
                "This tool gathers evidence; it does NOT by itself write final files. If the user asked for a research article/report/研究文章/研究报告, you must continue after this tool and create the written artifact, defaulting to Markdown plus DOCX when no exact format is specified.\n"
                "For methodology, first call read_artifact_skill with skill='deep-research-swarm'. For a research article/report deliverable, also read skill='report-writing' before drafting.\n"
                "Browser tools are allowed only as auxiliary evidence collection: use them for rendered/interactive pages, DOM/screenshot verification, forms, or user-requested live inspection. They are not required for ordinary research.\n"
                "Do not repeatedly call low-level fetch tools after research failures; use warnings/gaps/content_refs and proceed with limitations or ask the user.\n"
            ),
        },
        "research_fetch": {
            "intro": (
                "## Tool: research_fetch\n"
                "Fetch one URL through Research Core. It returns summary + content_ref + content_hash, not full page text.\n"
                "Use content_ref as evidence reference; do not ask for full page text unless required.\n"
                "Empty text, 403/404/timeout, or extraction failure is normal web noise. Do not retry the same domain more than once; skip it and use another source.\n"
            ),
        },
        "deep_research": {
            "intro": (
                "## Tool: deep_research\n"
                "Run the full research pipeline: search, crawl, dedupe, evidence pack, and compact source refs.\n"
                "Use for research requests, current events, broad research questions, or when citations/evidence are needed. This is the right direction when the user says research instead of ordinary search.\n"
                "Results are budget-protected: use evidence_pack and content_refs rather than full page bodies.\n"
                "If this tool returns a degraded/skipped or HTTP error result, do not loop through research_fetch/web_fetch repeatedly. Use partial sources, state limitations, or ask the user.\n"
            ),
        },
        "research_status": {
            "intro": (
                "## Tool: research_status\n"
                "Check Research Core service and pipeline health before diagnosing web research failures. The status includes service_alive, search_ok, fetch_ok, extract_ok, and result_store_ok.\n"
            ),
        },
        "browser_status": {
            "intro": (
                "## Tool: browser_status\n"
                "Check the local Browser Runtime before interactive browser automation or when browser actions fail.\n"
                "Use browser tools only when a rendered page, DOM snapshot, clicking, typing, scrolling, screenshot, download, visual verification, or user-requested live inspection is required. For ordinary source lookup, prefer research/research_search/research_fetch.\n"
            ),
        },
        "browser_open": {
            "intro": (
                "## Tool: browser_open\n"
                "Open a URL in the local Browser Runtime and create a browser session. Save session_id/page_id from the result.\n"
                "The browser always runs headless; the user sees the page mirrored in the Workbench browser tab.\n"
                "After opening, call browser_snapshot to inspect available elements before choosing actions.\n"
            ),
        },
        "browser_snapshot": {
            "intro": (
                "## Tool: browser_snapshot\n"
                "Capture a compact snapshot of the current browser page: title, URL, viewport, interactive elements, accessibility data, screenshot references, and change state.\n"
                "Use element ids from the snapshot when calling browser_action. Do not infer selectors from memory if a fresh snapshot is needed.\n"
                "If the snapshot returns no/empty elements, or is reported 'unchanged / reusing previous' while the page is still loading, do NOT keep re-snapshotting the stale view: first browser_action wait for condition 'load' (or 'selector' on a known element), then call browser_snapshot with force_rescreenshot=true to force a fresh capture.\n"
            ),
        },
        "browser_action": {
            "intro": (
                "## Tool: browser_action\n"
                "Execute one action in an existing browser session. Common actions include click, input, press_key, scroll, wait, screenshot, drag, long_press, and swipe.\n"
                "Prefer snapshot element ids as targets. Set observe_after=true for actions that may change the page so the next state is returned.\n"
                "wait requires a condition, NOT a bare ms: {type:'wait', condition:'load'|'networkidle'|'selector'|'timeout', timeout:<ms>, selector:<css>}. For a fixed delay use condition:'timeout' with timeout. Keep timeout <= ~10000ms, and avoid condition:'networkidle' on endlessly-polling SPAs — it can hang until the runtime disconnects; prefer 'load' or a 'selector' wait.\n"
                "Treat action failures as normal browser-state feedback: snapshot again, choose a safer target, or explain the limitation.\n"
            ),
        },
        "browser_close": {
            "intro": (
                "## Tool: browser_close\n"
                "Close a browser session when interactive work is done. This frees runtime resources and persists trace data when available.\n"
            ),
        },
        "git_status": {
            "intro": (
                "## Tool: git_status\n"
                "Inspect the current workspace Git status.\n"
                "Use before summarizing changes, reviewing modifications, or checking whether files are dirty.\n"
                "This is read-only and workspace-bound. Do not use shell git commit/reset/restore for version management.\n"
            ),
        },
        "git_diff": {
            "intro": (
                "## Tool: git_diff\n"
                "Read workspace Git diffs for working tree, staged changes, a single file, or a commit.\n"
                "Use when the user asks what changed, before reporting completed edits, and before commit-style summaries.\n"
                "This is read-only and workspace-bound. Do not use it to mutate repository state.\n"
            ),
        },
        "git_history": {
            "intro": (
                "## Tool: git_history\n"
                "Read workspace Git log or blame information.\n"
                "Use for history, authorship, regression, or line provenance questions.\n"
                "This is read-only and workspace-bound.\n"
            ),
        },
        "git_checkpoint": {
            "intro": (
                "## Tool: git_checkpoint\n"
                "Create an explicit checkpoint in VonishAgent's hidden Shadow Git timeline. This never commits to the user's real .git repository.\n"
                "Allowed kinds: agent_milestone, artifact_version, handoff_checkpoint.\n"
                "Use agent_milestone after meaningful multi-file progress, artifact_version after producing an important file version, and handoff_checkpoint before a handoff summary.\n"
                "Do not call it for every small edit. Do not use system_auto, crash_checkpoint, rollback_restore, or user_milestone; those are runtime-only.\n"
            ),
        },
        "expand_tool_result": {
            "intro": (
                "## Tool: expand_tool_result\n"
                "Tool results are normally shown as bounded head + key sections + tail views while their complete content remains stored.\n"
                "Call this read-only tool only when one complete stored result is required.\n"
                "Prefer tool_result_id/content_ref/result_ref from the truncation marker or research result; tool_name selects the latest matching result.\n"
                "Use builds to control how many upcoming context builds keep the selected result fully visible.\n"
            ),
        },
        "CRAZY_for_tool_results": {
            "intro": (
                "## Tool: CRAZY_for_tool_results\n"
                "Temporarily expand ALL stored tool results into context. This is intentionally expensive.\n"
                "Use before final report synthesis, after completing research/search/fetch phases, when auditing all evidence, or when debugging a complex chain where many prior outputs matter.\n"
                "Do not use early in a task. Prefer focus_tool_results when only specific evidence is needed.\n"
                "Set builds to the smallest useful value. When the window expires, call it again only if full recall is still necessary.\n"
            ),
        },
        "focus_tool_results": {
            "intro": (
                "## Tool: focus_tool_results\n"
                "Temporarily expand selected stored tool results by tool_result_ids, tool_names, query/grep text, status, and latest count.\n"
                "Use when writing a summary from selected research pages, revisiting command output, comparing failed tool calls, or recalling specific files/search results.\n"
                "This is the preferred recall tool for normal work because it preserves context while exposing the relevant complete details.\n"
            ),
        },
        "context_map": {
            "intro": (
                "## Tool: context_map\n"
                "Shows the recallable memory map without expanding raw content.\n"
                "Use this before broad recall to inspect available user constraints, pinned items, chat messages, tool results, and recall ids.\n"
                "Do not call MAX recall blindly when context_map can identify a small target.\n"
            ),
        },
        "custom_context_recall": {
            "intro": (
                "## Tool: custom_context_recall\n"
                "Recall exact or structured stored context by target list: tool_result, chat_message, file, file_range, grep, search_result, browser_snapshot, shell_output, diff, user_constraint, plan, or artifact_validation.\n"
                "Returned content is also injected into active_recalled_context for the requested turns, so later model rounds can keep using it without guessing.\n"
                "Use raw mode only when exact text is necessary. Prefer summary_plus_segments or key_segments for normal work.\n"
                "Mandatory before editing code from compressed file views, writing final reports from compressed evidence, citing facts, or debugging complex errors.\n"
            ),
        },
        "recall_maximum": {
            "intro": (
                "## Tool: recall_maximum\n"
                "Activates MAX recall mode for a short window and rebuilds a broad active_recalled_context block according to scope, priority, query, and token budget.\n"
                "It includes constraints, plans, recent chat, and selected tool evidence; tool outputs may also be temporarily expanded.\n"
                "Use only for final synthesis, broad evidence audits, large refactors, or complex debugging after context_map is insufficient.\n"
                "Always provide a reason and use the smallest useful turns value.\n"
            ),
        },
        "pin_memory": {
            "intro": (
                "## Tool: pin_memory\n"
                "Pin a user constraint, active file, locked decision, unresolved error, plan, or note so it remains visible in context memory.\n"
                "Use when the user gives a hard requirement, corrects a prior mistake, names a critical path, or says to remember something.\n"
            ),
        },
        "unpin_memory": {
            "intro": (
                "## Tool: unpin_memory\n"
                "Deactivate a pinned memory item by pin id when it is no longer relevant or has been superseded.\n"
            ),
        },
        "visual_asset_search": {
            "intro": (
                "## Tool: visual_asset_search\n"
                "Find candidate images for a layout, slide, or report. This is the FIRST step of the image supply chain.\n"
                "Rules:\n"
                "- Returns ONLY thumbnails + metadata (title, source, license, dimensions). It NEVER downloads or returns the original image bytes.\n"
                "- Zero-key by default: searches Openverse for real web image candidates and also uses bundled/local <workspace>/assets/ fallback images. Pexels/Pixabay only appear when their API key is configured.\n"
                "- Each candidate carries a license_status: 'cleared' (safe to deliver), 'candidate_only' (license unclear — preview/ideas only), or 'blocked'. Prefer 'cleared' for anything you will hand to the user.\n"
                "- Pick an asset_id from the results, then call visual_asset_fetch to actually obtain the image.\n"
            ),
        },
        "image_search": {
            "intro": (
                "## Tool: image_search\n"
                "Short alias for visual_asset_search. Use it to find image candidates by text when you need artwork, photos, illustrations, covers, or report/deck visuals.\n"
                "It returns thumbnails + metadata only. Choose an asset_id and call visual_asset_fetch to save the image bytes into the workspace.\n"
            ),
        },
        "visual_asset_fetch": {
            "intro": (
                "## Tool: visual_asset_fetch\n"
                "Download one chosen candidate's full bytes into the workspace content-addressed asset store (outputs/visual_assets/, hashed + deduped).\n"
                "Rules:\n"
                "- This is the ONLY step that downloads bytes. Call it with an asset_id from visual_asset_search (pass the same query to help re-locate the candidate).\n"
                "- A final license check runs here: 'cleared' assets are deliverable; license-unclear assets are still saved but flagged candidate_only — do NOT place those in a final deliverable; 'blocked' licenses are refused outright.\n"
                "- Re-fetching the same image dedups to one file. The returned path is workspace-relative; use it with visual_asset_prepare or in an artifact.\n"
            ),
        },
        "visual_asset_prepare": {
            "intro": (
                "## Tool: visual_asset_prepare\n"
                "Process a fetched asset with Pillow to fit a layout: resize/crop and optionally darken.\n"
                "Rules:\n"
                "- Input is the workspace-relative path returned by visual_asset_fetch. The original file is never modified; a new content-addressed file is written.\n"
                "- fit: 'cover' (fill + center-crop, default), 'contain' (fit inside), or 'stretch'. Provide width and/or height; if one is omitted the aspect ratio is preserved.\n"
                "- darken (0.0-1.0) blends a black overlay — useful to make overlay text readable on top of a photo.\n"
            ),
        },
        "image_generate": {
            "intro": (
                "## Tool: image_generate\n"
                "Create a NEW image from a text prompt with Zhipu GLM-Image (text-to-image). Complements the search chain: search finds existing images; this synthesizes one.\n"
                "Rules:\n"
                "- Requires GLM_API_KEY in the backend .env; each call is billed — one well-crafted prompt beats several vague retries. For polished PPT covers, section hero art, abstract backgrounds, and custom illustrations, prefer generation first; use image_search when a real licensed photo is specifically better.\n"
                "- Prompt max 1000 chars; be concrete (subject, style, composition, lighting, colors, and any EXACT text to render — GLM-Image excels at Chinese/English text in posters and diagrams).\n"
                "- size 'WxH': omit for 1280x1280; recommended 1568x1056, 1056x1568, 1472x1088, 1088x1472, 1728x960, 960x1728; custom sides 512-2048 in multiples of 32. quality: 'hd' (best, ~20s) or 'standard' (faster).\n"
                "- The image is saved into outputs/visual_assets/ (content-addressed, license cleared — model-generated). Post-process with visual_asset_prepare, place the path in a deck/document, or open_artifact to show the user.\n"
            ),
        },
    }

    def get_enabled_tool_blocks(self, enabled_tools: list[str]) -> list[PromptBlock]:
        """Generate PromptBlocks for the given list of enabled tool names."""
        blocks: list[PromptBlock] = []
        for name in enabled_tools:
            cfg = self.TOOL_PROMPTS.get(name)
            if not cfg:
                continue
            blocks.append(PromptBlock(
                id=f"tool_{name}",
                type="tool_definition",
                priority=BLOCK_TYPE_PRIORITY["tool_definition"],
                enabled=True,
                content=cfg.get("intro", f"Tool: {name}"),
                source="tool_registry",
            ))
        return blocks

    def list_tool_ids(self) -> list[str]:
        """Return all known tool IDs."""
        return list(self.TOOL_PROMPTS.keys())
