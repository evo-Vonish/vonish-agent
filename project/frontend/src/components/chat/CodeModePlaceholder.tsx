import { ArrowRight, Code2 } from 'lucide-react';
import { useUIStore } from '@/stores/uiStore';

/**
 * Placeholder shown when the active mode is `code`.
 * Code mode is not split into its own sessions yet — development and coding
 * work should be done in Work mode for now.
 */
export function CodeModePlaceholder() {
  const setActiveMode = useUIStore((state) => state.setActiveMode);

  return (
    <div className="flex-1 overflow-y-auto px-4 py-10">
      <div className="mx-auto flex min-h-full w-full max-w-[860px] flex-col items-center justify-center text-center">
        <div className="anim-rise mb-6 grid h-16 w-16 place-items-center rounded-2xl border border-white/10 bg-white/[0.04] text-primary shadow-[0_18px_44px_rgba(0,0,0,0.28)]">
          <Code2 className="h-8 w-8" />
        </div>
        <div className="mb-3 font-mono-code text-[11px] uppercase tracking-[0.18em] text-foreground-subtle">
          CODE · Under Construction
        </div>
        <h1 className="font-evidence-title text-[32px] font-semibold leading-tight text-foreground md:text-[36px]">
          Code 模式正在建设中
        </h1>
        <p className="mx-auto mt-3 max-w-md text-[13px] leading-6 text-foreground-muted">
          开发与编码工作请先前往 Work 模式完成。
        </p>
        <button
          type="button"
          onClick={() => setActiveMode('work')}
          className="mt-7 inline-flex h-10 items-center gap-2 rounded-lg bg-[#E3A455] px-4 text-[13px] font-semibold text-[#241708] transition-colors hover:bg-[#F0B96B]"
        >
          前往 Work
          <ArrowRight className="h-4 w-4" />
        </button>
      </div>
    </div>
  );
}
