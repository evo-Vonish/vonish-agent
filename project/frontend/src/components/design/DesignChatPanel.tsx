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
import { cn } from '@/lib/utils';
import { useUIStore } from '@/stores/uiStore';

export function DesignChatPanel() {
  const isMobile = useUIStore((s) => s.isMobile);
  return (
    <div className={cn(
      'flex h-full min-h-0 w-full flex-shrink-0 flex-col overflow-hidden bg-surface',
      !isMobile && 'w-[340px] border-r border-border',
    )}>
      <MessageStream className="min-h-0 flex-1" />
      <Composer />
    </div>
  );
}
