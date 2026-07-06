import { useChatStore, messagesForConversation } from '@/stores/chatStore';
import { useScopedConversationId } from '@/contexts/ConversationScope';
import type { Message } from '@/types';

export { useScopedConversationId } from '@/contexts/ConversationScope';

/**
 * Scoped read hooks for the message subtree.
 *
 * Each resolves the target conversation via `useScopedConversationId()`. When the
 * scoped id equals the store's `currentConversationId` (always true in the center
 * panel, which renders no provider) these return the EXACT same values the center
 * used before scoping existed — same array identity, same booleans — so no extra
 * re-renders and no behavior change. For a non-current (side-panel) conversation
 * they read that conversation's mirrored state instead.
 */

/**
 * Messages for the scoped conversation.
 *
 * For the current conversation this returns `s.messages` — the same array
 * identity the center consumed before — so nothing about center rendering
 * changes. For a non-current conversation it returns the mirrored
 * `messagesForConversation(s, cid)` array.
 */
export function useScopedMessages(): Message[] {
  const cid = useScopedConversationId();
  return useChatStore((s) =>
    cid && cid !== s.currentConversationId ? messagesForConversation(s, cid) : s.messages,
  );
}

/**
 * Streaming flag for the scoped conversation. Current conversation reads the
 * top-level `s.isStreaming` (unchanged); a non-current conversation reads its
 * per-conversation runtime flag.
 */
export function useScopedIsStreaming(): boolean {
  const cid = useScopedConversationId();
  return useChatStore((s) =>
    cid && cid !== s.currentConversationId
      ? Boolean(s.conversationRuntimes[cid]?.isStreaming)
      : s.isStreaming,
  );
}

/**
 * Pending interaction for the scoped conversation. Current conversation reads
 * the top-level mirror `s.pendingInteraction` (unchanged); a non-current
 * conversation reads its per-conversation runtime pending interaction.
 */
export function useScopedPendingInteraction() {
  const cid = useScopedConversationId();
  return useChatStore((s) =>
    cid && cid !== s.currentConversationId
      ? s.conversationRuntimes[cid]?.pendingInteraction ?? null
      : s.pendingInteraction,
  );
}

/**
 * Per-conversation composer draft as a `[value, setValue]` tuple.
 *
 * For the CURRENT conversation this keeps using the existing top-level
 * `inputText` / `setInputText`, so the center Composer is untouched this phase.
 * For a non-current (side-panel) conversation it uses the additive `drafts[cid]`
 * map and `setDraft(cid, text)`, giving that composer its own independent draft
 * without disturbing the center.
 */
export function useScopedDraft(): [string, (text: string) => void] {
  const cid = useScopedConversationId();
  const isCurrent = useChatStore((s) => cid === s.currentConversationId);
  const value = useChatStore((s) =>
    isCurrent ? s.inputText : cid ? s.drafts[cid] ?? '' : '',
  );
  const setInputText = useChatStore((s) => s.setInputText);
  const setDraft = useChatStore((s) => s.setDraft);
  const setValue = (text: string) => {
    if (isCurrent) {
      setInputText(text);
    } else if (cid) {
      setDraft(cid, text);
    }
  };
  return [value, setValue];
}
