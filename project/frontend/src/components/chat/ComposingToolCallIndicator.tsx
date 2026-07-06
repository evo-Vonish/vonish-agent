import type { Message } from '@/types';

/**
 * Compact live marker for a tool call whose argument JSON is still being composed.
 * We intentionally do not render the raw streamed arguments here: schema
 * descriptions and long payload fragments make the chat column noisy before the
 * real tool card arrives.
 */
export function ComposingToolCallIndicator({ message }: { message: Message }) {
  const composing = message.composingToolCalls;
  if (!composing) return null;
  const entries = Object.entries(composing).filter(([, value]) => value.argsRaw.length > 0);
  if (entries.length === 0) return null;

  return (
    <div className="mt-1.5 flex flex-col gap-1.5">
      {entries.map(([key, value]) => (
        <div
          key={key}
          className="flex max-w-full items-center gap-2.5 rounded-[9px] border border-white/10 bg-white/[0.03] px-3 py-2"
        >
          <span
            className="h-[6px] w-[6px] shrink-0 animate-spin rounded-full border-[1.5px] border-[#E3A455] border-t-transparent"
            style={{ animationDuration: '1.25s' }}
          />
          <span className="font-mono-code truncate text-[11px] text-[#8B8578]">
            工具调用生成中{value.tool ? ` · ${value.tool}` : ''}
          </span>
          <span className="ml-0.5 flex shrink-0 items-center gap-[3px]">
            {[0, 1, 2].map((i) => (
              <span
                key={i}
                className="h-1 w-1 animate-[vn-compose-bounce_1.1s_ease-in-out_infinite] rounded-full bg-[#E3A455]"
                style={{ animationDelay: `${i * 0.15}s` }}
              />
            ))}
          </span>
        </div>
      ))}
      <style>{`@keyframes vn-compose-bounce{0%,60%,100%{opacity:.3;transform:translateY(0)}30%{opacity:1;transform:translateY(-3px)}}`}</style>
    </div>
  );
}
