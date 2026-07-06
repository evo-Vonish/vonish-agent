import { useEffect, useMemo, useRef, useState } from 'react';
import { FileText, Loader2, Send, Sparkles, Square, SlidersHorizontal } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useChatStore } from '@/stores/chatStore';
import { useReferenceStore, type NewReference } from '@/stores/referenceStore';
import { useSelectionStore } from '@/stores/selectionStore';
import { useWorkbenchStore, type WorkbenchTab, type WorkbenchFileActivityStatus } from '@/stores/workbenchStore';

function isSameFileReference(ref: NewReference | null | undefined, tab: WorkbenchTab): boolean {
  const loc = ref?.location;
  if (!loc?.filePath || !tab.path) return false;
  if (loc.filePath !== tab.path) return false;
  if (tab.workspaceId && loc.workspaceId && tab.workspaceId !== loc.workspaceId) return false;
  return true;
}

function fileReference(tab: WorkbenchTab): NewReference {
  return {
    sourceType: 'file-selection',
    sourceId: tab.id,
    title: tab.title || tab.path || '当前文件',
    preview: `当前打开文件：${tab.path || tab.title}`,
    location: {
      filePath: tab.path,
      workspaceId: tab.workspaceId ?? undefined,
    },
    payload: {
      scope: 'active-file',
      kind: tab.kind,
      mimeType: tab.mimeType,
      editable: tab.editable,
    },
  };
}

function inferActivity(prompt: string): WorkbenchFileActivityStatus {
  const text = prompt.toLowerCase();
  if (/(改|修改|编辑|删|删除|替换|更新|修复|重写|调整|优化|edit|modify|change|remove|delete|replace|fix|rewrite|update)/i.test(text)) {
    return 'modifying';
  }
  return 'thinking';
}

export function WorkbenchFileComposer({ tab }: { tab: WorkbenchTab }) {
  const [draft, setDraft] = useState('');
  const [expanded, setExpanded] = useState(false);
  const [focused, setFocused] = useState(false);
  const [hovered, setHovered] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const currentSelection = useSelectionStore((s) => s.current);
  const addReference = useReferenceStore((s) => s.addReference);
  const references = useReferenceStore((s) => s.references);
  const sendMessage = useChatStore((s) => s.sendMessage);
  const stopGeneration = useChatStore((s) => s.stopGeneration);
  const isStreaming = useChatStore((s) => s.isStreaming);
  const setFileActivity = useWorkbenchStore((s) => s.setFileActivity);
  const fileActivity = useWorkbenchStore((s) => s.fileActivities[tab.id]);

  const selectionForThisFile = isSameFileReference(currentSelection?.draft, tab) ? currentSelection?.draft ?? null : null;
  const refsForThisFile = useMemo(
    () =>
      references.filter((ref) => {
        const loc = ref.location;
        if (!loc?.filePath || !tab.path) return false;
        if (loc.filePath !== tab.path) return false;
        return !(tab.workspaceId && loc.workspaceId && tab.workspaceId !== loc.workspaceId);
      }),
    [references, tab.path, tab.workspaceId],
  );
  const busyForThisFile = Boolean(fileActivity) && isStreaming;
  const shouldExpand = !busyForThisFile && (expanded || focused || hovered || Boolean(draft.trim()) || Boolean(selectionForThisFile));

  useEffect(() => {
    if (selectionForThisFile) setExpanded(true);
  }, [selectionForThisFile]);

  useEffect(() => {
    const onFocus = () => {
      setExpanded(true);
      requestAnimationFrame(() => textareaRef.current?.focus());
    };
    window.addEventListener('vonish:focus-workbench-file-composer', onFocus);
    return () => window.removeEventListener('vonish:focus-workbench-file-composer', onFocus);
  }, []);

  useEffect(() => {
    if (!isStreaming) setFileActivity(tab.id, null);
  }, [isStreaming, setFileActivity, tab.id]);

  useEffect(() => {
    if (!shouldExpand) return;
    requestAnimationFrame(() => {
      const el = textareaRef.current;
      if (!el) return;
      el.style.height = 'auto';
      el.style.height = `${Math.min(Math.max(el.scrollHeight, 34), 132)}px`;
    });
  }, [draft, shouldExpand]);

  const submit = () => {
    const text = draft.trim();
    if (!text || isStreaming) return;
    const ref = selectionForThisFile ?? (refsForThisFile.length === 0 ? fileReference(tab) : null);
    if (ref) addReference(ref);
    setFileActivity(tab.id, {
      status: inferActivity(text),
      prompt: text,
      startedAt: Date.now(),
    });
    void sendMessage(text);
    setDraft('');
    setExpanded(false);
    setFocused(false);
    useSelectionStore.getState().setSelection(null);
    window.getSelection()?.removeAllRanges();
  };

  if (!tab.path) return null;

  return (
    <div
      className="relative z-20 shrink-0 border-t border-border bg-background/86 px-4 py-3 shadow-[0_-18px_48px_rgba(0,0,0,0.28)] backdrop-blur-xl"
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
    >
      <div className="mx-auto max-w-[900px]">
        {!shouldExpand ? (
          <button
            type="button"
            onClick={() => {
              if (busyForThisFile) {
                stopGeneration();
                return;
              }
              setExpanded(true);
              requestAnimationFrame(() => textareaRef.current?.focus());
            }}
            className={cn(
              'relative flex h-[50px] w-full items-center justify-between gap-3 rounded-md border px-3 text-sm shadow-[0_10px_40px_rgba(0,0,0,0.22)] transition-all duration-200',
              busyForThisFile
                ? 'border-[#c96a5f]/45 bg-[#2a1714] text-[#f1b3aa] hover:bg-[#351d19]'
                : 'border-border bg-surface text-foreground-muted hover:border-primary/40 hover:bg-surface-elevated hover:text-foreground',
            )}
            style={!busyForThisFile ? { background: 'var(--v-panel)', borderColor: 'var(--v-border)' } : undefined}
          >
            <span className="flex min-w-0 items-center gap-2">
              {busyForThisFile ? <Loader2 className="h-4 w-4 animate-spin" /> : <FileText className="h-4 w-4" />}
              <span className="truncate">{busyForThisFile ? '当前文件任务运行中' : '询问、解释或修改当前文件'}</span>
            </span>
            <span className="min-w-0 max-w-[48%] truncate text-xs text-foreground-subtle">{tab.path}</span>
          </button>
        ) : (
          <>
            <div className="mb-0 rounded-t-md border border-b-0 border-border bg-surface px-3 py-2 text-xs text-foreground-muted">
              <div className="flex items-center gap-2">
                <Sparkles className="h-3.5 w-3.5 text-primary" />
                <span className="min-w-0 flex-1 truncate">
                  {selectionForThisFile
                    ? `引用选区：${selectionForThisFile.title}`
                    : refsForThisFile.length > 0
                      ? `引用当前文件相关内容 ${refsForThisFile.length} 项`
                      : `当前文件：${tab.path}`}
                </span>
                {busyForThisFile && (
                  <span className="flex items-center gap-1 text-primary">
                    <Loader2 className="h-3 w-3 animate-spin" />
                    后台处理中
                  </span>
                )}
              </div>
            </div>
            <div
              className="relative flex items-end gap-2 rounded-b-md border border-border bg-surface px-3 py-2 shadow-[0_10px_40px_rgba(0,0,0,0.22)] transition-all duration-200 focus-within:border-primary/50 focus-within:bg-surface-elevated focus-within:shadow-[0_0_0_1px_var(--v-accent-16),0_12px_48px_rgba(0,0,0,0.30)]"
              style={{
                background: 'var(--v-panel)',
                borderColor: 'var(--v-border)',
              }}
            >
              <div className="mb-1 flex shrink-0 items-center gap-0.5">
                <button
                  type="button"
                  className="rounded-md p-1.5 text-foreground-muted transition-colors hover:bg-primary/10 hover:text-primary"
                  title="当前文件"
                >
                  <FileText className="h-4 w-4" />
                </button>
                <button
                  type="button"
                  className="rounded-md p-1.5 text-foreground-muted transition-colors hover:bg-primary/10 hover:text-primary"
                  title="文件上下文"
                >
                  <SlidersHorizontal className="h-4 w-4" />
                </button>
              </div>
              <textarea
                ref={textareaRef}
                value={draft}
                onFocus={() => setFocused(true)}
                onBlur={() => setFocused(false)}
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' && !event.shiftKey && !event.ctrlKey && !event.metaKey) {
                    event.preventDefault();
                    submit();
                  }
                }}
                rows={1}
                disabled={isStreaming}
                placeholder="告诉 Agent 如何查看、解释或修改这个文件…"
                className="max-h-[132px] min-h-[34px] flex-1 resize-none bg-transparent py-1.5 text-sm leading-5 text-foreground outline-none placeholder:text-foreground-subtle disabled:opacity-55"
              />
              {isStreaming ? (
                <button
                  type="button"
                  onClick={stopGeneration}
                  className="mb-1 grid h-8 w-8 shrink-0 place-items-center rounded-md bg-[#c96a5f] text-white transition-colors hover:bg-[#d9786e]"
                  title="停止当前工作流"
                >
                  <Square className="h-3.5 w-3.5 fill-current" />
                </button>
              ) : (
                <button
                  type="button"
                  onClick={submit}
                  disabled={!draft.trim()}
                  className={cn(
                    'mb-1 grid h-8 w-8 shrink-0 place-items-center rounded-md transition-colors',
                    draft.trim()
                      ? 'bg-primary text-background hover:bg-primary-hover'
                      : 'cursor-not-allowed bg-white/[0.08] text-foreground-subtle',
                  )}
                  title="发送到对话工作流"
                >
                  <Send className="h-4 w-4" />
                </button>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
