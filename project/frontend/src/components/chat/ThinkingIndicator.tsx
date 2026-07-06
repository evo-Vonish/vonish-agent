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
 * Types the latest thought fully, dwells, and only then erases + retypes when a
 * genuinely NEW thought has arrived — so a sentence is never cut short. An
 * in-progress thought (same prefix, still growing) is extended live without a
 * dwell hiccup. There is no keyed remount, and the rendered line is a single
 * fixed-width row, so the layout never jitters left/right as the text changes.
 */
function useThinkingTypewriter(units: string[]): string {
  const [display, setDisplay] = useState('');
  const unitsRef = useRef(units);
  unitsRef.current = units;
  const shownRef = useRef('');
  const targetRef = useRef('');
  const phaseRef = useRef<'type' | 'dwell' | 'erase'>('type');

  useEffect(() => {
    let timer = 0;
    const latest = () => {
      const u = unitsRef.current;
      return u.length ? u[u.length - 1] : '';
    };
    const schedule = (ms: number) => {
      timer = window.setTimeout(tick, ms);
    };
    function tick() {
      const newest = latest();

      if (!newest && !shownRef.current && !targetRef.current) {
        schedule(120);
        return;
      }

      if (!targetRef.current && newest) {
        targetRef.current = newest;
        phaseRef.current = 'type';
      }

      // Live-extend the current thought (same prefix, still growing) — no dwell hiccup.
      if (
        phaseRef.current !== 'erase' &&
        newest &&
        newest.startsWith(targetRef.current) &&
        newest.length > targetRef.current.length
      ) {
        targetRef.current = newest;
        phaseRef.current = 'type';
      }

      const target = targetRef.current;
      const shown = shownRef.current;

      if (phaseRef.current === 'type') {
        if (shown.length < target.length) {
          shownRef.current = target.slice(0, shown.length + 1);
          setDisplay(shownRef.current);
          schedule(26);
          return;
        }
        phaseRef.current = 'dwell';
        schedule(1100); // finish the sentence + dwell — never cut short
        return;
      }

      if (phaseRef.current === 'dwell') {
        if (newest && newest !== target && !newest.startsWith(target)) {
          phaseRef.current = 'erase'; // a genuinely new thought → erase then retype
          schedule(24);
          return;
        }
        schedule(220); // idle; keep the line still
        return;
      }

      // erase
      if (shown.length > 0) {
        shownRef.current = shown.slice(0, shown.length - 1);
        setDisplay(shownRef.current);
        schedule(13); // erase a touch faster than typing
        return;
      }
      targetRef.current = newest;
      phaseRef.current = 'type';
      schedule(60);
    }
    schedule(80);
    return () => window.clearTimeout(timer);
  }, []);

  return display;
}

export function ThinkingIndicator({ message }: { message: Message }) {
  const units = useMemo(() => splitThinkingUnits(message.thinkingContent ?? ''), [message.thinkingContent]);
  const text = useThinkingTypewriter(units);

  if (!text) return null;

  return (
    <div
      className="mt-2 flex max-w-[min(760px,100%)] select-none items-center gap-2.5 rounded-[11px] border border-dashed border-white/20 bg-[rgba(16,17,19,0.5)] px-3.5 py-2.5"
      role="status"
      aria-live="polite"
    >
      <span className="h-[5px] w-[5px] shrink-0 animate-[vn-thinking-pulse_1.4s_ease-in-out_infinite] rounded-full bg-[#E3A455]" />
      {/* Single fixed-width row (truncate + nowrap) so the width never changes as
          the text types/erases — kills the left/right jitter. No keyed remount. */}
      <span className="thinking-stream-text min-w-0 flex-1 truncate whitespace-nowrap text-[12.5px] leading-6">
        {text}
        <span className="thinking-caret" aria-hidden="true" />
      </span>
      <style>{`@keyframes vn-thinking-pulse{0%,100%{opacity:.3;transform:scale(.85)}50%{opacity:1;transform:scale(1)}}`}</style>
    </div>
  );
}
