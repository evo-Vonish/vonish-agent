import { create } from 'zustand';

// One-shot capability cards selected from the composer drawer. They are
// consumed by the next center-composer send and never mutate the conversation's
// loaded-mode state directly; the Agent decides when to call load_mode.
interface ModeState {
  pendingModes: string[];
  drawerOpen: boolean;
  setDrawerOpen: (open: boolean) => void;
  toggleDrawer: () => void;
  toggleMode: (id: string) => void;
  removeMode: (id: string) => void;
  clearModes: () => void;
}

export const useModeStore = create<ModeState>((set) => ({
  pendingModes: [],
  drawerOpen: false,
  setDrawerOpen: (open) => set({ drawerOpen: open }),
  toggleDrawer: () => set((s) => ({ drawerOpen: !s.drawerOpen })),
  toggleMode: (id) =>
    set((s) => ({
      pendingModes: s.pendingModes.includes(id)
        ? s.pendingModes.filter((m) => m !== id)
        : [...s.pendingModes, id],
    })),
  removeMode: (id) => set((s) => ({ pendingModes: s.pendingModes.filter((m) => m !== id) })),
  clearModes: () => set({ pendingModes: [] }),
}));
