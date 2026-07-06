import { useRef } from 'react';
import type React from 'react';
import type { NewReference } from '@/stores/referenceStore';
import { useSelectionStore } from '@/stores/selectionStore';

/** True when the user currently has non-empty text selected (that path owns the toolbar). */
function hasTextSelection(): boolean {
  const s = typeof window !== 'undefined' ? window.getSelection() : null;
  return Boolean(s && !s.isCollapsed && s.toString().trim());
}

/**
 * Make any element a hover/click hit-target for the shared floating AI toolbar
 * (回复 / 引用 / 复制). Hover (debounced) pops a transient toolbar; click pins it.
 *
 * Spread the returned props on the element:
 *   const sel = useSelectable(() => buildDraft(block), `docx:${tab.id}:${block.id}`);
 *   <div {...sel} data-block-id={block.id}>…</div>
 *
 * Handlers read the store via getState() (no subscription), so hovering does NOT
 * re-render the renderer tree — only the tiny SelectionToolbar reacts. An active
 * text selection always wins (element hover/click is suppressed while text is selected).
 */
export function useSelectable(
  buildDraft: () => NewReference,
  origin: string,
  opts?: { hoverDelay?: number },
) {
  const enterTimer = useRef<number | null>(null);
  const hoverDelay = opts?.hoverDelay ?? 90;

  const clearEnter = () => {
    if (enterTimer.current != null) {
      window.clearTimeout(enterTimer.current);
      enterTimer.current = null;
    }
  };

  const onMouseEnter = (event: React.MouseEvent<HTMLElement>) => {
    const rect = event.currentTarget.getBoundingClientRect();
    clearEnter();
    enterTimer.current = window.setTimeout(() => {
      if (hasTextSelection()) return;
      useSelectionStore.getState().hoverSelect({ origin, rect, draft: buildDraft() });
    }, hoverDelay);
  };

  const onMouseLeave = () => {
    clearEnter();
    useSelectionStore.getState().scheduleClear(origin);
  };

  const onClick = (event: React.MouseEvent<HTMLElement>) => {
    clearEnter();
    if (hasTextSelection()) return; // let the text-selection toolbar win
    const rect = event.currentTarget.getBoundingClientRect();
    useSelectionStore.getState().setSelection({ origin, rect, draft: buildDraft(), trigger: 'select' });
  };

  return { onMouseEnter, onMouseLeave, onClick };
}
