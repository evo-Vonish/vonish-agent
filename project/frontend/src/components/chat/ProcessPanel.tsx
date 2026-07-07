import { useMemo } from 'react';
import { AlertTriangle, ChevronDown, ChevronRight, GitBranch, Loader2, Workflow } from 'lucide-react';
import { cn } from '@/lib/utils';
import type { Message, MessageSegment } from '@/types';
import { ExecutionCollapse } from './ExecutionCollapse';
import { useExecutionDisclosure } from './useExecutionDisclosure';
import { SegmentRenderer } from './MessageBubble';
import { ExecutionSegmentDetails, hasExecutionSegmentDetails } from './ExecutionSegmentCard';

interface ProcessPanelProps {
  /** Process segments (everything except the trailing final-answer text + artifacts). */
  segments: MessageSegment[];
  message: Message;
}

interface ProcessStats {
  files: number;
  commands: number;
  tools: number;
  web: number;
  durationMs: number;
  steps: number;
  hasError: boolean;
}

const COMMAND_TOOLS = new Set(['run_command', 'shell', 'bash', 'execute_command', 'terminal']);
const FILE_TOOLS = new Set([
  'write_file',
  'edit_file',
  'create_file',
  'apply_patch',
  'file_write',
  'file_edit',
  'str_replace',
]);
const WEB_TOOLS = new Set([
  'web_search',
  'web_fetch',
  'research',
  'deep_research',
  'research_fetch',
  'research_search',
  'browse',
]);

/**
 * Aggregate the process segments into a single summary line.
 * Borrows the counting semantics from ExecutionSegmentCard's SegmentSummary:
 * execution segments expose precomputed counts; loose `tool` segments are
 * bucketed by tool name; workflow_error segments flip the error flag.
 */
function aggregate(segments: MessageSegment[]): ProcessStats {
  const stats: ProcessStats = { files: 0, commands: 0, tools: 0, web: 0, durationMs: 0, steps: 0, hasError: false };

  for (const segment of segments) {
    if (segment.type === 'execution') {
      const exec = segment.execution;
      stats.files += exec.fileWriteCount + exec.fileEditCount;
      stats.commands += exec.commandCount;
      stats.web += exec.webRequestCount;
      stats.durationMs += exec.durationMs ?? 0;
      stats.steps += exec.steps.filter((step) => step.type !== 'thinking').length;
      // toolCallCount includes commands; surface the non-command remainder as tools.
      stats.tools += Math.max(0, exec.toolCallCount - exec.commandCount);
      if (exec.status === 'failed' || (exec.errorCount ?? 0) > 0) stats.hasError = true;
    } else if (segment.type === 'tool') {
      const name = String(segment.tool.name || '').toLowerCase();
      if (COMMAND_TOOLS.has(name)) stats.commands += 1;
      else if (FILE_TOOLS.has(name)) stats.files += 1;
      else if (WEB_TOOLS.has(name)) stats.web += 1;
      else stats.tools += 1;
      stats.steps += 1;
      stats.durationMs += segment.tool.duration ?? 0;
      if (segment.tool.status === 'error') stats.hasError = true;
    } else if (segment.type === 'workflow_error') {
      stats.hasError = true;
    }
  }

  return stats;
}

function formatDuration(ms?: number) {
  if (!ms || ms < 0) return '';
  if (ms < 1000) return `${Math.max(1, Math.round(ms))}ms`;
  return `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)}s`;
}

function summaryText(stats: ProcessStats): string {
  const parts = [
    stats.files ? `已编辑 ${stats.files} 个文件` : '',
    stats.commands ? `已运行 ${stats.commands} 条命令` : '',
    stats.tools ? `已调用 ${stats.tools} 个工具` : '',
    stats.web ? `已检索 ${stats.web} 次网页` : '',
    stats.durationMs ? `耗时 ${formatDuration(stats.durationMs)}` : '',
  ].filter(Boolean);
  if (parts.length) return parts.join(' · ');
  return '已完成若干步骤';
}

function canShowProcessDetail(segment: MessageSegment) {
  if (segment.type === 'execution') return hasExecutionSegmentDetails(segment.execution);
  if (segment.type === 'text') return segment.content.trim().length > 0;
  return true;
}

function ProcessDetailSegment({
  segment,
  messageId,
}: {
  segment: MessageSegment;
  messageId: string;
}) {
  if (segment.type === 'execution') {
    return <ExecutionSegmentDetails segment={segment.execution} />;
  }
  return <SegmentRenderer segment={segment} messageId={messageId} />;
}

export function ProcessPanel({ segments, message }: ProcessPanelProps) {
  const isStreaming = message.status === 'streaming';
  const stats = useMemo(() => aggregate(segments), [segments]);
  const summary = useMemo(() => summaryText(stats), [stats]);
  const detailSegments = useMemo(() => segments.filter(canShowProcessDetail), [segments]);

  const disclosure = useExecutionDisclosure({
    id: `process-${message.id}`,
    status: isStreaming ? 'running' : 'completed',
    defaultCollapsed: true,
    terminalStatuses: ['completed'],
  });

  // While the model is still working we want progress visible by default; once the
  // turn settles, fall back to the collapsed summary chip unless the user opened it.
  const open = isStreaming ? (disclosure.userControlled ? disclosure.expanded : true) : disclosure.expanded;

  if (segments.length === 0) return null;
  const hasDetails = detailSegments.length > 0;

  // Tone drives the framed-drawer border + the status-colored left edge ("状态线").
  const tone: 'running' | 'error' | 'neutral' = isStreaming
    ? 'running'
    : stats.hasError
      ? 'error'
      : 'neutral';

  return (
    <div className="relative w-full pl-[43px]">
      {hasDetails && open && (
        <span
          className={cn(
            'absolute bottom-2 left-[15px] top-[37px] w-px',
            tone === 'error' ? 'bg-error/25' : tone === 'running' ? 'bg-primary/25' : 'bg-white/10',
          )}
        />
      )}
      <span
        className={cn(
          'absolute left-0 top-0 z-[1] flex h-[31px] w-[31px] items-center justify-center rounded-[9px] border',
          tone === 'running' && 'border-primary/40 bg-primary/10 text-primary',
          tone === 'error' && 'border-error/35 bg-error/10 text-error',
          tone === 'neutral' && 'border-border bg-white/[0.06] text-foreground-subtle',
        )}
      >
        {isStreaming ? (
          <Loader2 className="h-4 w-4 animate-spin" />
        ) : tone === 'error' ? (
          <AlertTriangle className="h-4 w-4" />
        ) : (
          <GitBranch className="h-4 w-4" />
        )}
      </span>
      <button
        type="button"
        className={cn(
          'group flex min-h-[31px] w-full items-center gap-2 rounded-[8px] text-left transition-colors',
          hasDetails && 'hover:bg-white/[0.025]',
        )}
        onClick={() => hasDetails && disclosure.toggle()}
      >
        <span
          className="execution-title min-w-0 flex-1 truncate text-[13px] font-semibold text-foreground"
          data-motion={isStreaming ? 'running' : 'idle'}
          data-kind="segment"
        >
          {isStreaming ? '正在处理' : stats.hasError ? '处理完成，有异常' : '本轮处理完成'}
        </span>
        <span className="hidden shrink-0 items-center gap-3.5 font-sans text-[11.5px] text-foreground-subtle md:flex">
          {summary}
        </span>
        {hasDetails && (
          <span className="shrink-0 rounded-md p-0.5 text-foreground-subtle transition-colors group-hover:bg-white/5 group-hover:text-foreground">
            {open ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
          </span>
        )}
      </button>

      <ExecutionCollapse open={hasDetails && open}>
        <div className="mt-2 space-y-2.5 rounded-[10px] border border-white/[0.07] bg-white/[0.018] px-3.5 py-3">
          <div className="mb-1 flex items-center gap-2 font-mono-code text-[9.5px] uppercase tracking-[1.7px] text-foreground-subtle">
            <Workflow className="h-3.5 w-3.5" />
            Workline · {detailSegments.length} items
          </div>
          {detailSegments.map((segment, index) => (
            <ProcessDetailSegment key={`${segment.id}-${index}`} segment={segment} messageId={message.id} />
          ))}
        </div>
      </ExecutionCollapse>
    </div>
  );
}
