import { memo, useRef, useEffect, useState, useCallback, useLayoutEffect, useMemo } from 'react';
import { cn } from '@/lib/utils';
import type { Message } from '@/types';
import { MessageBubble } from './MessageBubble';
import { WelcomeScreen } from './WelcomeScreen';
import { useChatStore } from '@/stores/chatStore';
import { Loader2, MessageSquare } from 'lucide-react';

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
  const messages = useChatStore((s) => s.messages);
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

  // Auto-scroll to bottom when new messages arrive
  useEffect(() => {
    if (!userScrolled && bottomRef.current) {
      bottomRef.current.scrollIntoView({ behavior: shouldVirtualize ? 'auto' : 'smooth' });
    }
  }, [messages.length, messages[messages.length - 1]?.content, shouldVirtualize, userScrolled]);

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
    setViewport({ scrollTop, clientHeight });
    const nearBottom = scrollHeight - scrollTop - clientHeight < 100;
    setUserScrolled(!nearBottom);
    setShowScrollBtn(!nearBottom);
  }, []);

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
        <span className="ml-2 text-sm text-foreground-subtle">正在加载对话…</span>
      </div>
    );
  }

  // Empty state — Welcome Screen
  if (messages.length === 0) {
    return <WelcomeScreen />;
  }

  return (
    <>
      <div
        ref={containerRef}
        onScroll={handleScroll}
        className={cn(
          'flex-1 overflow-y-auto overflow-x-hidden scroll-smooth',
          'px-4 py-5',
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
          className="absolute bottom-4 right-4 z-10 rounded-full border border-white/[0.08] bg-[#252423]/90 p-2 shadow-[0_16px_40px_rgba(0,0,0,0.42)] backdrop-blur-xl transition-colors hover:bg-white/[0.08]"
        >
          <MessageSquare className="h-4 w-4 text-[#9a9590]" />
        </button>
      )}
    </>
  );
}
