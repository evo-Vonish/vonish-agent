import { create } from 'zustand';
import { normalizeChatMode, type ChatMode } from '@/types';

export type AppMode = ChatMode;

interface UIState {
  activeMode: AppMode;
  setActiveMode: (mode: AppMode) => void;

  // Sidebar
  sidebarOpen: boolean;
  sidebarWidth: number;
  sidebarHoverOpen: boolean;
  setSidebarOpen: (open: boolean) => void;
  setSidebarWidth: (width: number | ((prev: number) => number)) => void;
  setSidebarHoverOpen: (open: boolean) => void;
  toggleSidebar: () => void;

  // Right panel (context manager)
  rightPanelOpen: boolean;
  toggleRightPanel: () => void;
  setRightPanelOpen: (open: boolean) => void;

  // Mobile
  isMobile: boolean;
  setIsMobile: (mobile: boolean) => void;
  mobileSidebarOpen: boolean;
  setMobileSidebarOpen: (open: boolean) => void;

  // Composer
  composerHeight: number;
  setComposerHeight: (h: number) => void;
  /** Bumped to focus the main chat composer (e.g. after a 回复 from a selection). */
  composerFocusNonce: number;
  focusComposer: () => void;
}

const MIN_SIDEBAR_WIDTH = 288;
const MAX_SIDEBAR_WIDTH = 344;
const ACTIVE_MODE_KEY = 'vonish.activeMode';

function initialSidebarWidth(): number {
  if (typeof window === 'undefined') return 304;
  return Math.round(
    Math.max(MIN_SIDEBAR_WIDTH, Math.min(MAX_SIDEBAR_WIDTH, window.innerWidth * 0.168)),
  );
}

function initialActiveMode(): AppMode {
  if (typeof window === 'undefined') return 'chat';
  const saved = window.localStorage.getItem(ACTIVE_MODE_KEY);
  // Read-migration: a stored legacy 'work' / 'code' surface becomes 'build'.
  const normalized = normalizeChatMode(saved);
  // Rewrite the persisted key so the migrated value sticks (and never re-migrates).
  if (saved !== null && saved !== normalized) {
    window.localStorage.setItem(ACTIVE_MODE_KEY, normalized);
  }
  return normalized;
}

export const useUIStore = create<UIState>((set) => ({
  activeMode: initialActiveMode(),
  setActiveMode: (mode) => {
    if (typeof window !== 'undefined') window.localStorage.setItem(ACTIVE_MODE_KEY, mode);
    set({ activeMode: mode });
  },

  sidebarOpen: true,
  sidebarWidth: initialSidebarWidth(),
  sidebarHoverOpen: false,

  setSidebarOpen: (open) => set({ sidebarOpen: open }),

  setSidebarWidth: (width) =>
    set((state) => {
      const newWidth = typeof width === 'function' ? width(state.sidebarWidth) : width;
      return { sidebarWidth: Math.max(MIN_SIDEBAR_WIDTH, Math.min(MAX_SIDEBAR_WIDTH, newWidth)) };
    }),

  setSidebarHoverOpen: (open) => set({ sidebarHoverOpen: open }),

  toggleSidebar: () =>
    set((state) => ({ sidebarOpen: !state.sidebarOpen })),

  rightPanelOpen: false,
  toggleRightPanel: () =>
    set((state) => ({ rightPanelOpen: !state.rightPanelOpen })),
  setRightPanelOpen: (open) => set({ rightPanelOpen: open }),

  isMobile: false,
  setIsMobile: (mobile) => set({ isMobile: mobile }),
  mobileSidebarOpen: false,
  setMobileSidebarOpen: (open) => set({ mobileSidebarOpen: open }),

  composerHeight: 160,
  setComposerHeight: (h) => set({ composerHeight: h }),
  composerFocusNonce: 0,
  focusComposer: () => set((state) => ({ composerFocusNonce: state.composerFocusNonce + 1 })),
}));
