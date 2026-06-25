import { useEffect, useMemo, useRef, useState } from 'react';
import { Loader2 } from 'lucide-react';
import type { Message } from '@/types';
import { useChatStore } from '@/stores/chatStore';
import { deriveThinkingLabel } from '@/lib/thinkingPhrase';

/**
 * Split streamed reasoning into "sentences" at CJK/ASCII punctuation. Each comma or
 * period ends a sentence (per the product spec). The trailing not-yet-terminated
 * fragment is excluded so we only ever type finished thoughts.
 */
function splitSentences(text: string): string[] {
  if (!text) return [];
  const parts = text.split(/(?<=[，。,.！？!?；;\n])/);
  return parts.map((s) => s.trim()).filter((s) => s.length > 1);
}

function formatElapsed(ms: number): string {
  if (!Number.isFinite(ms) || ms < 1000) return '';
  if (ms < 60_000) return `${Math.floor(ms / 1000)}s`;
  const m = Math.floor(ms / 60_000);
  const s = Math.floor((ms % 60_000) / 1000);
  return `${m}m${s}s`;
}

/**
 * Types out the latest completed thinking sentence character-by-character, holds,
 * erases it character-by-character, then jumps to whatever the newest sentence is —
 * keeping the display short and current without growing the chat.
 */
function useThinkingTypewriter(sentences: string[]): string {
  const [display, setDisplay] = useState('');
  const sentencesRef = useRef(sentences);
  sentencesRef.current = sentences;

  useEffect(() => {
    const st = { phase: 'type' as 'type' | 'hold' | 'erase', n: 0, target: '' };
    let timer = 0;
    const tick = () => {
      const all = sentencesRef.current;
      const latest = all.length ? all[all.length - 1] : '';
      let delay = 40;
      if (st.phase === 'type') {
        if (!st.target) st.target = latest;
        if (st.target && st.n < st.target.length) {
          st.n += 1;
          setDisplay(st.target.slice(0, st.n));
          delay = 36;
        } else {
          st.phase = st.target ? 'hold' : 'erase';
          delay = st.target ? 700 : 200;
        }
      } else if (st.phase === 'hold') {
        st.phase = 'erase';
        delay = 28;
      } else {
        if (st.n > 0) {
          st.n -= 1;
          setDisplay(st.target.slice(0, st.n));
          delay = 20;
        } else {
          st.target = latest; // jump to the freshest thought for the next cycle
          st.phase = 'type';
          delay = 140;
        }
      }
      timer = window.setTimeout(tick, delay);
    };
    timer = window.setTimeout(tick, 140);
    return () => window.clearTimeout(timer);
  }, []);

  return display;
}

export function ThinkingIndicator({ message }: { message: Message }) {
  const startedAt = useChatStore((state) => {
    const id = state.currentConversationId;
    const runtime = id ? state.conversationRuntimes[id] : undefined;
    return runtime?.assistantMessageId === message.id ? runtime?.startedAt : undefined;
  });

  // Re-render once a second so the elapsed clock ticks.
  const [, force] = useState(0);
  useEffect(() => {
    const timer = window.setInterval(() => force((v) => v + 1), 1000);
    return () => window.clearInterval(timer);
  }, []);

  const sentences = useMemo(() => splitSentences(message.thinkingContent ?? ''), [message.thinkingContent]);
  const typed = useThinkingTypewriter(sentences);
  const label = deriveThinkingLabel(message);
  const elapsed = startedAt ? formatElapsed(Date.now() - startedAt) : '';

  return (
    <div
      className="mt-1.5 flex items-center gap-2 text-[13px] text-[#7d7973]"
      role="status"
      aria-live="polite"
    >
      <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-[#8a8580]" />
      <span className="shrink-0 font-medium text-[#9a9590]">{label}</span>
      {typed && (
        <span className="min-w-0 truncate text-[#6f6b66]">
          {typed}
          <span className="thinking-caret" aria-hidden="true">▍</span>
        </span>
      )}
      {elapsed && <span className="ml-auto shrink-0 text-[11px] tabular-nums text-[#5c5855]">{elapsed}</span>}
    </div>
  );
}
