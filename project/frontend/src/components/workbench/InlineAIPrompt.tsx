import { useEffect, useRef, useState } from 'react';
import { CornerDownLeft, MessageSquarePlus, PanelRight, Sparkles, X } from 'lucide-react';
import { useInlinePromptStore } from '@/stores/inlinePromptStore';
import { useReferenceStore } from '@/stores/referenceStore';
import { useSelectionStore } from '@/stores/selectionStore';
import { useChatStore } from '@/stores/chatStore';
import { useUIStore } from '@/stores/uiStore';
import { useWorkbenchStore } from '@/stores/workbenchStore';
import { useActiveWorkbenchFileComposer } from './fileComposerState';

// One-tap quick prompts — turn the blank reply box into an instant action.
const QUICK_PROMPTS = ['解释这段', '改写得更清晰', '找出其中的问题', '翻译成英文'];

/**
 * Floating inline 回复 (reply) box. On submit it attaches the selected content as
 * a Reference chip ABOVE the main composer and drops the typed message INTO the
 * composer input (focused), so the user reviews and sends from the main input.
 * It never modifies the file directly.
 */
export function InlineAIPrompt() {
  const open = useInlinePromptStore((s) => s.open);
  const draft = useInlinePromptStore((s) => s.draft);
  const position = useInlinePromptStore((s) => s.position);
  const close = useInlinePromptStore((s) => s.close);
  const addReference = useReferenceStore((s) => s.addReference);
  const setSelection = useSelectionStore((s) => s.setSelection);
  const workbenchFileComposerActive = useActiveWorkbenchFileComposer();
  const isMobile = useUIStore((s) => s.isMobile);
  const [text, setText] = useState('');
  const inputRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (workbenchFileComposerActive && open) close();
  }, [workbenchFileComposerActive, open, close]);

  useEffect(() => {
    if (open) {
      setText('');
      requestAnimationFrame(() => inputRef.current?.focus());
    }
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        close();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, close]);

  if (workbenchFileComposerActive || !open || !draft || !position) return null;

  const submitWith = (raw: string) => {
    const message = raw.trim();
    // Attach the selection as a reference chip above the composer.
    addReference(draft);
    // Drop the typed message into the main composer (append — don't clobber a draft).
    if (message) {
      const chat = useChatStore.getState();
      const existing = chat.inputText ?? '';
      chat.setInputText(existing ? `${existing}\n${message}` : message);
    }
    useUIStore.getState().focusComposer();
    setSelection(null);
    close();
    window.getSelection()?.removeAllRanges();
  };
  const submit = () => submitWith(text);

  // Codex-style second exit: spin up (or reuse) a side conversation in the right
  // panel and send question + quoted selection there directly — the center
  // conversation and its draft stay untouched.
  const askInSideChat = async () => {
    const question = text.trim() || '请分析这段内容。';
    const quote = (draft.preview || '')
      .split('\n')
      .map((line) => `> ${line}`)
      .join('\n');
    const message = `${question}\n\n引用《${draft.title}》：\n${quote}`;
    setSelection(null);
    close();
    window.getSelection()?.removeAllRanges();
    const convId = await useWorkbenchStore.getState().openSideChatTab();
    if (!convId) return;
    void useChatStore.getState().sendMessage(message, { targetConversationId: convId });
  };

  return (
    <div className="fixed z-[80] w-[calc(100vw-24px)] max-w-[340px]" style={{ left: position.left, top: position.top }}>
      <div className="overflow-hidden rounded-lg border border-border bg-surface shadow-[0_18px_48px_rgba(0,0,0,0.5)]">
        <div className="flex items-center gap-1.5 border-b border-white/[0.06] px-3 py-1.5 text-[11px] text-foreground-muted">
          <Sparkles className="h-3.5 w-3.5 text-primary" />
          <span className="min-w-0 flex-1 truncate">{draft.title}</span>
          <button onClick={close} className="grid h-8 w-8 place-items-center rounded text-foreground-subtle hover:bg-white/10 hover:text-foreground" title="关闭 (Esc)">
            <X className="h-3 w-3" />
          </button>
        </div>
        <div className="flex flex-wrap gap-1 border-b border-white/[0.06] px-2.5 py-1.5">
          {QUICK_PROMPTS.map((p) => (
            <button
              key={p}
              type="button"
              onMouseDown={(event) => event.preventDefault()}
              onClick={() => submitWith(p)}
              className="min-h-9 rounded-full border border-border px-2.5 py-0.5 text-[10.5px] text-foreground-muted transition-colors hover:border-primary/40 hover:bg-primary/10 hover:text-primary-hover"
            >
              {p}
            </button>
          ))}
        </div>
        <div className="flex items-end gap-2 px-2.5 py-2">
          <textarea
            ref={inputRef}
            value={text}
            onChange={(event) => setText(event.target.value)}
            onKeyDown={(event) => {
              if (!isMobile && event.key === 'Enter' && !event.shiftKey) {
                event.preventDefault();
                submit();
              }
            }}
            rows={1}
            placeholder="向 AI 说点什么…（选中内容会作为引用附在输入框上方）"
            className="max-h-[120px] min-h-[28px] flex-1 resize-none bg-transparent py-1 text-[13px] text-foreground outline-none placeholder:text-foreground-subtle"
          />
          <button
            onClick={submit}
            className="mb-0.5 grid h-10 w-10 shrink-0 place-items-center rounded-md bg-primary text-background transition-colors hover:bg-primary-hover sm:h-7 sm:w-7"
            title="填入输入框 (Enter)"
          >
            <CornerDownLeft className="h-3.5 w-3.5" />
          </button>
        </div>
        {/* Codex-style dual exit: into the current conversation, or straight to a
            fresh parallel side conversation in the right panel. */}
        <div className="flex flex-wrap items-center gap-1.5 border-t border-white/[0.06] px-2.5 py-1.5">
          <button
            type="button"
            onClick={submit}
            className="inline-flex min-h-10 items-center gap-1.5 rounded-full border border-border px-2.5 py-1 text-[11px] text-foreground-muted transition-colors hover:border-primary/40 hover:bg-primary/10 hover:text-primary sm:min-h-0"
            title="引用 + 你的话填入下方输入框，确认后发送 (Enter)"
          >
            <MessageSquarePlus className="h-3 w-3" />
            添加到对话
          </button>
          <button
            type="button"
            onClick={() => void askInSideChat()}
            className="inline-flex min-h-10 items-center gap-1.5 rounded-full border border-border px-2.5 py-1 text-[11px] text-foreground-muted transition-colors hover:border-primary/40 hover:bg-primary/10 hover:text-primary sm:min-h-0"
            title="新建一个并行侧边会话，把引用和问题直接发过去"
          >
            <PanelRight className="h-3 w-3" />
            在侧边会话中提问
          </button>
        </div>
      </div>
    </div>
  );
}
