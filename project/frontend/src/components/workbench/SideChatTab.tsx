import { useEffect, useMemo, useRef, useState } from 'react';
import { ChevronDown, MessagesSquare, Plus } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useChatStore } from '@/stores/chatStore';
import { useWorkbenchStore } from '@/stores/workbenchStore';
import { ConversationScopeProvider } from '@/contexts/ConversationScope';
import { MessageStream } from '@/components/chat/MessageStream';
import { Composer } from '@/components/composer/Composer';

interface SideChatTabProps {
  tabId: string;
  conversationId: string;
}

/**
 * A self-contained parallel chat hosted in the right panel. It wraps the shared,
 * scope-aware chat surface (`MessageStream` + `Composer`) in a
 * `ConversationScopeProvider` bound to `conversationId`, so this tab reads/streams
 * its OWN conversation — independent of the center panel. The center's messages,
 * draft and stream are never touched by anything rendered here.
 */
export function SideChatTab({ tabId, conversationId }: SideChatTabProps) {
  const conversations = useChatStore((s) => s.conversations);
  const isSideStreaming = useChatStore((s) =>
    Boolean(s.conversationRuntimes[conversationId]?.isStreaming),
  );
  const loadMessages = useChatStore((s) => s.loadConversationMessagesBackground);
  const createBackground = useChatStore((s) => s.createConversationBackground);
  const setSideChatConversation = useWorkbenchStore((s) => s.setSideChatConversation);

  const [pickerOpen, setPickerOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);

  const conversation = useMemo(
    () => conversations.find((c) => c.id === conversationId) ?? null,
    [conversations, conversationId],
  );
  const title = conversation?.title || '侧边会话';

  // Hydrate the hosted conversation's history once (no-op for the current
  // conversation or an already-streaming/loaded one).
  useEffect(() => {
    if (conversationId) void loadMessages(conversationId);
  }, [conversationId, loadMessages]);

  // Close the picker on outside click / Escape.
  useEffect(() => {
    if (!pickerOpen) return;
    const onDown = (event: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) setPickerOpen(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setPickerOpen(false);
    };
    window.addEventListener('mousedown', onDown);
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('mousedown', onDown);
      window.removeEventListener('keydown', onKey);
    };
  }, [pickerOpen]);

  const pick = (id: string) => {
    setPickerOpen(false);
    if (id !== conversationId) setSideChatConversation(tabId, id);
  };

  const newSideConversation = async () => {
    setPickerOpen(false);
    try {
      const id = await createBackground('侧边会话');
      setSideChatConversation(tabId, id);
    } catch {
      /* apiError is surfaced by the store */
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-col bg-background">
      {/* Tiny header: which conversation this tab hosts + a picker to switch. */}
      <div ref={rootRef} className="relative flex h-9 shrink-0 items-center gap-2 border-b border-white/[0.08] bg-[var(--v-bg)] px-3">
        <MessagesSquare className="h-3.5 w-3.5 shrink-0 text-primary" />
        <button
          type="button"
          onClick={() => setPickerOpen((v) => !v)}
          className="flex min-w-0 items-center gap-1.5 text-[12px] text-foreground transition-colors hover:text-primary"
          title="切换侧边会话"
        >
          <span className="truncate">{title}</span>
          {isSideStreaming && (
            <span className="shrink-0 rounded-full border border-primary/40 bg-primary/[0.08] px-2 py-[1px] font-mono-code text-[9px] text-primary">
              生成中
            </span>
          )}
          <ChevronDown className="h-3 w-3 shrink-0 text-foreground-subtle" />
        </button>

        {pickerOpen && (
          <div className="absolute left-2 top-9 z-40 max-h-80 w-72 overflow-y-auto rounded-[11px] border border-white/[0.14] bg-[var(--v-panel)] p-1.5 shadow-2xl">
            <button
              type="button"
              onClick={() => void newSideConversation()}
              className="flex w-full items-center gap-2 rounded-md px-2.5 py-2 text-left transition-colors hover:bg-white/[0.05]"
            >
              <Plus className="h-3.5 w-3.5 shrink-0 text-primary" />
              <span className="text-[12px] font-medium text-foreground">新建侧边会话</span>
            </button>
            <div className="my-1 h-px bg-white/[0.08]" />
            {conversations.length === 0 && (
              <div className="px-2.5 py-2 text-[11px] text-foreground-subtle">暂无会话</div>
            )}
            {conversations.map((c) => (
              <button
                key={c.id}
                type="button"
                onClick={() => pick(c.id)}
                className={cn(
                  'flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-left transition-colors hover:bg-white/[0.05]',
                  c.id === conversationId && 'bg-primary/[0.08]',
                )}
              >
                <span className="min-w-0 flex-1 truncate text-[12px] text-foreground">
                  {c.title || '未命名会话'}
                </span>
                {Boolean(useChatStore.getState().conversationRuntimes[c.id]?.isStreaming) && (
                  <span className="shrink-0 rounded-full border border-primary/40 bg-primary/[0.08] px-2 py-[1px] font-mono-code text-[9px] text-primary">
                    生成中
                  </span>
                )}
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Scoped chat surface: its own stream + draft + send, streaming independently. */}
      <ConversationScopeProvider convId={conversationId}>
        <div className="flex min-h-0 flex-1 flex-col">
          <MessageStream className="min-h-0 flex-1" />
          {/* Always mounted: this scoped composer is the ONLY input surface of a
              side chat — even when empty. (Gating it on messageCount left the
              center-bound WelcomeScreen card as the sole visible input.) */}
          <Composer />
        </div>
      </ConversationScopeProvider>
    </div>
  );
}
