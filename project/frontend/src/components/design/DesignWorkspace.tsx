import { useState } from 'react';
import { MessageSquare, PanelsTopLeft } from 'lucide-react';
import { cn } from '@/lib/utils';
import { DesignChatPanel } from './DesignChatPanel';
import { WorkspaceToolbar } from './WorkspaceToolbar';
import { CanvasViewport } from './CanvasViewport';
import { CommentPopover } from './CommentPopover';
import { EditPanel } from './panels/EditPanel';
import { useDesignStore } from '@/stores/designStore';
import { useWorkspacePageSync } from './useWorkspacePageSync';
import { useUIStore } from '@/stores/uiStore';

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
  const isMobile = useUIStore((s) => s.isMobile);
  const [mobilePane, setMobilePane] = useState<'chat' | 'canvas'>('chat');
  const isPresent = useDesignStore((s) => s.activeDesignMode === 'present');
  const editOverlay = useDesignStore(
    (s) => s.activeDesignMode === 'edit' && s.selectedAnchor !== null,
  );
  // generation → canvas: agent-written outputs/*.html auto-load after each turn
  useWorkspacePageSync();

  return (
    <div className="flex h-full w-full flex-col overflow-hidden bg-background">
      {isMobile && !isPresent && (
        <div className="flex h-12 shrink-0 items-center gap-1 border-b border-border bg-surface px-2">
          <button
            type="button"
            onClick={() => setMobilePane('chat')}
            className={cn(
              'flex h-10 flex-1 items-center justify-center gap-2 rounded-lg text-[13px] font-medium transition-colors',
              mobilePane === 'chat' ? 'bg-primary/[0.12] text-primary' : 'text-foreground-muted',
            )}
          >
            <MessageSquare className="h-4 w-4" />
            对话
          </button>
          <button
            type="button"
            onClick={() => setMobilePane('canvas')}
            className={cn(
              'flex h-10 flex-1 items-center justify-center gap-2 rounded-lg text-[13px] font-medium transition-colors',
              mobilePane === 'canvas' ? 'bg-primary/[0.12] text-primary' : 'text-foreground-muted',
            )}
          >
            <PanelsTopLeft className="h-4 w-4" />
            画布
          </button>
        </div>
      )}

      <div className="flex min-h-0 flex-1 overflow-hidden">
        {!isPresent && (
          <div className={cn(
            'relative flex-shrink-0',
            isMobile ? (mobilePane === 'chat' ? 'flex w-full' : 'hidden') : 'flex',
          )}>
            <DesignChatPanel />
            {editOverlay && <EditPanel />}
          </div>
        )}
        <div className={cn(
          'min-w-0 flex-1 flex-col',
          isMobile && !isPresent && mobilePane !== 'canvas' ? 'hidden' : 'flex',
        )}>
          <WorkspaceToolbar />
          <CanvasViewport />
        </div>
      </div>
      <CommentPopover />
    </div>
  );
}
