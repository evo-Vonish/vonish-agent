import { useMemo } from 'react';
import { ChevronDown, ChevronRight, Loader2, Workflow } from 'lucide-react';
import { cn } from '@/lib/utils';
import type { Message, MessageSegment } from '@/types';
import { ExecutionCollapse } from './ExecutionCollapse';
import { useExecutionDisclosure } from './useExecutionDisclosure';
import { SegmentRenderer } from './MessageBubble';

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
  const stats: ProcessStats = { files: 0, commands: 0, tools: 0, web: 0, hasError: false };

  for (const segment of segments) {
    if (segment.type === 'execution') {
      const exec = segment.execution;
      stats.files += exec.fileWriteCount + exec.fileEditCount;
      stats.commands += exec.commandCount;
      stats.web += exec.webRequestCount;
      // toolCallCount includes commands; surface the non-command remainder as tools.
      stats.tools += Math.max(0, exec.toolCallCount - exec.commandCount);
      if (exec.status === 'failed' || (exec.errorCount ?? 0) > 0) stats.hasError = true;
    } else if (segment.type === 'tool') {
      const name = String(segment.tool.name || '').toLowerCase();
      if (COMMAND_TOOLS.has(name)) stats.commands += 1;
      else if (FILE_TOOLS.has(name)) stats.files += 1;
      else if (WEB_TOOLS.has(name)) stats.web += 1;
      else stats.tools += 1;
      if (segment.tool.status === 'error') stats.hasError = true;
    } else if (segment.type === 'workflow_error') {
      stats.hasError = true;
    }
  }

  return stats;
}

function summaryText(stats: ProcessStats): string {
  const parts = [
    stats.files ? `已编辑 ${stats.files} 个文件` : '',
    stats.commands ? `已运行 ${stats.commands} 条命令` : '',
    stats.tools ? `已调用 ${stats.tools} 个工具` : '',
    stats.web ? `已检索 ${stats.web} 次网页` : '',
  ].filter(Boolean);
  if (parts.length) return parts.join(' · ');
  return '已完成若干步骤';
}

export function ProcessPanel({ segments, message }: ProcessPanelProps) {
  const isStreaming = message.status === 'streaming';
  const stats = useMemo(() => aggregate(segments), [segments]);
  const summary = useMemo(() => summaryText(stats), [stats]);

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

  // Tone drives the framed-drawer border + the status-colored left edge ("状态线").
  const tone: 'running' | 'error' | 'neutral' = isStreaming
    ? 'running'
    : stats.hasError
      ? 'error'
      : 'neutral';

  return (
    <div
      className={cn(
        'w-full overflow-hidden rounded-xl border border-l-2 bg-white/[0.015] transition-colors',
        tone === 'running'
          ? 'border-[#c66a38]/22 border-l-[#e0a072]/70'
          : tone === 'error'
            ? 'border-error/25 border-l-error/70'
            : 'border-white/[0.08] border-l-[#c66a38]/45',
      )}
    >
      <button
        type="button"
        className="group flex w-full items-center gap-2.5 px-3.5 py-2.5 text-left transition-colors hover:bg-white/[0.02]"
        onClick={() => disclosure.toggle()}
      >
        <span
          className={cn(
            'flex h-6 w-6 shrink-0 items-center justify-center rounded-full border transition-colors',
            tone === 'running'
              ? 'border-[#c66a38]/40 bg-[#1f160f] text-[#e0a072]'
              : tone === 'error'
                ? 'border-error/40 bg-error/10 text-error'
                : 'border-white/10 bg-[#161514] text-[#9a9590]',
          )}
        >
          {isStreaming ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Workflow className="h-3.5 w-3.5" />}
        </span>
        <span
          className="execution-title min-w-0 flex-1 truncate text-[14px] font-semibold text-foreground-muted"
          data-motion={isStreaming ? 'running' : 'idle'}
          data-kind="segment"
        >
          {isStreaming ? '正在工作…' : '工作过程'}
          <span className="ml-2 font-normal text-foreground-subtle">{summary}</span>
        </span>
        <span className="shrink-0 rounded-md p-0.5 text-foreground-subtle transition-colors group-hover:bg-white/5 group-hover:text-foreground">
          {open ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
        </span>
      </button>

      <ExecutionCollapse open={open}>
        <div className="space-y-2.5 border-t border-white/[0.06] px-3.5 py-3">
          {segments.map((segment, index) => (
            <SegmentRenderer key={`${segment.id}-${index}`} segment={segment} />
          ))}
        </div>
      </ExecutionCollapse>
    </div>
  );
}
