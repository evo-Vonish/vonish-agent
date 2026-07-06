import { create } from 'zustand';

// Tool modes activated from the composer mode drawer. Sticky until the user
// removes them; sent with each message so the backend keeps them loaded.
interface ModeState {
  activeModes: string[];
  drawerOpen: boolean;
  setDrawerOpen: (open: boolean) => void;
  toggleDrawer: () => void;
  toggleMode: (id: string) => void;
  removeMode: (id: string) => void;
  clearModes: () => void;
}

export const useModeStore = create<ModeState>((set) => ({
  activeModes: [],
  drawerOpen: false,
  setDrawerOpen: (open) => set({ drawerOpen: open }),
  toggleDrawer: () => set((s) => ({ drawerOpen: !s.drawerOpen })),
  toggleMode: (id) =>
    set((s) => ({
      activeModes: s.activeModes.includes(id)
        ? s.activeModes.filter((m) => m !== id)
        : [...s.activeModes, id],
    })),
  removeMode: (id) => set((s) => ({ activeModes: s.activeModes.filter((m) => m !== id) })),
  clearModes: () => set({ activeModes: [] }),
}));
