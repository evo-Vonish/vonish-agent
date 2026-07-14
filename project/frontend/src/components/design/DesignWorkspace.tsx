import { DesignChatPanel } from './DesignChatPanel';
import { WorkspaceToolbar } from './WorkspaceToolbar';
import { CanvasViewport } from './CanvasViewport';
import { CommentPopover } from './CommentPopover';
import { EditPanel } from './panels/EditPanel';
import { useDesignStore } from '@/stores/designStore';
import { useWorkspacePageSync } from './useWorkspacePageSync';

/**
 * Claude-Design-style design editing workspace. Self-contained (renders with
 * no props) — AgentIDEShell mounts it as the 'design' surface.
 *
 * Layout: [DesignChatPanel | Toolbar / Canvas] — the canvas takes every pixel
 * to the right of the chat column (no right-side panel). The four operational
 * modes are views over the SAME canvas artifact and surface as light chrome:
 *   comment → floating anchored popover next to the canvas selection
 *   tweaks  → dropdown card under the toolbar 微调 button
 *   edit    → overlay covering the chat column while an element is selected
 *   present → hides the chat column entirely (canvas full-bleed)
 * The CanvasViewport below renders exactly once and must never remount on
 * mode switches.
 */
export function DesignWorkspace() {
  const isPresent = useDesignStore((s) => s.activeDesignMode === 'present');
  const editOverlay = useDesignStore(
    (s) => s.activeDesignMode === 'edit' && s.selectedAnchor !== null,
  );
  // generation → canvas: agent-written outputs/*.html auto-load after each turn
  useWorkspacePageSync();

  return (
    <div className="flex h-full w-full overflow-hidden bg-background">
      {!isPresent && (
        <div className="relative flex-shrink-0">
          <DesignChatPanel />
          {editOverlay && <EditPanel />}
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        <WorkspaceToolbar />
        <CanvasViewport />
      </div>
      <CommentPopover />
    </div>
  );
}
