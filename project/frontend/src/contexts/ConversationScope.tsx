import { createContext, useContext, type ReactNode } from 'react';
import { useChatStore } from '@/stores/chatStore';

/**
 * Conversation scope.
 *
 * The value is a conversationId string that a subtree of message UI should
 * target, or `undefined` meaning "use the app's current conversation".
 *
 * The CENTER panel renders NO provider, so any component inside it resolves the
 * scope to `currentConversationId` — its behavior is byte-identical to before
 * this abstraction existed. A RIGHT-panel (or any secondary) surface wraps its
 * message subtree in `<ConversationScopeProvider convId={sideConvId}>` so the
 * same components read/act on the side conversation instead.
 */
const ConversationScopeContext = createContext<string | undefined>(undefined);

export function ConversationScopeProvider({
  convId,
  children,
}: {
  convId: string;
  children: ReactNode;
}) {
  return (
    <ConversationScopeContext.Provider value={convId}>
      {children}
    </ConversationScopeContext.Provider>
  );
}

/**
 * Resolve the conversation this subtree operates on.
 *
 * Returns the provided scope id when inside a `ConversationScopeProvider`,
 * otherwise falls back to the store's `currentConversationId`. In the center
 * panel (no provider) this is exactly `currentConversationId`.
 *
 * Note: both a `useContext` and a `useChatStore` subscription always run, so
 * hook order is stable regardless of whether a provider is present.
 */
export function useScopedConversationId(): string | null {
  const scoped = useContext(ConversationScopeContext);
  const currentConversationId = useChatStore((s) => s.currentConversationId);
  return scoped ?? currentConversationId;
}
