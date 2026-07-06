import { ChevronDown, ChevronRight, Copy, RotateCcw, X } from 'lucide-react';
import { cn } from '@/lib/utils';
import type { WorkflowError } from '@/types';
import { useChatStore } from '@/stores/chatStore';
import { useScopedConversationId, useScopedIsStreaming } from '@/hooks/useConversationScope';
import { ExecutionCollapse } from './ExecutionCollapse';
import { useExecutionDisclosure } from './useExecutionDisclosure';

interface WorkflowErrorCardProps {
  error: WorkflowError;
  retryPrompt?: string;
  messageId?: string;
  segmentId?: string;
  className?: string;
}

const defaultContinuePrompt =
  '继续执行当前任务，从上一次未完成的位置恢复。不要要求用户重复需求，不要重复已经完成的工作，直接继续完成任务。';

function severityLabel(severity: WorkflowError['severity']) {
  if (severity === 'fatal') return '严重错误';
  if (severity === 'warning') return '警告';
  if (severity === 'info') return '系统提示';
  return '中断';
}

function severityTone(severity: WorkflowError['severity']): 'crit' | 'warn' | 'info' {
  if (severity === 'fatal') return 'crit';
  if (severity === 'warning') return 'warn';
  return 'info';
}

export function WorkflowErrorCard({ error, retryPrompt, messageId, segmentId, className }: WorkflowErrorCardProps) {
  const resumeWorkflow = useChatStore((state) => state.resumeWorkflow);
  const dismissWorkflowError = useChatStore((state) => state.dismissWorkflowError);
  // Scoped: a card in a side conversation resumes/dismisses ITS conversation,
  // not the center's. With no provider these resolve to the current conversation.
  const scopedConversationId = useScopedConversationId();
  const isStreaming = useScopedIsStreaming();
  const canDismiss = Boolean(messageId && segmentId);
  // A silent no-report guard can misfire; label its dismiss as 误报. A real error
  // is just 忽略 (hide the stale card).
  const dismissLabel = error.errorType === 'no_report_completion' ? '误报' : '忽略';
  const disclosure = useExecutionDisclosure({
    id: error.id,
    status: 'error',
    defaultCollapsed: true,
    failedStatuses: ['error'],
    terminalStatuses: ['error'],
  });
  const expanded = disclosure.expanded;
  const detail = [
    error.errorType ? `类型: ${error.errorType}` : '',
    error.stepId ? `步骤: ${error.stepId}` : '',
    error.detailsRef ? `详情: ${error.detailsRef}` : '',
  ].filter(Boolean);

  const continueTask = () => {
    if (isStreaming) return;
    void resumeWorkflow(retryPrompt || defaultContinuePrompt, scopedConversationId);
  };

  const dismiss = () => {
    if (messageId && segmentId) dismissWorkflowError(messageId, segmentId, scopedConversationId);
  };

  const copyError = () => {
    const text = [
      `${severityLabel(error.severity)}: ${error.title}`,
      error.message,
      ...detail,
    ].join('\n');
    void navigator.clipboard?.writeText(text).catch(() => {});
  };

  const tone = severityTone(error.severity);

  return (
    <div
      className={cn(
        'group/err relative overflow-hidden rounded-xl border',
        tone === 'crit' && 'border-error/45 bg-error/[0.06]',
        tone === 'warn' && 'border-primary/40 bg-primary/[0.05]',
        tone === 'info' && 'border-border bg-surface/60',
        className,
      )}
    >
      <div className="flex items-center gap-2.5 border-b border-white/[0.06] px-3.5 py-2">
        <span
          className={cn(
            'shrink-0 rounded-full border px-2 py-0.5 font-mono-code text-[9.5px] tracking-[1.5px]',
            tone === 'crit' && 'border-error/40 bg-error/15 text-error',
            tone === 'warn' && 'border-primary/40 bg-primary/15 text-primary',
            tone === 'info' && 'border-border bg-white/[0.06] text-foreground-muted',
          )}
        >
          {severityLabel(error.severity)}
        </span>
        <button
          type="button"
          onClick={() => disclosure.toggle()}
          className="flex min-w-0 flex-1 items-center gap-2 text-left"
        >
          <span
            className="execution-title min-w-0 truncate font-mono-code text-[11px] text-foreground-subtle"
            data-motion={disclosure.titleMotion}
            data-tone="failed"
            data-kind="tool"
          >
            {error.title}
          </span>
          {expanded ? (
            <ChevronDown className="h-3.5 w-3.5 shrink-0 text-foreground-subtle" />
          ) : (
            <ChevronRight className="h-3.5 w-3.5 shrink-0 text-foreground-subtle" />
          )}
        </button>
      </div>
      <div className="px-3.5 py-3">
        <div className="text-[13px] leading-relaxed text-foreground">{error.message}</div>

        <ExecutionCollapse open={expanded}>
          <div className="codex-panel-reveal mt-2.5 overflow-x-auto rounded-lg border border-dashed border-white/10 bg-black/20 px-3 py-2.5 font-mono-code text-[10.5px] leading-[1.7] text-foreground-subtle">
            <pre className="whitespace-pre-wrap break-words">{error.message}</pre>
            {detail.length > 0 && (
              <pre className="mt-1 whitespace-pre-wrap break-words">{detail.join('\n')}</pre>
            )}
          </div>
        </ExecutionCollapse>

        {/* Actions stay visible without expanding — the whole point of the card
            is a one-click 继续任务 / 误报. The collapse above only hides raw detail. */}
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={continueTask}
            disabled={isStreaming}
            className={cn(
              'inline-flex h-[33px] items-center gap-1.5 rounded-lg px-4 text-xs font-semibold transition-colors',
              isStreaming
                ? 'cursor-not-allowed bg-white/5 text-foreground-subtle'
                : 'bg-primary text-[#241708] hover:bg-primary-hover',
            )}
          >
            <RotateCcw className="h-3.5 w-3.5" />
            继续任务
          </button>
          {canDismiss && (
            <button
              type="button"
              onClick={dismiss}
              className="inline-flex h-[33px] items-center gap-1.5 rounded-lg border border-border px-3 text-[11.5px] text-foreground-subtle transition-colors hover:border-border-hover hover:text-foreground"
            >
              <X className="h-3.5 w-3.5" />
              {dismissLabel}
            </button>
          )}
          <span className="flex-1" />
          <button
            type="button"
            onClick={copyError}
            className="inline-flex items-center gap-1 font-mono-code text-[10px] text-foreground-subtle transition-colors hover:text-foreground-muted"
          >
            <Copy className="h-3 w-3" />
            复制错误
          </button>
          <button
            type="button"
            onClick={() => disclosure.toggle()}
            className="inline-flex items-center gap-1 font-mono-code text-[10px] text-foreground-subtle transition-colors hover:text-foreground-muted"
          >
            {expanded ? '收起详情' : '展开详情'}
            {expanded ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
          </button>
        </div>
      </div>
    </div>
  );
}
