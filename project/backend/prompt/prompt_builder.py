"""Prompt Builder — assembles system prompt from blocks."""
from __future__ import annotations

from prompt.prompt_blocks import (
    PromptBlock,
    BuiltPrompt,
    CHE_CONSTITUTION,
    FIXED_HEADER,
    BEHAVIOR_RULES,
    SAFETY_RULES,
    COMPREHENSION_DISCIPLINE,
    RESEARCH_WORKFLOW_RULES,
    DECK_RULES,
    DOC_RULES,
    SHEET_RULES,
    WORKSPACE_RULES,
    CHAT_MODE_RULES,
    BUILD_MODE_RULES,
    DESIGN_MODE_RULES,
    TOOL_INTRO,
    FIXED_FOOTER,
)
from prompt.tool_prompt_registry import ToolPromptRegistry


class PromptBuilder:
    """Builds the system prompt as an ordered list of blocks.

    Fixed blocks are always included. Tool blocks are injected only
    for enabled tools, ordered by priority then tool name.
    """

    def __init__(self) -> None:
        self._tool_registry = ToolPromptRegistry()

    def build(
        self,
        enabled_tools: list[str],
        model_id: str = "",
        loaded_modes: set[str] | list[str] | None = None,
        chat_mode: str = "chat",
    ) -> BuiltPrompt:
        """Assemble the final system prompt.

        Args:
            enabled_tools: List of tool names currently enabled.
            model_id: Optional model hint (reserved for future use).
            loaded_modes: On-demand tool packs currently loaded (research/deck/…).
            chat_mode: Conversation surface — 'chat' injects the result-first
                conversational block; 'design' injects the design-artifact block;
                everything else ('build' and any legacy 'work'/'code') injects the
                agentic-execution block. Exactly one surface block is included.

        Returns:
            BuiltPrompt with assembled content, blocks, and metadata.
        """
        from agent.mode_registry import render_mode_menu

        # Surface-specific behaviour: Chat (conversational) / Design (design
        # workspace) / Build (agentic execution — the default for build + any
        # legacy 'work'/'code').
        _surface = str(chat_mode or "chat").strip().lower()
        if _surface == "chat":
            surface_block = CHAT_MODE_RULES
        elif _surface == "design":
            surface_block = DESIGN_MODE_RULES
        else:
            surface_block = BUILD_MODE_RULES

        # Collect blocks. SAFETY_RULES is an always-on floor that sits directly
        # after the general behaviour rules and is never gated by surface/mode.
        blocks: list[PromptBlock] = [
            FIXED_HEADER,
            CHE_CONSTITUTION,  # the governing constitution (identity, priority ladder, source
                               # boundary, authorization, execution/verification) — sits right
                               # after the tool-calling mechanics and above the product blocks.
            BEHAVIOR_RULES,
            SAFETY_RULES,
            COMPREHENSION_DISCIPLINE,
            WORKSPACE_RULES,
            surface_block,
        ]
        # Always-resident mode menu — the model reads this to decide what to load_mode.
        blocks.append(
            PromptBlock(
                id="mode_menu",
                type="tool_intro",
                content=render_mode_menu(loaded_modes or set()),
            )
        )

        # Tool blocks (only for enabled tools)
        if enabled_tools:
            blocks.append(TOOL_INTRO)
            tool_blocks = self._tool_registry.get_enabled_tool_blocks(enabled_tools)
            # Sort: by priority, then by id
            tool_blocks.sort(key=lambda b: (b.priority, b.id))
            blocks.extend(tool_blocks)

        # Mode-specific rule blocks — injected only when that mode is loaded.
        mode_rules = {"research": RESEARCH_WORKFLOW_RULES, "deck": DECK_RULES,
                      "doc": DOC_RULES, "sheet": SHEET_RULES}
        for mid in sorted(loaded_modes or []):
            rule_block = mode_rules.get(mid)
            if rule_block is not None:
                blocks.append(rule_block)

        blocks.append(FIXED_FOOTER)

        # Assemble content
        content = "\n\n".join(b.content for b in blocks if b.enabled)

        # Estimate tokens: ~4 chars per token
        token_estimate = len(content) // 4

        result = BuiltPrompt(
            content=content,
            blocks=blocks,
            token_estimate=token_estimate,
            enabled_tools=sorted(enabled_tools),
        )
        result.compute_hash()
        return result

    def preview(
        self,
        enabled_tools: list[str],
        model_id: str = "",
        chat_mode: str = "chat",
    ) -> BuiltPrompt:
        """Same as build() but with verbose metadata for the preview API."""
        return self.build(
            enabled_tools=enabled_tools, model_id=model_id, chat_mode=chat_mode
        )
