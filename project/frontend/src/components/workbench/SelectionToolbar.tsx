import { useEffect } from 'react';
import { Copy, MessageSquareQuote, Sparkles } from 'lucide-react';
import { useSelectionStore } from '@/stores/selectionStore';
import { useUIStore } from '@/stores/uiStore';
import { useReferenceStore } from '@/stores/referenceStore';
import { useInlinePromptStore } from '@/stores/inlinePromptStore';
import { useWorkbenchStore, type WorkbenchTab } from '@/stores/workbenchStore';
import { getActiveSelection, popoverPosition, truncatePreview } from '@/lib/selectionRef';
import { SELECTION_LABELS } from './selectionActions';
import type { ReferenceSourceType } from '@/types';
import type { NewReference } from '@/stores/referenceStore';
import { useReferenceTargetsActiveWorkbenchFile } from './fileComposerState';

/**
 * Global selection toolbar. Watches DOM text selections inside
 * `[data-quote-source]` regions (chat, markdown preview) and shows Quote / Ask AI.
 * CodeMirror selections are fed in by CodeEditor's own listener. Ctrl/Cmd+I opens
 * the inline prompt for the current selection.
 */
export function SelectionToolbar() {
  const current = useSelectionStore((s) => s.current);
  const setSelection = useSelectionStore((s) => s.setSelection);
  const addReference = useReferenceStore((s) => s.addReference);
  const openPrompt = useInlinePromptStore((s) => s.openPrompt);
  const targetsActiveFileComposer = useReferenceTargetsActiveWorkbenchFile(current?.draft);

  useEffect(() => {
    const onMouseUp = (event: MouseEvent) => {
      const sel = getActiveSelection();
      if (!sel) return;
      const rect =
        sel.rect && (sel.rect.width > 0 || sel.rect.height > 0)
          ? sel.rect
          : { left: event.clientX, top: event.clientY, right: event.clientX, bottom: event.clientY };
      const range = window.getSelection()?.getRangeAt(0);
      const node = range?.commonAncestorContainer;
      const el = node?.nodeType === Node.ELEMENT_NODE ? (node as Element) : node?.parentElement;
      if (!el || el.closest('.cm-editor')) return; // CodeMirror handles its own selection
      const host = el.closest<HTMLElement>('[data-quote-source]');
      if (!host) return;
      if (el.closest('[data-quote-card]')) return;
      const sourceType = (host.dataset.quoteSource || 'chat') as ReferenceSourceType;
      setSelection({
        origin: 'dom',
        rect,
        draft: {
          sourceType,
          sourceId: host.dataset.quoteMsg || undefined,
          title: truncatePreview(sel.text, 42),
          preview: truncatePreview(sel.text, 600),
          location: {
            filePath: host.dataset.quoteFile || undefined,
            workspaceId: host.dataset.quoteWs || undefined,
            messageId: host.dataset.quoteMsg || undefined,
            blockType: host.dataset.quoteBlocktype || undefined,
          },
        },
      });
    };
    const onSelChange = () => {
      const s = window.getSelection();
      if (!s || s.isCollapsed) useSelectionStore.getState().clearOrigin('dom');
    };
    document.addEventListener('mouseup', onMouseUp);
    document.addEventListener('selectionchange', onSelChange);
    return () => {
      document.removeEventListener('mouseup', onMouseUp);
      document.removeEventListener('selectionchange', onSelChange);
    };
  }, [setSelection]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'i') {
        const cur = useSelectionStore.getState().current;
        if (cur) {
          event.preventDefault();
          if (selectionTargetsActiveWorkbenchFile(cur.draft)) {
            useUIStore.getState().focusComposer();
            return;
          }
          openPrompt(cur.draft, popoverPosition(cur.rect, 340, 150));
          setSelection(null);
        }
      } else if (event.key === 'Escape') {
        if (useSelectionStore.getState().current) setSelection(null);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [openPrompt, setSelection]);

  if (!current) return null;
  const pos = popoverPosition(current.rect, 220, 40);

  return (
    <div
      className="fixed z-[70] flex items-center gap-1 rounded-lg border border-border bg-surface p-1 shadow-[0_10px_30px_rgba(0,0,0,0.45)]"
      style={{ left: pos.left, top: pos.top }}
      onMouseDown={(event) => event.preventDefault()}
      onMouseEnter={() => useSelectionStore.getState().cancelClear()}
      onMouseLeave={() => useSelectionStore.getState().scheduleClear(current.origin)}
    >
      <button
        onClick={() => {
          if (targetsActiveFileComposer) {
            useUIStore.getState().focusComposer();
            return;
          }
          openPrompt(current.draft, popoverPosition(current.rect, 340, 150));
          setSelection(null);
        }}
        className="flex min-h-10 items-center gap-1 rounded-md bg-primary/15 px-2 py-1 text-[11.5px] text-primary-hover transition-colors hover:bg-primary/25 sm:min-h-0"
      >
        <Sparkles className="h-3.5 w-3.5" /> {SELECTION_LABELS.reply}
      </button>
      <button
        onClick={() => {
          addReference(current.draft);
          setSelection(null);
          window.getSelection()?.removeAllRanges();
        }}
        className="flex min-h-10 items-center gap-1 rounded-md border border-border px-2 py-1 text-[11.5px] text-foreground transition-colors hover:bg-white/[0.08] sm:min-h-0"
      >
        <MessageSquareQuote className="h-3.5 w-3.5" /> {SELECTION_LABELS.quote}
      </button>
      <button
        onClick={() => {
          void navigator.clipboard?.writeText(current.draft.preview).catch(() => {});
          setSelection(null);
          window.getSelection()?.removeAllRanges();
        }}
        className="flex min-h-10 items-center gap-1 rounded-md px-2 py-1 text-[11.5px] text-foreground-muted transition-colors hover:bg-white/[0.06] hover:text-foreground sm:min-h-0"
      >
        <Copy className="h-3.5 w-3.5" /> {SELECTION_LABELS.copy}
      </button>
    </div>
  );
}

function selectionTargetsActiveWorkbenchFile(ref: NewReference | null | undefined): boolean {
  const state = useWorkbenchStore.getState();
  const filePath = ref?.location?.filePath;
  const workspaceId = ref?.location?.workspaceId;
  if (!filePath) return false;
  const activeTab: WorkbenchTab | undefined = state.tabs.find((tab: WorkbenchTab) => tab.id === state.activeTabId);
  if (activeTab?.type !== 'file' || !activeTab.path) return false;
  if (activeTab.path !== filePath) return false;
  return !(activeTab.workspaceId && workspaceId && activeTab.workspaceId !== workspaceId);
}
