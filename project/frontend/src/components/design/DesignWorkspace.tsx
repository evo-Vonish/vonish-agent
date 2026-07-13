import { DesignChatPanel } from './DesignChatPanel';
import { WorkspaceToolbar } from './WorkspaceToolbar';
import { CanvasViewport } from './CanvasViewport';
import { ContextPanel } from './ContextPanel';
import { useDesignStore } from '@/stores/designStore';

/**
 * Claude-Design-style design editing workspace. Self-contained (renders with
 * no props) — AgentIDEShell mounts it as the 'design' surface.
 * Layout: [DesignChatPanel | [Toolbar / Canvas] | ContextPanel]. Project pages
 * live in the app-level Sidebar (design mode) + the toolbar PagesSwitcher.
 * The four operational modes (comment/tweaks/edit/present) are views over the
 * SAME canvas artifact; the CanvasViewport below renders exactly once and must
 * never remount on mode switches — present only hides the chat/context chrome.
 */
export function DesignWorkspace() {
  const isPresent = useDesignStore((s) => s.activeDesignMode === 'present');

  return (
    <div className="flex h-full w-full overflow-hidden bg-background">
      {!isPresent && <DesignChatPanel />}
      <div className="flex min-w-0 flex-1 flex-col">
        <WorkspaceToolbar />
        <CanvasViewport />
      </div>
      <ContextPanel />
    </div>
  );
}
