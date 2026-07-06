import { create } from 'zustand';
import type { NewReference } from '@/stores/referenceStore';

export interface RectLike {
  left: number;
  top: number;
  bottom: number;
  right: number;
}

export interface QuotableSelection {
  draft: NewReference;
  rect: RectLike | null;
  /** Origin tag so a source only clears its own selection (e.g. 'dom' or a file path). */
  origin: string;
  /** 'hover' selections auto-clear when the pointer leaves; 'select' (or undefined) are pinned. */
  trigger?: 'hover' | 'select';
}

interface SelectionState {
  current: QuotableSelection | null;
  setSelection: (sel: QuotableSelection | null) => void;
  clearOrigin: (origin: string) => void;
  /** Show a transient hover selection (cancels any pending auto-clear). */
  hoverSelect: (sel: QuotableSelection) => void;
  /** Schedule clearing a hover selection for `origin` unless it is re-hovered or pinned. */
  scheduleClear: (origin: string, delay?: number) => void;
  /** Cancel a pending auto-clear (e.g. the pointer entered the floating toolbar). */
  cancelClear: () => void;
  /** Pin the current selection so it survives pointer-leave. */
  pin: () => void;
}

let clearTimer: ReturnType<typeof setTimeout> | null = null;
function cancelTimer() {
  if (clearTimer) {
    clearTimeout(clearTimer);
    clearTimer = null;
  }
}

/** Holds the current quotable selection (text in chat/markdown/office, or a hovered/clicked element). */
export const useSelectionStore = create<SelectionState>((set, get) => ({
  current: null,
  setSelection: (sel) => {
    cancelTimer();
    set({ current: sel });
  },
  clearOrigin: (origin) => {
    if (get().current?.origin === origin) {
      cancelTimer();
      set({ current: null });
    }
  },
  hoverSelect: (sel) => {
    cancelTimer();
    set({ current: { ...sel, trigger: 'hover' } });
  },
  scheduleClear: (origin, delay = 220) => {
    cancelTimer();
    clearTimer = setTimeout(() => {
      clearTimer = null;
      const cur = get().current;
      // Only auto-clear transient hover selections; pinned/text selections persist.
      if (cur && cur.origin === origin && cur.trigger === 'hover') set({ current: null });
    }, delay);
  },
  cancelClear: () => cancelTimer(),
  pin: () => set((s) => (s.current ? { current: { ...s.current, trigger: 'select' } } : {})),
}));
