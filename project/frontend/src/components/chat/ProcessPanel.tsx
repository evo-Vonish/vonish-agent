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

  return (
    <div className="relative w-full pl-9">
      {!open && (
        <span
          className={cn('workflow-rail-line', stats.hasError && !isStreaming && 'workflow-rail-line-error')}
        />
      )}
      <span
        className={cn(
          'workflow-rail-icon border-[#c66a38]/35 bg-[#1f160f] text-[#e0a072]',
          isStreaming && 'workflow-rail-icon-running',
          stats.hasError && !isStreaming && 'workflow-rail-icon-error',
        )}
      >
        {isStreaming ? <Loader2 className="h-4 w-4 animate-spin" /> : <Workflow className="h-4 w-4" />}
      </span>

      <button
        type="button"
        className="group flex max-w-full items-center gap-2 text-left text-[15px] font-semibold text-foreground-muted transition-colors duration-200 hover:text-foreground"
        onClick={() => disclosure.toggle()}
      >
        <span className="execution-title min-w-0 truncate" data-motion={isStreaming ? 'running' : 'idle'}>
          {isStreaming ? '正在工作…' : '工作过程'}
          <span className="ml-2 font-normal text-foreground-subtle">{summary}</span>
        </span>
        <span className="rounded-md p-0.5 text-foreground-subtle transition-colors group-hover:bg-white/5 group-hover:text-foreground">
          {open ? <ChevronDown className="h-4 w-4 shrink-0" /> : <ChevronRight className="h-4 w-4 shrink-0" />}
        </span>
      </button>

      <ExecutionCollapse open={open}>
        <div className="mt-2.5 space-y-2.5">
          {segments.map((segment, index) => (
            <SegmentRenderer key={`${segment.id}-${index}`} segment={segment} />
          ))}
        </div>
      </ExecutionCollapse>
    </div>
  );
}
