import { useMemo } from 'react';
import type { Message } from '@/types';

const THINKING_UNIT_PATTERN = /[^\uFF0C\u3002,.\uFF01\uFF1F!?\uFF1B;\n]+[\uFF0C\u3002,.\uFF01\uFF1F!?\uFF1B;\n]/g;

function splitThinkingUnits(text: string): string[] {
  const normalized = text.replace(/\s+/g, ' ').trim();
  if (!normalized) return [];

  const completed = normalized
    .match(THINKING_UNIT_PATTERN)
    ?.map((item) => item.trim())
    .filter((item) => item.length > 1) ?? [];

  if (completed.length > 0) return completed;
  return normalized.length > 1 ? [normalized] : [];
}

export function ThinkingIndicator({ message }: { message: Message }) {
  const units = useMemo(
    () => splitThinkingUnits(message.thinkingContent ?? ''),
    [message.thinkingContent],
  );
  const text = units.length > 0 ? units[units.length - 1] : '';

  if (!text) return null;

  return (
    <div
      className="mt-2 flex max-w-[min(760px,100%)] select-none items-center gap-2.5 rounded-xl border border-white/[0.10] bg-white/[0.025] px-3.5 py-2.5"
      role="status"
      aria-live="polite"
    >
      <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-primary" aria-hidden="true" />
      <span className="min-w-0 flex-1 truncate whitespace-nowrap text-[13px] leading-6 text-foreground-muted">
        {text}
      </span>
    </div>
  );
}
