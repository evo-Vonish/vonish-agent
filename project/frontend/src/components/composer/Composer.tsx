import { useCallback, useEffect, useRef, useState } from 'react';
import { Check, ChevronDown, ChevronUp, Layers, Mic, Plus, Sparkles, Square, ArrowUp } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useChatStore } from '@/stores/chatStore';
import { useUIStore } from '@/stores/uiStore';
import { useI18n } from '@/i18n';
import { polishText } from '@/services/api';
import { ComposerContextBar } from './ComposerContextBar';
import { ModeDrawer, ModeChips } from './ModeDrawer';
import { useModeStore } from '@/stores/modeStore';
import { ConfigPanel } from './ConfigPanel';
import { InteractionBar } from './InteractionBar';
import { ReferenceBar } from './ReferenceBar';
import { SessionOptionsRow } from './SessionOptionsRow';
import { WorkflowStatusBar } from './WorkflowStatusBar';
import { useReferenceStore } from '@/stores/referenceStore';
import {
  useScopedConversationId,
  useScopedDraft,
  useScopedIsStreaming,
  useScopedPendingInteraction,
} from '@/hooks/useConversationScope';

interface ComposerProps {
  className?: string;
}

const LINE_HEIGHT = 22;
const MAX_COLLAPSED_ROWS = 3;
const MIN_ROWS = 1;
const MAX_EXPANDED_HEIGHT = 320;
const ACCEPTED_FILES = '.txt,.md,.markdown,.pdf,.doc,.docx,.ppt,.pptx,.jpg,.jpeg,.png,.webp,.gif';
const modePlaceholders = {
  chat: 'Ask, compare, or reason through evidence',
  work: 'Describe a task or ask a question',
  code: 'Describe a task or ask a question',
};

export function Composer({ className }: ComposerProps) {
  const [text, setText] = useState('');
  const [expanded, setExpanded] = useState(false);
  const [polishing, setPolishing] = useState(false);
  const [originalText, setOriginalText] = useState('');
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const {
    sendMessage,
    stopGenerationForConversation,
    selectedModelId,
    editingTurn,
    cancelEditMessage,
    contextUsage,
    attachments,
    addAttachment,
    removeAttachment,
  } = useChatStore();
  // Scope-aware wiring: in the CENTER (no provider) these resolve to the current
  // conversation and behavior is unchanged; in a side panel they target that
  // conversation's own draft / stream / pending state.
  const scopedConversationId = useScopedConversationId();
  const currentConversationId = useChatStore((s) => s.currentConversationId);
  const isCenter = scopedConversationId === currentConversationId;
  const [inputText, setInputText] = useScopedDraft();
  const isStreaming = useScopedIsStreaming();
  const pendingInteraction = useScopedPendingInteraction();
  const referenceCount = useReferenceStore((state) => state.references.length);
  const modeCount = useModeStore((state) => state.activeModes.length);
  const activeMode = useUIStore((state) => state.activeMode);
  const composerFocusNonce = useUIStore((state) => state.composerFocusNonce);
  const { t } = useI18n();
  // Attachments, editing and the context-usage limit are CENTER-ONLY affordances
  // this phase (they live on top-level single-instance chat state). The side
  // composer treats them as empty/absent so it never mutates the center.
  const scopedAttachments = isCenter ? attachments : [];
  const scopedEditingTurn = isCenter ? editingTurn : null;
  const contextLimitReached = Boolean(
    isCenter && contextUsage && contextUsage.totalTokens >= contextUsage.maxTokens,
  );

  const handlePolish = async () => {
    const snapshot = text;
    if (!snapshot.trim() || polishing || isStreaming) return;
    setPolishing(true);
    try {
      const [polished] = await Promise.all([
        polishText(snapshot, selectedModelId),
        new Promise((resolve) => setTimeout(resolve, 400)),
      ]);
      setOriginalText(snapshot);
      setText(polished || snapshot);
      setInputText(polished || snapshot);
    } catch {
      await new Promise((resolve) => setTimeout(resolve, 400));
    } finally {
      setPolishing(false);
      requestAnimationFrame(() => textareaRef.current?.focus());
    }
  };

  const handleRevert = () => {
    if (!originalText) return;
    setText(originalText);
    setInputText(originalText);
    setOriginalText('');
  };

  const handleSend = useCallback(() => {
    const trimmed = text.trim();
    // References/attachments only participate on the center conversation this phase.
    const extras = isCenter ? scopedAttachments.length + referenceCount : 0;
    if ((!trimmed && extras === 0) || isStreaming || contextLimitReached) return;
    void sendMessage(trimmed, scopedConversationId ? { targetConversationId: scopedConversationId } : undefined);
    setText('');
    setInputText('');
    setExpanded(false);
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto';
    }
  }, [
    contextLimitReached,
    isCenter,
    isStreaming,
    referenceCount,
    scopedAttachments.length,
    scopedConversationId,
    sendMessage,
    setInputText,
    text,
  ]);

  const handleStop = useCallback(() => {
    if (scopedConversationId) stopGenerationForConversation(scopedConversationId);
  }, [scopedConversationId, stopGenerationForConversation]);

  const handleFilesSelected = (event: React.ChangeEvent<HTMLInputElement>) => {
    Array.from(event.target.files ?? []).forEach((file) => addAttachment(file));
    event.target.value = '';
  };

  const handleKeyDown = useCallback(
    (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
      if (event.key !== 'Enter') return;
      if (event.shiftKey || event.ctrlKey || event.metaKey) {
        event.preventDefault();
        const textarea = event.currentTarget;
        const start = textarea.selectionStart;
        const end = textarea.selectionEnd;
        const next = `${text.slice(0, start)}\n${text.slice(end)}`;
        setText(next);
        setInputText(next);
        requestAnimationFrame(() => {
          textarea.selectionStart = textarea.selectionEnd = start + 1;
        });
        return;
      }
      event.preventDefault();
      handleSend();
    },
    [handleSend, text],
  );

  const adjustHeight = useCallback(() => {
    const textarea = textareaRef.current;
    if (!textarea) return;
    textarea.style.height = 'auto';
    const maxHeight = expanded ? MAX_EXPANDED_HEIGHT : LINE_HEIGHT * MAX_COLLAPSED_ROWS;
    textarea.style.height = `${Math.max(LINE_HEIGHT * MIN_ROWS, Math.min(textarea.scrollHeight, maxHeight))}px`;
  }, [expanded]);

  useEffect(() => {
    adjustHeight();
  }, [adjustHeight, text, expanded]);

  useEffect(() => {
    if (inputText !== text) setText(inputText);
  }, [inputText]);

  // Focus the composer on demand (e.g. after 回复 from a workbench selection).
  useEffect(() => {
    if (composerFocusNonce > 0) requestAnimationFrame(() => textareaRef.current?.focus());
  }, [composerFocusNonce]);

  const canSend =
    !contextLimitReached &&
    (Boolean(text.trim()) || (isCenter && (scopedAttachments.length > 0 || referenceCount > 0)));
  const showExpandToggle = text.length > 0;

  // Context ring gauge geometry (matches design's .ring atom).
  const ringUsed = contextUsage?.totalTokens ?? 0;
  const ringBudget = contextUsage?.maxTokens ?? 1;
  const ringPct = ringBudget > 0 ? Math.min(100, Math.round((ringUsed / ringBudget) * 100)) : 0;
  const ringRadius = 12.5;
  const ringCircumference = 2 * Math.PI * ringRadius;
  const ringOffset = ringCircumference - (ringPct / 100) * ringCircumference;
  const ringColor = ringPct >= 90 ? '#FF6B7D' : ringPct >= 70 ? '#D7A04A' : '#E3A455';

  return (
    <div
      className={cn('relative z-20 flex-shrink-0 border-t border-border bg-background/86 px-4 py-3 shadow-[0_-18px_48px_rgba(0,0,0,0.28)] backdrop-blur-xl', className)}
    >
      <div className="mx-auto max-w-[700px]">
        {/* Workspace selector — only before conversation starts (center only) */}
        {isCenter && (
          <div className="mb-2 flex items-center gap-1">
            <SessionOptionsRow />
          </div>
        )}

        {isCenter && <WorkflowStatusBar />}

        {/* The interactive approve/answer bar is center-only (it reads/acts on the
            current conversation). In the side panel we show a passive notice so the
            user knows the side agent is waiting, without a wrong-target action. */}
        {pendingInteraction && isCenter && <InteractionBar />}
        {pendingInteraction && !isCenter && (
          <div className="mb-1 rounded-md border border-border bg-surface px-3 py-2 text-xs text-foreground-muted">
            该会话正在等待确认 · 请在主面板打开此会话处理
          </div>
        )}

        {!pendingInteraction && (
          <>
            {scopedEditingTurn && (
              <div className="mb-2 flex items-center gap-3 rounded-t-[13px] border border-primary/40 bg-primary/[0.08] px-4 py-2.5 text-xs text-primary">
                <span className="text-[13px]">↺</span>
                <span className="flex-1 truncate">正在修改上一条消息，发送后会回滚并重跑后续工作流</span>
                <button
                  type="button"
                  onClick={() => {
                    cancelEditMessage();
                    setText('');
                  }}
                  className="rounded-md px-2 py-1 font-mono text-[10px] text-foreground-muted hover:bg-white/10 hover:text-foreground"
                >
                  取消
                </button>
              </div>
            )}

            {/* ── A4 references bar ── */}
            {isCenter && referenceCount > 0 && (
              <div className="flex items-center gap-2.5 rounded-t-[10px] border border-b-0 border-border bg-white/[0.03] px-3.5 py-2">
                <span className="flex-shrink-0 font-mono text-[9.5px] tracking-wider text-foreground-muted">
                  引用 · {referenceCount} 处来源
                </span>
                <div className="flex flex-1 gap-1.5 overflow-x-auto">
                  <ReferenceBar className="mb-0 flex-nowrap" />
                </div>
              </div>
            )}

            {isCenter && scopedAttachments.length > 0 && (
              <ComposerContextBar
                attachments={scopedAttachments.map((attachment) => ({
                  id: attachment.id,
                  name: attachment.file.name,
                  type: attachment.file.type || 'application/octet-stream',
                  size: attachment.file.size,
                  uploading: attachment.uploading,
                }))}
                onRemoveAttachment={removeAttachment}
                className={cn(
                  'mb-0 border border-b-0 border-border bg-surface',
                  referenceCount > 0 ? 'border-t-0' : 'rounded-t-[13px]',
                )}
              />
            )}

            {isCenter && <ModeChips />}

            {/* ── Composer card ── */}
            <div
              className={cn(
                'relative rounded-[13px] border shadow-[0_18px_44px_rgba(0,0,0,0.45)] transition-all duration-200',
                contextLimitReached ? 'border-error/35' : 'border-border focus-within:border-primary/50',
                isCenter && (scopedAttachments.length > 0 || referenceCount > 0) && 'rounded-t-none',
              )}
              style={{ background: 'rgba(16,17,19,0.96)' }}
            >
              {isCenter && <ModeDrawer />}

              {contextLimitReached ? (
                /* ── A6 hard block: entire input area replaced ── */
                <>
                  <div className="flex items-start gap-3 px-4 pb-3.5 pt-4">
                    <span className="mt-1 h-2 w-2 flex-shrink-0 rounded-full bg-error shadow-[0_0_10px_rgba(255,107,125,0.6)]" />
                    <div>
                      <div className="text-[13.5px] font-medium text-foreground">
                        上下文已达到 256K 限制，请新建对话
                      </div>
                      <div className="mt-1 text-[11.5px] leading-relaxed text-foreground-muted">
                        当前会话的上下文窗口已用满，继续输入不会被处理。你可以新建一个对话继续这项工作，或导出当前对话作为参考。
                      </div>
                    </div>
                  </div>
                  <div className="flex items-center gap-2.5 px-4 pb-4">
                    <button type="button" className="h-[38px] rounded-[9px] bg-primary px-4 text-[12.5px] font-semibold text-background hover:bg-primary-hover">
                      + 新建对话
                    </button>
                    <button type="button" className="h-[38px] rounded-[9px] border border-border px-4 text-[12.5px] text-foreground-muted hover:border-border-hover hover:text-foreground">
                      导出对话记录
                    </button>
                    <div className="flex-1" />
                    <div className="relative h-[26px] w-[26px] flex-shrink-0">
                      <svg width="26" height="26" viewBox="0 0 26 26" className="-rotate-90">
                        <circle cx="13" cy="13" r="10.5" fill="none" stroke="rgba(255,107,125,0.2)" strokeWidth="3" />
                        <circle
                          cx="13" cy="13" r="10.5" fill="none" stroke="#FF6B7D" strokeWidth="3"
                          strokeLinecap="round" strokeDasharray={2 * Math.PI * 10.5}
                          strokeDashoffset={(2 * Math.PI * 10.5) * (1 - ringPct / 100)}
                        />
                      </svg>
                    </div>
                  </div>
                  <div className="border-t border-dashed border-error/20 px-4 pb-3.5 pt-2.5">
                    <textarea
                      className="pointer-events-none block w-full resize-none border-none bg-transparent p-0 text-[13.5px] text-foreground opacity-30 outline-none"
                      rows={1}
                      placeholder="输入已禁用 · 上下文已满"
                      disabled
                    />
                  </div>
                </>
              ) : (
                <>
                  {/* ── Attachment / reference chips inline (design A2) ── */}
                  <textarea
                    ref={textareaRef}
                    value={text}
                    onChange={(event) => {
                      setText(event.target.value);
                      setInputText(event.target.value);
                    }}
                    onKeyDown={handleKeyDown}
                    placeholder={
                      isStreaming
                        ? t('chat.streaming.placeholder')
                        : `${modePlaceholders[activeMode]} (${t('chat.ctrlEnter')})`
                    }
                    rows={1}
                    disabled={isStreaming || polishing}
                    className="block w-full resize-none overflow-y-auto bg-transparent px-4 pb-1.5 pt-3.5 text-[13.5px] leading-relaxed text-foreground outline-none transition-[height] duration-200 ease-out placeholder:text-foreground-subtle disabled:opacity-50"
                    style={{ height: 'auto' }}
                  />

                  {/* ── Composer row: + / mode-switch / model / ring / actions / send ── */}
                  <div className="flex flex-wrap items-center gap-2 px-3 pb-3 pt-1">
                    {isCenter && (
                      <>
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
                          onClick={() => fileInputRef.current?.click()}
                          disabled={isStreaming}
                          className="flex h-[30px] w-[30px] flex-shrink-0 items-center justify-center rounded-lg border border-border text-foreground-muted transition-colors hover:border-primary/40 hover:text-primary disabled:cursor-not-allowed disabled:opacity-50"
                          title={t('chat.new')}
                        >
                          <Plus className="h-4 w-4" />
                        </button>

                        <ConfigPanel />

                        <button
                          type="button"
                          onClick={() => useModeStore.getState().toggleDrawer()}
                          className={cn(
                            'relative flex h-[30px] w-[30px] flex-shrink-0 items-center justify-center rounded-lg border transition-colors',
                            modeCount > 0
                              ? 'border-primary/40 text-primary'
                              : 'border-border text-foreground-muted hover:border-primary/40 hover:text-primary',
                          )}
                          title="工具板块 · Modes"
                        >
                          <Layers className="h-4 w-4" />
                          {modeCount > 0 && (
                            <span className="absolute -right-1 -top-1 grid h-3.5 w-3.5 place-items-center rounded-full bg-primary text-[8px] font-semibold text-background">
                              {modeCount}
                            </span>
                          )}
                        </button>

                        <ModelSelectorPill />

                        {/* context ring gauge */}
                        {contextUsage && contextUsage.maxTokens > 0 && (
                          <div className="relative h-[30px] w-[30px] flex-shrink-0" title={`上下文占用 ${ringPct}%`}>
                            <svg width="30" height="30" viewBox="0 0 30 30" className="-rotate-90">
                              <circle cx="15" cy="15" r={ringRadius} fill="none" stroke="rgba(235,230,220,0.1)" strokeWidth="3" />
                              <circle
                                cx="15" cy="15" r={ringRadius} fill="none" stroke={ringColor} strokeWidth="3"
                                strokeLinecap="round" strokeDasharray={ringCircumference} strokeDashoffset={ringOffset}
                              />
                            </svg>
                            <span className="absolute inset-0 flex items-center justify-center font-mono text-[7.5px] text-foreground-muted">
                              {ringPct}%
                            </span>
                          </div>
                        )}
                      </>
                    )}

                    <div className="flex-1" />

                    {showExpandToggle && (
                      <button
                        type="button"
                        onClick={() => setExpanded((value) => !value)}
                        className="rounded-md p-1 text-foreground-muted transition-colors hover:bg-primary/10 hover:text-primary"
                        title={expanded ? t('chat.collapse') : t('chat.expand')}
                      >
                        {expanded ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
                      </button>
                    )}

                    {/* Polish */}
                    {polishing ? (
                      <button className="flex h-[30px] items-center gap-1.5 rounded-lg border border-primary/35 px-3 text-[11.5px] text-primary" disabled title={t('chat.polish')}>
                        <Sparkles className="h-3.5 w-3.5 animate-spin" />
                        润色中…
                      </button>
                    ) : originalText ? (
                      <button
                        type="button"
                        onClick={handleRevert}
                        className="flex h-[30px] items-center gap-1.5 rounded-lg border border-border px-3 text-[11.5px] text-foreground-muted transition-colors hover:border-primary/40 hover:text-primary"
                        title={t('chat.revert')}
                        aria-label={t('chat.revert')}
                      >
                        ↺ 还原原文
                      </button>
                    ) : (
                      <button
                        type="button"
                        onClick={handlePolish}
                        disabled={!text.trim() || isStreaming}
                        className={cn(
                          'rounded-md p-1.5 transition-colors',
                          text.trim() && !isStreaming
                            ? 'text-foreground-muted hover:bg-primary/10 hover:text-primary'
                            : 'cursor-not-allowed text-foreground-subtle',
                        )}
                        title={t('chat.polish')}
                        aria-label={t('chat.polish')}
                      >
                        <Sparkles className="h-4 w-4" />
                      </button>
                    )}

                    {/* Voice */}
                    <button className="rounded-md p-1.5 text-foreground-muted transition-colors hover:bg-primary/10 hover:text-primary">
                      <Mic className="h-4 w-4" />
                    </button>

                    {/* Send / Stop */}
                    {isStreaming ? (
                      <button
                        type="button"
                        onClick={handleStop}
                        className="flex h-[38px] w-[38px] flex-shrink-0 items-center justify-center rounded-[10px] border border-error/40 bg-error/[0.08] text-error transition-colors hover:bg-error/[0.16]"
                        title={t('chat.stop')}
                      >
                        <Square className="h-3.5 w-3.5" fill="currentColor" />
                      </button>
                    ) : (
                      <button
                        type="button"
                        onClick={handleSend}
                        disabled={!canSend}
                        className={cn(
                          'flex h-[38px] w-[38px] flex-shrink-0 items-center justify-center rounded-[10px] font-bold transition-all duration-200',
                          canSend
                            ? 'bg-primary text-[#241708] hover:bg-primary-hover active:scale-95'
                            : 'cursor-not-allowed bg-foreground/10 text-foreground-subtle',
                        )}
                      >
                        <ArrowUp className="h-4 w-4" strokeWidth={2.5} />
                      </button>
                    )}
                  </div>
                </>
              )}
            </div>

            <div className="mt-2 flex items-center justify-between font-mono text-[9.5px] text-foreground-subtle">
              <span>Enter 发送 · Shift+Enter 换行</span>
              <span>AI 生成的内容可能不准确，请验证重要信息</span>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

/**
 * Inline model pill — same store wiring as ModelSelector, restyled to the
 * `.pillBtn.mono` atom from the design (used directly in the composer row).
 */
function ModelSelectorPill() {
  const [open, setOpen] = useState(false);
  const { models, selectedModelId, setSelectedModel } = useChatStore();
  const selected = models.find((m) => m.id === selectedModelId);

  return (
    <div className="relative flex-shrink-0">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex h-[30px] items-center gap-1.5 rounded-lg border border-border px-3 font-mono text-[11px] text-foreground-muted transition-colors hover:border-primary/40 hover:text-foreground"
      >
        <span className="max-w-[100px] truncate">{selected?.name ?? '选择模型'}</span>
        <span className="text-[9px] text-foreground-subtle">▾</span>
      </button>

      {open && (
        <>
          <div className="fixed inset-0 z-40" onClick={() => setOpen(false)} />
          <div className="absolute bottom-full left-0 z-50 mb-2 w-[280px] overflow-hidden rounded-[11px] border border-border bg-surface p-1.5 shadow-[0_22px_50px_rgba(0,0,0,0.6)]">
            {models.map((model) => {
              const active = model.id === selectedModelId;
              return (
                <button
                  key={model.id}
                  type="button"
                  onClick={() => {
                    setSelectedModel(model.id);
                    setOpen(false);
                  }}
                  className={cn(
                    'w-full rounded-lg px-3 py-2 text-left transition-colors',
                    active ? 'bg-primary/[0.08]' : 'hover:bg-primary/[0.06]',
                  )}
                >
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-[11.5px] text-foreground">{model.name}</span>
                    {active && <Check className="h-3.5 w-3.5 flex-shrink-0 text-primary" />}
                  </div>
                  <div className="mt-0.5 text-[10.5px] text-foreground-subtle">{model.description}</div>
                </button>
              );
            })}
          </div>
        </>
      )}
    </div>
  );
}
