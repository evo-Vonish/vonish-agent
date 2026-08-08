import { useState, useEffect, useRef, useCallback } from 'react';
import { cn } from '@/lib/utils';
import { useChatStore } from '@/stores/chatStore';
import { useUIStore } from '@/stores/uiStore';
import {
  ChevronDown,
  Layers,
  Plus,
  Send,
  Square,
} from 'lucide-react';
import { ConfigPanel } from '@/components/composer/ConfigPanel';
import { ComposerContextBar } from '@/components/composer/ComposerContextBar';
import { ModeDrawer, ModeChips } from '@/components/composer/ModeDrawer';
import { useModeStore } from '@/stores/modeStore';
import { useReferenceStore } from '@/stores/referenceStore';
import { useAuthStore } from '@/stores/authStore';

// ── Time-of-day greeting ─────────────────────────────────────────────────

function getGreeting(name: string): string {
  const h = new Date().getHours();
  if (h >= 5 && h < 11) return `Good morning, ${name}`;
  if (h >= 11 && h < 14) return 'Ready when you are.';
  if (h >= 14 && h < 18) return `Good afternoon, ${name}`;
  if (h >= 18 && h < 23) return `Good evening, ${name}`;
  return 'Moonlit chat?';
}

const ACCEPTED_FILES = '.txt,.md,.markdown,.pdf,.doc,.docx,.ppt,.pptx,.jpg,.jpeg,.png,.webp,.gif';

// ── Component ────────────────────────────────────────────────────────────

export function WelcomeScreen() {
  const {
    sendMessage,
    stopGeneration,
    isStreaming,
    isLoadingConversation,
    inputText,
    setInputText,
    selectedModelId,
    models,
    attachments,
    addAttachment,
    removeAttachment,
  } = useChatStore();
  const referenceCount = useReferenceStore((state) => state.references.length);
  const modeCount = useModeStore((state) => state.pendingModes.length);
  const activeMode = useUIStore((state) => state.activeMode);
  const isMobile = useUIStore((state) => state.isMobile);
  // WelcomeScreen only renders for chat/build surfaces (design uses DesignWorkspace);
  // fall back to chat content defensively if ever mounted under another surface.
  const username = useAuthStore((state) => state.user?.username) || 'Vonish';
  // Computed once per mount — static, no looping animation.
  const [greeting] = useState(() => getGreeting(username));
  const [draft, setDraft] = useState(inputText);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const selectedModel = models.find((model) => model.id === selectedModelId);
  const hasResourceBar = attachments.length > 0 || referenceCount > 0;
  const hasContextBar = hasResourceBar || modeCount > 0;
  const canSend = Boolean(draft.trim()) || attachments.length > 0 || referenceCount > 0 || modeCount > 0;

  useEffect(() => {
    if (inputText !== draft) setDraft(inputText);
  }, [draft, inputText]);

  const sendDraft = useCallback(() => {
    const trimmed = draft.trim();
    // isLoadingConversation: never send into a conversation whose load hasn't
    // been confirmed complete (half-loaded sends race the incoming messages).
    if ((!trimmed && attachments.length === 0 && referenceCount === 0 && modeCount === 0) || isStreaming || isLoadingConversation) return;
    void sendMessage(trimmed);
    setDraft('');
    setInputText('');
  }, [attachments.length, draft, isStreaming, isLoadingConversation, modeCount, referenceCount, sendMessage, setInputText]);

  const handleFilesSelected = useCallback(
    (event: React.ChangeEvent<HTMLInputElement>) => {
      Array.from(event.target.files ?? []).forEach((file) => addAttachment(file));
      event.target.value = '';
    },
    [addAttachment],
  );

  const handleKeyDown = useCallback(
    (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
      if (event.key !== 'Enter') return;
      if (isMobile) return;
      if (event.shiftKey || event.ctrlKey || event.metaKey) return;
      event.preventDefault();
      sendDraft();
    },
    [isMobile, sendDraft],
  );

  const placeholder =
    activeMode === 'build'
      ? 'Describe a task or ask a question'
      : 'How can I help you today?';

  return (
    <div className={cn('va-mobile-scroll flex-1 overflow-y-auto px-3 sm:px-4', isMobile && 'va-mobile-welcome')}>
      <div className="mx-auto flex min-h-full w-full max-w-[820px] flex-col items-center justify-center pb-[12vh] pt-8">
        {/* Greeting: static time-of-day line */}
        <div className="flex items-center justify-center">
          <h1
            className="font-medium leading-tight tracking-[-0.025em] text-foreground"
            style={{ fontFamily: 'var(--font-title)', fontSize: 'clamp(28px, 3vw, 32px)' }}
          >
            {greeting}
          </h1>
        </div>

        {/* Composer card */}
        <div className={cn('w-full max-w-[768px]', isMobile ? 'mt-5' : 'mt-9')}>
          {hasResourceBar && (
            <ComposerContextBar
              attachments={attachments.map((attachment) => ({
                id: attachment.id,
                name: attachment.file.name,
                type: attachment.file.type || 'application/octet-stream',
                size: attachment.file.size,
                uploading: attachment.uploading,
              }))}
              onRemoveAttachment={removeAttachment}
              className="rounded-t-2xl border border-b-0 border-white/[0.08] bg-surface-elevated"
            />
          )}
          {modeCount > 0 && <ModeChips stacked={hasResourceBar} />}
          <div
            className={cn(
              'relative grid grid-cols-1 border border-white/[0.08] bg-surface-elevated p-2.5 shadow-[0_4px_16px_rgba(0,0,0,0.18)] sm:h-16 sm:grid-cols-[auto_minmax(0,1fr)_auto] sm:items-center sm:gap-2 sm:px-3 sm:py-2',
              'transition-colors duration-150 focus-within:border-white/[0.18]',
              hasContextBar
                ? 'rounded-b-2xl rounded-t-none sm:rounded-b-[32px]'
                : 'rounded-2xl sm:rounded-[32px]',
            )}
          >
            <ModeDrawer />
            <textarea
              ref={textareaRef}
              value={draft}
              onChange={(event) => {
                setDraft(event.target.value);
                setInputText(event.target.value);
              }}
              onKeyDown={handleKeyDown}
              disabled={isStreaming || isLoadingConversation}
              rows={1}
              placeholder={isLoadingConversation ? '正在加载会话中…' : isStreaming ? 'Generating...' : placeholder}
              className={cn('w-full resize-none bg-transparent text-[16px] leading-6 text-foreground outline-none placeholder:text-foreground-subtle disabled:opacity-55 sm:col-start-2 sm:row-start-1 sm:min-h-0', isMobile ? 'min-h-[64px]' : 'h-10')}
            />
            <div className="mt-2 flex items-center justify-between gap-3 sm:contents">
              <div className="flex items-center gap-1 sm:col-start-1 sm:row-start-1">
                <input
                  ref={fileInputRef}
                  type="file"
                  accept={ACCEPTED_FILES}
                  multiple
                  className="hidden"
                  onChange={handleFilesSelected}
                />
                <button
                  type="button"
                  className="grid h-10 w-10 place-items-center rounded-full text-foreground-muted transition-colors hover:bg-white/[0.06] hover:text-foreground"
                  aria-label="Add file"
                  onClick={() => fileInputRef.current?.click()}
                  disabled={isStreaming}
                >
                  <Plus className="h-4 w-4" />
                </button>
                <button
                  type="button"
                  onClick={() => useModeStore.getState().toggleDrawer()}
                  className={cn(
                    'relative grid h-10 w-10 place-items-center rounded-full transition-colors hover:bg-white/[0.06]',
                    modeCount > 0 ? 'text-primary' : 'text-foreground-muted hover:text-foreground',
                  )}
                  title="添加能力卡片"
                >
                  <Layers className="h-4 w-4" />
                  {modeCount > 0 && (
                    <span className="absolute -right-0.5 -top-0.5 grid h-3.5 w-3.5 place-items-center rounded-full bg-primary text-[8px] font-semibold text-background">
                      {modeCount}
                    </span>
                  )}
                </button>
              </div>
              <div className="flex min-w-0 items-center gap-1.5 sm:col-start-3 sm:row-start-1">
                {/* Model selector — visible affordance is name + chevron; the
                    ConfigPanel trigger is stretched invisibly over it so the
                    existing popover keeps working untouched. */}
                <div className="relative flex h-10 min-w-0 items-center rounded-full px-3 transition-colors hover:bg-white/[0.06]">
                  <span className="pointer-events-none flex min-w-0 items-center gap-1 text-[13.5px] font-medium text-foreground">
                    <span className="max-w-[112px] truncate sm:max-w-[160px]">{selectedModel?.name ?? selectedModelId}</span>
                    <ChevronDown className="h-3.5 w-3.5 shrink-0 text-foreground-muted" />
                  </span>
                  <ConfigPanel className="absolute inset-0 [&>button]:h-full [&>button]:w-full [&>button]:opacity-0" />
                </div>
                {isStreaming ? (
                  <button
                    type="button"
                    onClick={stopGeneration}
                    className="grid h-10 w-10 place-items-center rounded-full bg-error text-white transition-colors hover:bg-error/80"
                    aria-label="Stop"
                  >
                    <Square className="h-3.5 w-3.5" fill="currentColor" />
                  </button>
                ) : (
                  canSend && (
                    <button
                      type="button"
                      onClick={sendDraft}
                      className="grid h-10 w-10 place-items-center rounded-full bg-primary text-background transition-colors hover:bg-primary/90"
                      aria-label="Send"
                    >
                      <Send className="h-4 w-4" />
                    </button>
                  )
                )}
              </div>
            </div>
          </div>
        </div>

      </div>
    </div>
  );
}
