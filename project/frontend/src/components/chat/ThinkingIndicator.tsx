import { useEffect, useMemo, useRef, useState } from 'react';
import type { Message } from '@/types';

/**
 * Split streamed reasoning at CJK/ASCII punctuation. A comma or period closes
 * one display unit. While there is not yet any completed unit, show the first
 * fragment so the user gets immediate feedback; after that, wait for punctuation
 * before moving to the next unit.
 */
function splitThinkingUnits(text: string): string[] {
  const normalized = text.replace(/\s+/g, ' ').trim();
  if (!normalized) return [];
  const completed = normalized
    .match(/[^，。,.！？!?；;\n]+[，。,.！？!?；;\n]/g)
    ?.map((item) => item.trim())
    .filter((item) => item.length > 1) ?? [];
  if (completed.length > 0) return completed;
  return normalized.length > 1 ? [normalized] : [];
}

/**
 * Type each unit once and then pause. There is intentionally no erase/replay
 * phase: if no new punctuation-closed unit arrives, the current line stays still.
 */
function useThinkingTypewriter(units: string[]): { text: string; round: number } {
  const [state, setState] = useState({ text: '', round: 0 });
  const unitsRef = useRef(units);
  const currentIndexRef = useRef(-1);
  const targetRef = useRef('');
  const charIndexRef = useRef(0);
  const roundRef = useRef(0);

  unitsRef.current = units;

  useEffect(() => {
    let timer = 0;

    const beginUnit = (index: number) => {
      const target = unitsRef.current[index] ?? '';
      currentIndexRef.current = index;
      targetRef.current = target;
      charIndexRef.current = 0;
      roundRef.current += 1;
      setState({ text: '', round: roundRef.current });
    };

    const tick = () => {
      const all = unitsRef.current;
      if (all.length === 0) {
        if (targetRef.current) {
          currentIndexRef.current = -1;
          targetRef.current = '';
          charIndexRef.current = 0;
          setState((prev) => (prev.text ? { text: '', round: prev.round } : prev));
        }
        timer = window.setTimeout(tick, 120);
        return;
      }

      if (currentIndexRef.current < 0 || currentIndexRef.current >= all.length) {
        beginUnit(0);
        timer = window.setTimeout(tick, 24);
        return;
      }

      const currentIndex = currentIndexRef.current;
      const nextTarget = all[currentIndex] ?? '';
      if (nextTarget !== targetRef.current) {
        if (nextTarget.startsWith(targetRef.current)) {
          targetRef.current = nextTarget;
        } else {
          beginUnit(currentIndex);
          timer = window.setTimeout(tick, 24);
          return;
        }
      }

      const target = targetRef.current;
      if (target && charIndexRef.current < target.length) {
        charIndexRef.current += 1;
        setState({ text: target.slice(0, charIndexRef.current), round: roundRef.current });
        timer = window.setTimeout(tick, 24);
        return;
      }

      if (all.length > currentIndex + 1) {
        beginUnit(currentIndex + 1);
        timer = window.setTimeout(tick, 140);
        return;
      }

      timer = window.setTimeout(tick, 160);
    };

    timer = window.setTimeout(tick, 80);
    return () => window.clearTimeout(timer);
  }, []);

  return state;
}

export function ThinkingIndicator({ message }: { message: Message }) {
  const units = useMemo(() => splitThinkingUnits(message.thinkingContent ?? ''), [message.thinkingContent]);
  const { text, round } = useThinkingTypewriter(units);

  if (!text) return null;

  return (
    <div className="mt-2 select-none" role="status" aria-live="polite">
      <span key={round} className="thinking-stream-text block max-w-[min(760px,100%)] break-words text-[12.5px] leading-6">
        {text}
        <span className="thinking-caret" aria-hidden="true">▍</span>
      </span>
    </div>
  );
}
