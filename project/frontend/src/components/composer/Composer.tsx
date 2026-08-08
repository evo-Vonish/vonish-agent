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
import { InteractionBar } from './InteractionBar';
import { ReferenceBar } from './ReferenceBar';
import { SessionOptionsRow } from './SessionOptionsRow';
import { WorkflowStatusBar } from './WorkflowStatusBar';
import { useReferenceStore, type NewReference } from '@/stores/referenceStore';
import { useSelectionStore } from '@/stores/selectionStore';
import { useWorkbenchStore, type WorkbenchTab } from '@/stores/workbenchStore';
import {
  useScopedConversationId,
  useScopedDraft,
  useScopedIsStreaming,
  useScopedPendingInteraction,
} from '@/hooks/useConversationScope';

interface ComposerProps {
  className?: string;
  /** When set, this is the SAME composer moved onto an open workbench file:
   *  it auto-attaches the file (or a selection within it) as a reference on send
   *  and shows a "当前文件" chip. Absent = the normal center/side composer. */
  fileTab?: WorkbenchTab;
}

/** A reference chip describing an open workbench file (auto-attached on send). */
function fileTabReference(tab: WorkbenchTab): NewReference {
  return {
    sourceType: 'file-selection',
    sourceId: tab.id,
    title: tab.title || tab.path || '当前文件',
    preview: `当前打开文件：${tab.path || tab.title}`,
    location: { filePath: tab.path, workspaceId: tab.workspaceId ?? undefined },
    payload: { scope: 'active-file', kind: tab.kind, mimeType: tab.mimeType, editable: tab.editable },
  };
}

function refTargetsTab(ref: NewReference | null | undefined, tab: WorkbenchTab): boolean {
  const loc = ref?.location;
  if (!loc?.filePath || !tab.path || loc.filePath !== tab.path) return false;
  return !(tab.workspaceId && loc.workspaceId && tab.workspaceId !== loc.workspaceId);
}

/** Guess whether a file prompt edits vs merely inspects — drives the preview badge. */
function inferFileActivity(prompt: string): 'thinking' | 'modifying' {
  return /(改|修改|编辑|删|删除|替换|更新|修复|重写|调整|优化|edit|modify|change|remove|delete|replace|fix|rewrite|update)/i.test(
    prompt,
  )
    ? 'modifying'
    : 'thinking';
}

const LINE_HEIGHT = 22;
const MAX_COLLAPSED_ROWS = 3;
const MIN_ROWS = 1;
const MAX_EXPANDED_HEIGHT = 320;
const ACCEPTED_FILES = '.txt,.md,.markdown,.pdf,.doc,.docx,.ppt,.pptx,.jpg,.jpeg,.png,.webp,.gif';
const modePlaceholders: Record<'chat' | 'build' | 'design', string> = {
  chat: 'Ask, compare, or reason through evidence',
  build: 'Describe a task or ask a question',
  design: '描述你想要的设计…',
};

export function Composer({ className, fileTab }: ComposerProps) {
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
  const addReference = useReferenceStore((state) => state.addReference);
  const references = useReferenceStore((state) => state.references);
  const currentSelection = useSelectionStore((state) => state.current);
  const setFileActivity = useWorkbenchStore((state) => state.setFileActivity);
  const modeCount = useModeStore((state) => state.pendingModes.length);
  const activeMode = useUIStore((state) => state.activeMode);
  const isMobile = useUIStore((state) => state.isMobile);
  // The design surface strips session-scaffolding affordances (workspace
  // selector, capability cards) — the design chat column drives the canvas,
  // not a general-purpose session.
  const isDesign = activeMode === 'design';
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

  const isLoadingConversation = useChatStore((s) => s.isLoadingConversation);

  const handleSend = useCallback(() => {
    const trimmed = text.trim();
    // References/attachments only participate on the center conversation this phase.
    const extras = isCenter ? scopedAttachments.length + referenceCount + modeCount : 0;
    // isLoadingConversation: block sends into a conversation whose message load
    // hasn't been confirmed complete (owner rule — no acting on half-loaded state).
    if ((!trimmed && extras === 0) || isStreaming || contextLimitReached || (isCenter && isLoadingConversation)) return;
    // Workbench file composer: auto-attach the file (or a selection within it) as
    // a reference so "改这个文件" always carries its target — same behavior the
    // old clone had, now on the real composer.
    if (fileTab?.path) {
      const selDraft = currentSelection?.draft;
      const alreadyReferenced = references.some((ref) => refTargetsTab(ref, fileTab));
      const ref = refTargetsTab(selDraft, fileTab)
        ? selDraft ?? null
        : alreadyReferenced
          ? null
          : fileTabReference(fileTab);
      if (ref) addReference(ref);
      useSelectionStore.getState().setSelection(null);
      if (trimmed) {
        setFileActivity(fileTab.id, { status: inferFileActivity(trimmed), prompt: trimmed, startedAt: Date.now() });
      }
    }
    void sendMessage(trimmed, scopedConversationId ? { targetConversationId: scopedConversationId } : undefined);
    setText('');
    setInputText('');
    setExpanded(false);
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto';
    }
  }, [
    addReference,
    contextLimitReached,
    currentSelection,
    fileTab,
    isCenter,
    isLoadingConversation,
    isStreaming,
    references,
    referenceCount,
    modeCount,
    scopedAttachments.length,
    scopedConversationId,
    sendMessage,
    setFileActivity,
    setInputText,
    text,
  ]);

  // Clear the file preview badge when this file's turn finishes streaming.
  useEffect(() => {
    if (fileTab && !isStreaming) setFileActivity(fileTab.id, null);
  }, [fileTab, isStreaming, setFileActivity]);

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
      // A phone keyboard's Enter key should insert a newline. Sending remains an
      // explicit tap on the arrow button, which avoids accidental submissions.
      if (isMobile) return;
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
    [handleSend, isMobile, text],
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
    !(isCenter && isLoadingConversation) &&
    (Boolean(text.trim()) || (isCenter && (scopedAttachments.length > 0 || referenceCount > 0 || modeCount > 0)));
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
      className={cn(
        'va-mobile-safe-composer relative z-20 flex-shrink-0 bg-background px-3 pb-2 pt-2 sm:px-4 sm:pb-4 sm:pt-2',
        isMobile && 'va-mobile-runtime',
        className,
      )}
    >
      <div className="va-conversation-column mx-auto">
        {/* Workspace selector — only before conversation starts (center only,
            not on the design surface) */}
        {isCenter && !isDesign && (
          <div className="mb-2 flex items-center gap-1">
            <SessionOptionsRow />
          </div>
        )}

        {isCenter && <WorkflowStatusBar />}

        {/* Workbench file context — the same composer, now anchored to an open
            file. Shows which file the message will reference. */}
        {fileTab?.path && (
          <div className="mb-1.5 flex items-center gap-2 rounded-md border border-border bg-surface px-3 py-1.5 text-xs text-foreground-muted">
            <Sparkles className="h-3.5 w-3.5 shrink-0 text-primary" />
            <span className="min-w-0 flex-1 truncate">当前文件：{fileTab.path}</span>
          </div>
        )}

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

            {isCenter && !isDesign && modeCount > 0 && (
              <ModeChips stacked={scopedAttachments.length > 0 || referenceCount > 0} />
            )}

            {/* ── Composer card ── */}
            <div
              className={cn(
                'relative rounded-2xl border bg-surface-elevated shadow-[0_4px_16px_rgba(0,0,0,0.18)] transition-colors duration-150',
                contextLimitReached ? 'border-error/35' : 'border-border focus-within:border-primary/50',
                isCenter && (scopedAttachments.length > 0 || referenceCount > 0 || modeCount > 0) && 'rounded-t-none',
              )}
            >
              {isCenter && !isDesign && <ModeDrawer />}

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
                  <div className="flex flex-wrap items-center gap-2.5 px-3 pb-3 sm:px-4 sm:pb-4">
                    <button type="button" className="h-[38px] rounded-md bg-primary px-4 text-[12.5px] font-semibold text-background hover:bg-primary-hover">
                      + 新建对话
                    </button>
                    <button type="button" className="h-[38px] rounded-md border border-border px-4 text-[12.5px] text-foreground-muted hover:border-border-hover hover:text-foreground">
                      导出对话记录
                    </button>
                    <div className="hidden flex-1 sm:block" />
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
                        : isMobile
                          ? modePlaceholders[activeMode]
                          : `${modePlaceholders[activeMode]} (${t('chat.ctrlEnter')})`
                    }
                    rows={1}
                    disabled={isStreaming || polishing}
                    className="block w-full resize-none overflow-y-auto bg-transparent px-3 pb-1.5 pt-3 text-[16px] leading-relaxed text-foreground outline-none transition-[height] duration-200 ease-out placeholder:text-foreground-subtle disabled:opacity-50 sm:px-4 sm:pt-3.5 sm:text-[15px]"
                    style={{ height: 'auto' }}
                  />

                  {/* ── Composer row: + / mode-switch / model / ring / actions / send ── */}
                  <div className="flex flex-nowrap items-center gap-1.5 px-2.5 pb-2.5 pt-1 sm:gap-2 sm:px-3 sm:pb-3">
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
                          className="flex h-10 w-10 flex-shrink-0 items-center justify-center rounded-full text-foreground-muted transition-colors hover:bg-white/[0.06] hover:text-foreground disabled:cursor-not-allowed disabled:opacity-50 sm:h-8 sm:w-8"
                          title={t('chat.new')}
                        >
                          <Plus className="h-4 w-4" />
                        </button>

                        {!isDesign && (
                          <button
                            type="button"
                            onClick={() => useModeStore.getState().toggleDrawer()}
                            className={cn(
                              'relative flex h-10 w-10 flex-shrink-0 items-center justify-center rounded-full transition-colors sm:h-8 sm:w-8',
                              modeCount > 0
                                ? 'bg-primary/[0.10] text-primary'
                                : 'text-foreground-muted hover:bg-white/[0.06] hover:text-foreground',
                            )}
                            title="添加能力卡片"
                          >
                            <Layers className="h-4 w-4" />
                            {modeCount > 0 && (
                              <span className="absolute -right-1 -top-1 grid h-3.5 w-3.5 place-items-center rounded-full bg-primary text-[8px] font-semibold text-background">
                                {modeCount}
                              </span>
                            )}
                          </button>
                        )}

                        <ModelSelectorPill />

                        {/* context ring gauge */}
                        {!isMobile && contextUsage && contextUsage.maxTokens > 0 && (
                          <div className="relative hidden h-[30px] w-[30px] flex-shrink-0 sm:block" title={`上下文占用 ${ringPct}%`}>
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

                    {showExpandToggle && !isMobile && (
                      <button
                        type="button"
                        onClick={() => setExpanded((value) => !value)}
                        className="hidden rounded-md p-1 text-foreground-muted transition-colors hover:bg-primary/10 hover:text-primary sm:block"
                        title={expanded ? t('chat.collapse') : t('chat.expand')}
                      >
                        {expanded ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
                      </button>
                    )}

                    {/* Polish */}
                    {polishing ? (
                      <button className="hidden h-[30px] items-center gap-1.5 rounded-lg border border-primary/35 px-3 text-[11.5px] text-primary sm:flex" disabled title={t('chat.polish')}>
                        <Sparkles className="h-3.5 w-3.5 animate-spin" />
                        润色中…
                      </button>
                    ) : originalText ? (
                      <button
                        type="button"
                        onClick={handleRevert}
                        className="hidden h-[30px] items-center gap-1.5 rounded-lg border border-border px-3 text-[11.5px] text-foreground-muted transition-colors hover:border-primary/40 hover:text-primary sm:flex"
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
                          'hidden h-10 w-10 place-items-center rounded-md transition-colors min-[360px]:grid sm:h-auto sm:w-auto sm:p-1.5',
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
                    <button className={cn('hidden h-8 w-8 place-items-center rounded-full text-foreground-muted transition-colors hover:bg-white/[0.06] hover:text-foreground', !isMobile && 'sm:grid')}>
                      <Mic className="h-4 w-4" />
                    </button>

                    {/* Send / Stop */}
                    {isStreaming ? (
                      <button
                        type="button"
                        onClick={handleStop}
                        className="flex h-11 w-11 flex-shrink-0 items-center justify-center rounded-full border border-error/40 bg-error/[0.08] text-error transition-colors hover:bg-error/[0.16] sm:h-9 sm:w-9"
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
                          'flex h-11 w-11 flex-shrink-0 items-center justify-center rounded-full font-bold transition-colors duration-150 sm:h-9 sm:w-9',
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
        className="flex h-10 max-w-[120px] items-center gap-1 rounded-full bg-white/[0.055] px-3 text-[12.5px] font-medium text-foreground-muted transition-colors hover:bg-white/[0.08] hover:text-foreground sm:h-8 sm:max-w-none sm:gap-1.5"
      >
        <span className="max-w-[76px] truncate sm:max-w-[100px]">{selected?.name ?? '选择模型'}</span>
        <span className="text-[9px] text-foreground-subtle">▾</span>
      </button>

      {open && (
        <>
          <div className="fixed inset-0 z-40" onClick={() => setOpen(false)} />
          <div className="fixed inset-x-3 bottom-[calc(104px+env(safe-area-inset-bottom))] z-50 max-h-[52dvh] w-auto overflow-y-auto rounded-xl border border-border bg-surface p-1.5 shadow-[0_22px_50px_rgba(0,0,0,0.6)] sm:absolute sm:inset-x-auto sm:bottom-full sm:left-0 sm:mb-2 sm:max-h-none sm:w-[280px]">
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
