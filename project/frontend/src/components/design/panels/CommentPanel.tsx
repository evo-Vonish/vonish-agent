import { useCallback, useState } from 'react';
import { CheckCircle2, CornerDownRight, MessageSquarePlus, X } from 'lucide-react';
import { PanelShell } from './PanelShell';
import { cn, formatTime } from '@/lib/utils';
import { designBridge } from '@/lib/designBridge';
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
 * Comment mode panel — anchored feedback over the live canvas selection.
 * Selecting an element on the canvas anchors the comment; with no selection the
 * comment is page-level. On send it records the comment on the active page, queues
 * a single structured anchor line as a [工作区事件], and sends the comment text as a
 * normal design-surface user message (the queued event rides the same send).
 */
export function CommentPanel() {
  const [text, setText] = useState('');
  const activePage = useDesignStore((s) => s.pages.find((p) => p.id === s.activePageId) ?? null);
  const selectedAnchor = useDesignStore((s) => s.selectedAnchor);
  const setSelectedAnchor = useDesignStore((s) => s.setSelectedAnchor);
  const addComment = useDesignStore((s) => s.addComment);
  const resolveComment = useDesignStore((s) => s.resolveComment);
  const queueEvent = useDesignStore((s) => s.queueEvent);
  const isStreaming = useChatStore((s) => s.isStreaming);

  const hasHtml = Boolean(activePage?.html);
  const canSend = Boolean(text.trim()) && hasHtml && !isStreaming;

  const clearSelection = useCallback(() => {
    setSelectedAnchor(null);
    designBridge.clearSelection();
  }, [setSelectedAnchor]);

  const handleSend = useCallback(() => {
    const trimmed = text.trim();
    if (!trimmed || !activePage?.html || isStreaming) return;
    const anchor = selectedAnchor;
    addComment(activePage.id, { anchor, text: trimmed });
    const line = anchor
      ? anchorEventLine(activePage.title, activePage.revision, anchor)
      : `用户对页面「${activePage.title}」(修订 ${activePage.revision}) 发表整页评论。`;
    queueEvent(line);
    void useChatStore.getState().sendMessage(trimmed);
    setText('');
    // keep the current selection so follow-up comments stay anchored
  }, [text, activePage, isStreaming, selectedAnchor, addComment, queueEvent]);

  const comments = [...(activePage?.comments ?? [])].reverse();

  return (
    <PanelShell title="评论">
      <div className="flex flex-col gap-4 p-4">
        {/* Selection chip / anchoring hint */}
        {selectedAnchor ? (
          <div className="flex items-center gap-1.5 rounded-lg border border-primary/30 bg-primary/10 px-2.5 py-1.5">
            <span className="min-w-0 flex-1 truncate text-xs text-primary">
              <span className="font-mono">{`<${selectedAnchor.tag}>`}</span>
              {selectedAnchor.text ? ` · ${truncate(selectedAnchor.text, 24)}` : ''}
            </span>
            <button
              type="button"
              onClick={clearSelection}
              title="取消锚定"
              className="flex h-5 w-5 flex-shrink-0 items-center justify-center rounded text-primary transition-colors hover:bg-primary/15"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        ) : (
          <p className="rounded-lg border border-dashed border-border px-2.5 py-2 text-[11px] leading-relaxed text-foreground-muted">
            点击画布中的元素来锚定评论；不选择则为页面级评论
          </p>
        )}

        {/* Composer */}
        <div className="flex flex-col gap-2">
          <textarea
            value={text}
            onChange={(event) => setText(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) {
                event.preventDefault();
                handleSend();
              }
            }}
            rows={3}
            placeholder={hasHtml ? '写下你的评论…' : '当前页面没有内容'}
            disabled={!hasHtml}
            className="w-full resize-none rounded-lg border border-border bg-background px-3 py-2 text-xs leading-relaxed text-foreground outline-none transition-colors placeholder:text-foreground-subtle focus:border-primary/50 disabled:opacity-50"
          />
          <button
            type="button"
            onClick={handleSend}
            disabled={!canSend}
            className={cn(
              'flex h-8 items-center justify-center gap-1.5 rounded-lg text-xs font-medium transition-colors',
              canSend
                ? 'bg-primary text-background hover:bg-primary-hover'
                : 'cursor-not-allowed bg-foreground/10 text-foreground-subtle',
            )}
          >
            发送给 Vonish
          </button>
        </div>

        {/* History */}
        <div className="flex flex-col gap-2">
          {comments.length === 0 ? (
            <div className="flex flex-col items-center gap-2 rounded-lg border border-dashed border-border py-8 text-center">
              <MessageSquarePlus className="h-5 w-5 text-foreground-subtle" />
              <p className="text-xs text-foreground-muted">点击画布中的元素来锚定一条评论</p>
            </div>
          ) : (
            comments.map((comment) => (
              <div
                key={comment.id}
                className="flex flex-col gap-1.5 rounded-lg border border-border bg-background px-3 py-2.5"
              >
                <div className="flex items-start gap-2">
                  <span
                    className={cn(
                      'mt-1 h-1.5 w-1.5 flex-shrink-0 rounded-full',
                      comment.status === 'resolved' ? 'bg-foreground-subtle' : 'bg-primary',
                    )}
                  />
                  <p
                    className={cn(
                      'min-w-0 flex-1 whitespace-pre-wrap break-words text-xs leading-relaxed',
                      comment.status === 'resolved'
                        ? 'text-foreground-subtle line-through'
                        : 'text-foreground',
                    )}
                  >
                    {comment.text}
                  </p>
                </div>
                {comment.anchor && (
                  <div className="flex items-start gap-1 pl-3.5 text-[10.5px] text-foreground-subtle">
                    <CornerDownRight className="mt-0.5 h-3 w-3 flex-shrink-0" />
                    <span className="min-w-0 break-words">
                      <span className="font-mono">{`<${comment.anchor.tag}>`}</span>
                      {comment.anchor.text ? ` ${truncate(comment.anchor.text, 40)}` : ''}
                    </span>
                  </div>
                )}
                <div className="flex items-center justify-between pl-3.5">
                  <span className="text-[10px] text-foreground-subtle">{formatTime(comment.createdAt)}</span>
                  {comment.status === 'sent' && (
                    <button
                      type="button"
                      onClick={() => resolveComment(activePage!.id, comment.id)}
                      className="flex items-center gap-1 rounded px-1.5 py-0.5 text-[10.5px] text-foreground-muted transition-colors hover:bg-primary/10 hover:text-primary"
                    >
                      <CheckCircle2 className="h-3 w-3" />
                      标记解决
                    </button>
                  )}
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </PanelShell>
  );
}
