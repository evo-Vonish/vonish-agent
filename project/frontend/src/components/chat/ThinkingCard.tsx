import { useId } from 'react';
import { Brain, ChevronDown, ChevronRight, Copy, Loader2, MessageSquareQuote, Sparkles } from 'lucide-react';
import { cn } from '@/lib/utils';
import { SmoothStreamingText } from './SmoothStreamingText';
import { ExecutionCollapse } from './ExecutionCollapse';
import { useExecutionDisclosure } from './useExecutionDisclosure';
import { useInlinePromptStore } from '@/stores/inlinePromptStore';
import { useReferenceStore, type NewReference } from '@/stores/referenceStore';
import { elementPopoverPosition } from '@/lib/selectionRef';

interface ThinkingCardProps {
  id?: string;
  content: string;
  className?: string;
  defaultExpanded?: boolean;
  summary?: string;
  status?: 'streaming' | 'complete';
}

export function ThinkingCard({ id, content, className, defaultExpanded = false, summary, status = 'complete' }: ThinkingCardProps) {
  const fallbackId = useId();
  const disclosure = useExecutionDisclosure({
    id: id ?? fallbackId,
    status,
    defaultExpanded,
    defaultCollapsed: defaultExpanded ? false : undefined,
    runningStatuses: ['streaming'],
    terminalStatuses: ['complete'],
  });
  const expanded = disclosure.expanded;
  const hasContent = content.trim().length > 0;
  const addReference = useReferenceStore((state) => state.addReference);
  const openPrompt = useInlinePromptStore((state) => state.openPrompt);

  // Summary = first line or first 60 chars
  const fallbackSummary = content.split('\n')[0].slice(0, 60) + (content.length > 60 ? '...' : '');
  const label = status === 'streaming' ? '正在深度思考 · MAX' : summary || fallbackSummary || '已完成思考';
  const draft: NewReference = {
    sourceType: 'chat',
    sourceId: id ?? fallbackId,
    title: label,
    preview: content.slice(0, 4000),
    location: { blockId: id ?? fallbackId, blockType: 'thinking' },
  };
  const icon =
    status === 'streaming' ? (
      <Loader2 className="h-3.5 w-3.5 flex-shrink-0 animate-spin" />
    ) : (
      <Brain className="h-3.5 w-3.5 flex-shrink-0" />
    );

  return (
    <div className={cn('group/think relative w-full', className)}>
      <button
        type="button"
        onClick={() => hasContent && disclosure.toggle()}
        className="flex min-h-7 w-full items-center gap-2 rounded-md px-0.5 text-left transition-colors hover:text-foreground"
      >
        <span className="flex h-4 w-4 shrink-0 items-center justify-center text-primary/80">{icon}</span>
        <span
          className="execution-title min-w-0 shrink-0 text-[13px] font-medium text-foreground-muted"
          data-motion={disclosure.titleMotion}
          data-tone={disclosure.tone}
          data-kind="thinking"
        >
          {status === 'streaming' ? label : '思考'}
        </span>
        {status !== 'streaming' && (
          <span className="min-w-0 flex-1 truncate text-[12.5px] leading-5 text-foreground-subtle">{label}</span>
        )}
        {status === 'streaming' && <span className="flex-1" />}
        {hasContent && (
          expanded ? (
            <ChevronDown className="h-3.5 w-3.5 flex-shrink-0 text-foreground-subtle group-hover/think:text-foreground" />
          ) : (
            <ChevronRight className="h-3.5 w-3.5 flex-shrink-0 text-foreground-subtle group-hover/think:text-foreground" />
          )
        )}
      </button>
      {hasContent && (
        <span className="absolute right-6 top-0 hidden h-7 shrink-0 items-center gap-0.5 bg-background/95 px-1 group-hover/think:flex group-focus-within/think:flex" data-quote-card="thinking">
          <button type="button" onClick={() => addReference(draft)} className="rounded p-0.5 text-foreground-subtle hover:bg-white/5 hover:text-foreground" title="引用完整思考">
            <MessageSquareQuote className="h-3.5 w-3.5" />
          </button>
          <button type="button" onClick={(event) => openPrompt(draft, elementPopoverPosition(event.currentTarget, 340, 150))} className="rounded p-0.5 text-foreground-subtle hover:bg-white/5 hover:text-primary-hover" title="回复">
            <Sparkles className="h-3.5 w-3.5" />
          </button>
          <button type="button" onClick={() => void navigator.clipboard?.writeText(content).catch(() => {})} className="rounded p-0.5 text-foreground-subtle hover:bg-white/5 hover:text-foreground" title="复制完整思考">
            <Copy className="h-3.5 w-3.5" />
          </button>
        </span>
      )}
      <ExecutionCollapse open={expanded && hasContent}>
        <div className="codex-panel-reveal mt-1.5 rounded-md border border-white/[0.08] bg-[#1C1D20] px-3 py-2.5 text-[13px] leading-5 text-foreground-muted">
          <SmoothStreamingText text={content || '思考中...'} active={status === 'streaming'} chunkSize={5} />
        </div>
      </ExecutionCollapse>
    </div>
  );
}
