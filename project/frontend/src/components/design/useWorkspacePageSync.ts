import { useEffect, useRef } from 'react';
import { syncDesignPagesFromWorkspace } from '@/lib/designCanvasSync';
import { useChatStore } from '@/stores/chatStore';
import { useUIStore } from '@/stores/uiStore';

/**
 * Pull half of the generation → canvas link (see lib/designCanvasSync): when a
 * design-surface turn ends, scan the conversation workspace's outputs/ and
 * load any delivered .html onto the canvas. The push half (agent announcing
 * via open_artifact) is handled in chatStore's artifact_open routing; the
 * digest guard in the store makes the overlap harmless.
 */
export function useWorkspacePageSync() {
  const isStreaming = useChatStore((s) => s.isStreaming);
  const conversationId = useChatStore((s) => s.currentConversationId);
  const activeMode = useUIStore((s) => s.activeMode);
  const prevStreaming = useRef(isStreaming);
  const syncing = useRef(false);

  useEffect(() => {
    const was = prevStreaming.current;
    prevStreaming.current = isStreaming;
    // fire once per stream END, on the design surface, with a real conversation
    if (!(was && !isStreaming)) return;
    if (activeMode !== 'design' || !conversationId) return;
    if (syncing.current) return;
    syncing.current = true;
    void syncDesignPagesFromWorkspace(conversationId).finally(() => {
      syncing.current = false;
    });
  }, [isStreaming, activeMode, conversationId]);
}
