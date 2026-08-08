import { memo, useRef, useEffect, useState, useCallback, useLayoutEffect, useMemo } from 'react';
import { cn } from '@/lib/utils';
import type { Message } from '@/types';
import { MessageBubble } from './MessageBubble';
import { WelcomeScreen } from './WelcomeScreen';
import { useChatStore } from '@/stores/chatStore';
import { useUIStore } from '@/stores/uiStore';
import { useScopedMessages, useScopedIsStreaming, useScopedConversationId } from '@/hooks/useConversationScope';
import { Loader2, MessageSquare, Palette } from 'lucide-react';

interface MessageStreamProps {
  className?: string;
}

const VIRTUALIZE_AFTER = 80;
const ESTIMATED_MESSAGE_HEIGHT = 220;
const OVERSCAN_PX = 1800;

function estimateMessageHeight(message: Message): number {
  if (message.role === 'user') return 92;
  const segmentCount = message.segments?.length ?? 0;
  const toolCount = message.toolCalls?.length ?? 0;
  const contentLength = message.content?.length ?? 0;
  const fileCount = message.files?.length ?? 0;
  if (segmentCount || toolCount) return 260 + (segmentCount + toolCount) * 52;
  return Math.max(140, Math.min(720, 130 + Math.ceil(contentLength / 95) * 24 + fileCount * 48));
}

function measuredOrEstimatedHeight(message: Message, measured: number | undefined): number {
  return measured && measured > 0 ? measured : estimateMessageHeight(message);
}

function findStartIndex(offsets: number[], target: number): number {
  let lo = 0;
  let hi = Math.max(0, offsets.length - 2);
  while (lo < hi) {
    const mid = Math.floor((lo + hi) / 2);
    if (offsets[mid + 1] < target) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

const VirtualMessageRow = memo(function VirtualMessageRow({
  message,
  dimmed,
  onMeasure,
}: {
  message: Message;
  dimmed: boolean;
  onMeasure: (id: string, height: number) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    const node = ref.current;
    if (!node) return;
    const report = () => onMeasure(message.id, node.offsetHeight);
    report();
    if (typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(report);
    observer.observe(node);
    return () => observer.disconnect();
  }, [message.id, onMeasure]);

  return (
    <div ref={ref} className="message-virtual-row pb-1">
      <MessageBubble message={message} dimmed={dimmed} />
    </div>
  );
});

export function MessageStream({ className }: MessageStreamProps) {
  // Scope-aware: with no ConversationScopeProvider (center panel) these resolve to
  // the current conversation — same array identity + streaming bool as before, so
  // the center renders byte-identically. Inside a provider they read the scoped
  // (side-panel) conversation. `editingTurn`/`isLoadingConversation` remain
  // single-instance (current-conversation) fields this phase.
  const messages = useScopedMessages();
  const isStreaming = useScopedIsStreaming();
  const scopedConversationId = useScopedConversationId();
  const isCenterScope = useChatStore((s) => scopedConversationId === s.currentConversationId);
  const activeMode = useUIStore((s) => s.activeMode);
  const editingTurn = useChatStore((s) => s.editingTurn);
  const isLoadingConversation = useChatStore((s) => s.isLoadingConversation);
  const bottomRef = useRef<HTMLDivElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const [viewport, setViewport] = useState({ scrollTop: 0, clientHeight: 720 });
  const [measuredHeights, setMeasuredHeights] = useState<Record<string, number>>({});
  const [userScrolled, setUserScrolled] = useState(false);
  const [showScrollBtn, setShowScrollBtn] = useState(false);
  const shouldVirtualize = messages.length > VIRTUALIZE_AFTER;

  const editingState = useMemo(() => {
    const editingId = editingTurn?.messageId ?? null;
    const dimmedIds = new Set<string>();
    let pastEdit = false;
    for (const message of messages) {
      if (pastEdit) dimmedIds.add(message.id);
      if (editingId && message.id === editingId) pastEdit = true;
    }
    return dimmedIds;
  }, [editingTurn?.messageId, messages]);

  const virtualLayout = useMemo(() => {
    const offsets = new Array(messages.length + 1);
    offsets[0] = 0;
    for (let i = 0; i < messages.length; i += 1) {
      offsets[i + 1] =
        offsets[i] + measuredOrEstimatedHeight(messages[i], measuredHeights[messages[i].id]);
    }
    const totalHeight = offsets[messages.length] ?? 0;
    if (!shouldVirtualize) {
      return {
        startIndex: 0,
        endIndex: messages.length,
        topPad: 0,
        bottomPad: 0,
        totalHeight,
      };
    }
    const topTarget = Math.max(0, viewport.scrollTop - OVERSCAN_PX);
    const bottomTarget = viewport.scrollTop + viewport.clientHeight + OVERSCAN_PX;
    const startIndex = Math.max(0, findStartIndex(offsets, topTarget));
    let endIndex = startIndex;
    while (endIndex < messages.length && offsets[endIndex] < bottomTarget) endIndex += 1;
    endIndex = Math.min(messages.length, Math.max(endIndex + 1, startIndex + 1));
    return {
      startIndex,
      endIndex,
      topPad: offsets[startIndex] ?? 0,
      bottomPad: Math.max(0, totalHeight - (offsets[endIndex] ?? totalHeight)),
      totalHeight,
    };
  }, [measuredHeights, messages, shouldVirtualize, viewport.clientHeight, viewport.scrollTop]);

  const visibleMessages = shouldVirtualize
    ? messages.slice(virtualLayout.startIndex, virtualLayout.endIndex)
    : messages;

  const handleMeasure = useCallback((id: string, height: number) => {
    const rounded = Math.ceil(height);
    if (!Number.isFinite(rounded) || rounded <= 0) return;
    setMeasuredHeights((current) => (current[id] === rounded ? current : { ...current, [id]: rounded }));
  }, []);

  // Snap to bottom when a brand-new message arrives or streaming ends (unless the
  // user scrolled up). Streaming-end matters because the reveal snaps to full text.
  useEffect(() => {
    if (userScrolled) return;
    const node = containerRef.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, [messages.length, isStreaming, userScrolled]);

  // Smoothly follow streaming growth: while streaming and pinned to the bottom,
  // keep the view glued to the bottom each frame. Content grows smoothly via the
  // typewriter, so instant pinning reads as a smooth downward scroll — and it
  // stops the instant the user scrolls up to read earlier content.
  useEffect(() => {
    if (userScrolled || !isStreaming) return;
    let raf = 0;
    const pin = () => {
      const node = containerRef.current;
      if (node) {
        const dist = node.scrollHeight - node.scrollTop - node.clientHeight;
        if (dist > 1) node.scrollTop = node.scrollHeight;
      }
      raf = requestAnimationFrame(pin);
    };
    raf = requestAnimationFrame(pin);
    return () => cancelAnimationFrame(raf);
  }, [isStreaming, userScrolled]);

  useEffect(() => {
    setMeasuredHeights((current) => {
      const ids = new Set(messages.map((message) => message.id));
      let changed = false;
      const next: Record<string, number> = {};
      for (const [id, height] of Object.entries(current)) {
        if (ids.has(id)) next[id] = height;
        else changed = true;
      }
      return changed ? next : current;
    });
  }, [messages]);

  // Track user scroll
  const handleScroll = useCallback(() => {
    if (!containerRef.current) return;
    const { scrollTop, scrollHeight, clientHeight } = containerRef.current;
    setViewport((prev) => (prev.scrollTop === scrollTop && prev.clientHeight === clientHeight ? prev : { scrollTop, clientHeight }));
    const dist = scrollHeight - scrollTop - clientHeight;
    // Hysteresis: re-attach only when truly at the bottom (<8px); detach when
    // clearly scrolled up (>120px). In between, leave the flag as-is so the
    // per-frame pin can't fight a small wheel delta back into a locked state.
    if (dist < 8) setUserScrolled(false);
    else if (dist > 120) setUserScrolled(true);
    setShowScrollBtn((prev) => (prev === dist > 120 ? prev : dist > 120));
  }, []);

  // Manual scroll-up intent (wheel up / touch drag) immediately releases the
  // auto-follow pin — before the pin resets the small delta and feels locked.
  const handleWheel = useCallback((event: React.WheelEvent) => {
    if (event.deltaY < 0) setUserScrolled(true);
  }, []);
  const handleTouchMove = useCallback(() => setUserScrolled(true), []);

  useLayoutEffect(() => {
    const node = containerRef.current;
    if (!node) return;
    setViewport({ scrollTop: node.scrollTop, clientHeight: node.clientHeight || 720 });
  }, [messages.length]);

  const scrollToBottom = useCallback(() => {
    bottomRef.current?.scrollIntoView({ behavior: shouldVirtualize ? 'auto' : 'smooth' });
    setUserScrolled(false);
    setShowScrollBtn(false);
  }, [shouldVirtualize]);

  // Loading a switched-into conversation — show a loader, never the welcome screen
  // (a slow message-load must not look like an empty/blank conversation).
  if (messages.length === 0 && isLoadingConversation) {
    return (
      <div className="flex flex-1 items-center justify-center py-10" role="status" aria-live="polite">
        <Loader2 className="h-5 w-5 animate-spin text-foreground-subtle" />
        <span className="ml-2 text-sm text-foreground-subtle">正在加载会话中…</span>
      </div>
    );
  }

  // Empty state. The WelcomeScreen is CENTER-ONLY: its input card, mode drawer,
  // model selector and task chips all target the current conversation, so
  // rendering it inside a side scope would silently drive the main agent.
  if (messages.length === 0) {
    if (isCenterScope) {
      // Design surface hosts this stream in a ~340px column — the full-page
      // WelcomeScreen hero doesn't fit. Show a compact empty state instead;
      // chat/build still get the WelcomeScreen (byte-identical behavior).
      if (activeMode === 'design') {
        // Lives inside the 340px design column — every width derives from the
        // container (min-w-0 + w-full + break-words), nothing absolute, and the
        // incoming className (min-h-0 flex-1 from DesignChatPanel) is honored.
        return (
          <div
            className={cn(
              'flex w-full min-w-0 flex-1 flex-col items-center justify-center gap-2.5 overflow-hidden px-5 py-10 text-center',
              className,
            )}
          >
            <span className="grid h-10 w-10 flex-shrink-0 place-items-center rounded-xl border border-border bg-surface text-primary">
              <Palette className="h-5 w-5" />
            </span>
            <div className="max-w-full text-[13px] font-medium text-foreground">设计会话</div>
            <div className="w-full max-w-[280px] break-words text-[12px] leading-5 text-foreground-muted">
              描述你想要的设计，澈 会把产物呈现在右侧画布。用下方输入框开始。
            </div>
          </div>
        );
      }
      return <WelcomeScreen />;
    }
    return (
      <div className="flex flex-1 flex-col items-center justify-center gap-2.5 px-6 py-10 text-center">
        <span className="grid h-10 w-10 place-items-center rounded-xl border border-border bg-surface text-primary">
          <MessageSquare className="h-5 w-5" />
        </span>
        <div className="text-[13px] font-medium text-foreground">并行侧边会话</div>
        <div className="max-w-[280px] text-[12px] leading-5 text-foreground-muted">
          与主对话完全独立的 Agent — 各自的输入、上下文和进程。用下方输入框发出第一条消息。
        </div>
      </div>
    );
  }

  return (
    <>
      <div
        ref={containerRef}
        onScroll={handleScroll}
        onWheel={handleWheel}
        onTouchMove={handleTouchMove}
        className={cn(
          'va-mobile-scroll flex-1 overflow-y-auto overflow-x-hidden',
          'px-3 py-4 sm:px-8 sm:py-6',
          className
        )}
      >
        <div className="message-stream-shell mx-auto w-full">
          {shouldVirtualize && virtualLayout.topPad > 0 && (
            <div aria-hidden="true" style={{ height: virtualLayout.topPad }} />
          )}
          {visibleMessages.map((msg: Message) => (
            <VirtualMessageRow
              key={msg.id}
              message={msg}
              dimmed={editingState.has(msg.id)}
              onMeasure={handleMeasure}
            />
          ))}
          {shouldVirtualize && virtualLayout.bottomPad > 0 && (
            <div aria-hidden="true" style={{ height: virtualLayout.bottomPad }} />
          )}
          <div ref={bottomRef} className="h-2" />
        </div>
      </div>

      {/* Scroll to bottom button */}
      {showScrollBtn && (
        <button
          onClick={scrollToBottom}
          className="absolute bottom-3 right-3 z-10 inline-flex h-10 items-center gap-1.5 rounded-full border border-white/[0.16] bg-[rgba(16,17,19,0.94)] px-3.5 text-[11.5px] text-[#B9B3A6] shadow-[0_12px_30px_rgba(0,0,0,0.4)] transition-colors hover:border-[#E3A455]/45 hover:text-[#EAE5DA] sm:bottom-4 sm:right-4 sm:h-8"
        >
          <MessageSquare className="h-3.5 w-3.5" />
          回到底部
        </button>
      )}
    </>
  );
}
