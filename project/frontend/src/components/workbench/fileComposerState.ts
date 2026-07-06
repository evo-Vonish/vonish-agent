import { useUIStore } from '@/stores/uiStore';
import { useWorkbenchStore } from '@/stores/workbenchStore';
import type { NewReference } from '@/stores/referenceStore';

export function useActiveWorkbenchFileComposer(): boolean {
  const rightPanelOpen = useUIStore((state) => state.rightPanelOpen);
  const isMobile = useUIStore((state) => state.isMobile);
  return useWorkbenchStore((state) => {
    if (!rightPanelOpen || isMobile) return false;
    const activeTab = state.tabs.find((tab) => tab.id === state.activeTabId);
    return activeTab?.type === 'file' && Boolean(activeTab.path);
  });
}

export function useReferenceTargetsActiveWorkbenchFile(ref: NewReference | null | undefined): boolean {
  const filePath = ref?.location?.filePath;
  const workspaceId = ref?.location?.workspaceId;
  return useWorkbenchStore((state) => {
    if (!filePath) return false;
    const activeTab = state.tabs.find((tab) => tab.id === state.activeTabId);
    if (activeTab?.type !== 'file' || !activeTab.path) return false;
    if (activeTab.path !== filePath) return false;
    if (activeTab.workspaceId && workspaceId && activeTab.workspaceId !== workspaceId) return false;
    return true;
  });
}
