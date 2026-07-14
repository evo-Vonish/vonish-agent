/**
 * Left column of the DesignWorkspace: the REAL conversation surface
 * (MessageStream + Composer) moved over from the Chat surface — same
 * components, same chatStore, chat_mode='design'.
 *
 * This IS the main conversation (design sessions are ordinary chatStore
 * conversations with mode='design'), so there is deliberately NO
 * ConversationScopeProvider: MessageStream / Composer resolve to the current
 * conversation and `sendMessage` already streams chat_mode='design' (captured
 * from uiStore.activeMode at send time). The Composer is ALWAYS mounted here —
 * unlike the center surface, where it is hasMessages-gated because the empty
 * WelcomeScreen embeds its own input; the design empty state does not.
 */
import { MessageStream } from '@/components/chat';
import { Composer } from '@/components/composer';

export function DesignChatPanel() {
  return (
    <div className="flex h-full min-h-0 w-[340px] flex-shrink-0 flex-col overflow-hidden border-r border-border bg-surface">
      <MessageStream className="min-h-0 flex-1" />
      <Composer />
    </div>
  );
}
