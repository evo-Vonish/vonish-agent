import { useEffect, useMemo, useRef, useState } from 'react';
import { MessageSquarePlus, Send, X } from 'lucide-react';
import { cn } from '@/lib/utils';
import { designBridge } from '@/lib/designBridge';
import { popoverPosition } from '@/lib/selectionRef';
import { useDesignStore } from '@/stores/designStore';
import { useChatStore } from '@/stores/chatStore';
import type { DesignAnchor } from '@/lib/designRuntime';

/** Trim + hard-truncate with an ellipsis (kept single-line for event lines). */
function truncate(value: string, max: number): string {
  const text = (value ?? '').replace(/\s+/g, ' ').trim();
  return text.length > max ? `${text.slice(0, max)}…` : text;
}

/** The single compact anchor line the agent reads for an element-anchored comment. */
function anchorEventLine(title: string, revision: number, anchor: DesignAnchor): string {
  return (
    `用户在页面「${title}」(修订 ${revision}) 对元素发表评论 —— ` +
    `元素: ${anchor.tag} [data-design-id=${anchor.designId ?? '无'}] ` +
    `路径: ${anchor.domPath} 文本: "${anchor.text}" ` +
    `邻域: parent=${anchor.parentTag ?? '无'} prev=${anchor.prevTag ?? '无'} next=${anchor.nextTag ?? '无'} ` +
    `附近文本: "${truncate(anchor.nearbyText, 60)}"。`
  );
}

/**
 * Floating anchored-comment popover — the Design twin of the Workbench
 * SelectionToolbar (select text → floating 回复/引用 pill). Selecting an
 * element on the canvas in comment mode pops a small action pill next to it;
 * 「评论」 expands it into a compact composer. Sending records the comment,
 * queues the structured anchor line as a [工作区事件], and sends the comment
 * text as a normal design-surface message. No side panel involved.
 *
 * Position: the runtime reports the element rect in IFRAME layout coordinates
 * (the constant design viewport); we project it to screen space through the
 * iframe's bounding rect (which already carries the artboard scale).
 */
export function CommentPopover() {
  const mode = useDesignStore((s) => s.activeDesignMode);
  const anchor = useDesignStore((s) => s.selectedAnchor);
  const setSelectedAnchor = useDesignStore((s) => s.setSelectedAnchor);
  const addComment = useDesignStore((s) => s.addComment);
  const queueEvent = useDesignStore((s) => s.queueEvent);
  const activePage = useDesignStore((s) => s.pages.find((p) => p.id === s.activePageId) ?? null);
  const isStreaming = useChatStore((s) => s.isStreaming);

  const [stage, setStage] = useState<'pill' | 'composer'>('pill');
  const [text, setText] = useState('');
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  // Re-project on window resizes (the artboard rescales with the layout).
  const [resizeTick, setResizeTick] = useState(0);
  useEffect(() => {
    const onResize = () => setResizeTick((t) => t + 1);
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  // Leaving comment mode or losing the selection collapses back to the pill.
  useEffect(() => {
    if (!anchor || mode !== 'comment') setStage('pill');
  }, [anchor, mode]);

  useEffect(() => {
    if (stage === 'composer') textareaRef.current?.focus();
  }, [stage]);

  const visible = mode === 'comment' && Boolean(anchor) && Boolean(activePage?.html);

  const pos = useMemo(() => {
    if (!visible || !anchor?.rect) return null;
    const frame = document.querySelector<HTMLIFrameElement>('#design-canvas-root iframe');
    if (!frame) return null;
    const fr = frame.getBoundingClientRect();
    // displayed / layout width = the artboard scale (1 when rendered natural)
    const scale = frame.offsetWidth > 0 ? fr.width / frame.offsetWidth : 1;
    const left = fr.left + anchor.rect.x * scale;
    const top = fr.top + anchor.rect.y * scale;
    const rect = { left, top, bottom: top + anchor.rect.height * scale };
    return stage === 'composer' ? popoverPosition(rect, 320, 190) : popoverPosition(rect, 190, 40);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [visible, anchor, stage, resizeTick]);

  if (!visible || !pos || !anchor || !activePage) return null;

  const clearSelection = () => {
    setSelectedAnchor(null);
    designBridge.clearSelection();
    setStage('pill');
  };

  const canSend = Boolean(text.trim()) && !isStreaming;

  const handleSend = () => {
    const trimmed = text.trim();
    if (!trimmed || isStreaming) return;
    addComment(activePage.id, { anchor, text: trimmed });
    queueEvent(anchorEventLine(activePage.title, activePage.revision, anchor));
    void useChatStore.getState().sendMessage(trimmed);
    setText('');
    clearSelection();
  };

  if (stage === 'pill') {
    return (
      <div
        className="fixed z-[70] flex items-center gap-1 rounded-lg border border-border bg-surface p-1 shadow-[0_10px_30px_rgba(0,0,0,0.45)]"
        style={{ left: pos.left, top: pos.top }}
        onMouseDown={(event) => event.preventDefault()}
      >
        <button
          type="button"
          onClick={() => setStage('composer')}
          className="flex items-center gap-1 rounded-md bg-primary/15 px-2 py-1 text-[11.5px] text-primary transition-colors hover:bg-primary/25"
        >
          <MessageSquarePlus className="h-3.5 w-3.5" /> 评论
        </button>
        <button
          type="button"
          onClick={clearSelection}
          className="flex items-center gap-1 rounded-md px-2 py-1 text-[11.5px] text-foreground-muted transition-colors hover:bg-white/[0.06] hover:text-foreground"
        >
          <X className="h-3.5 w-3.5" /> 取消
        </button>
      </div>
    );
  }

  return (
    <div
      className="fixed z-[70] w-[calc(100vw-24px)] max-w-80 rounded-xl border border-border bg-surface p-2.5 shadow-[0_10px_30px_rgba(0,0,0,0.45)]"
      style={{ left: pos.left, top: pos.top }}
    >
      <div className="mb-1.5 flex items-center gap-1.5">
        <span className="min-w-0 flex-1 truncate text-[11px] text-foreground-muted">
          <span className="font-mono text-primary">{`<${anchor.tag}>`}</span>
          {anchor.text ? ` · ${truncate(anchor.text, 28)}` : ''}
        </span>
        <button
          type="button"
          onClick={() => setStage('pill')}
          title="收起"
          className="flex h-5 w-5 flex-shrink-0 items-center justify-center rounded text-foreground-subtle transition-colors hover:bg-surface-hover hover:text-foreground"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>
      <textarea
        ref={textareaRef}
        value={text}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === 'Escape') {
            event.stopPropagation();
            setStage('pill');
          } else if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) {
            event.preventDefault();
            handleSend();
          }
        }}
        rows={3}
        placeholder="写下你的评论…"
        className="w-full resize-none rounded-lg border border-border bg-background px-2.5 py-2 text-xs leading-relaxed text-foreground outline-none transition-colors placeholder:text-foreground-subtle focus:border-primary/50"
      />
      <div className="mt-1.5 flex justify-end">
        <button
          type="button"
          onClick={handleSend}
          disabled={!canSend}
          className={cn(
            'flex h-7 items-center gap-1.5 rounded-md px-2.5 text-xs font-medium transition-colors',
            canSend
              ? 'bg-primary text-background hover:bg-primary-hover'
              : 'cursor-not-allowed bg-foreground/10 text-foreground-subtle',
          )}
        >
          <Send className="h-3 w-3" />
          发送给 澈
        </button>
      </div>
    </div>
  );
}
