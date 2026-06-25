import type { ExecutionSegment, ExecutionStep, Message, MessageSegment } from '@/types';

function latestExecution(segments?: MessageSegment[]): ExecutionSegment | null {
  if (!segments) return null;
  for (let i = segments.length - 1; i >= 0; i -= 1) {
    const segment = segments[i];
    if (segment.type === 'execution') return segment.execution;
  }
  return null;
}

function latestRunningStep(segment: ExecutionSegment | null): ExecutionStep | null {
  if (!segment) return null;
  for (let i = segment.steps.length - 1; i >= 0; i -= 1) {
    const step = segment.steps[i];
    if (step.type === 'thinking') continue;
    if (step.status === 'running' || step.status === 'retrying') return step;
  }
  return null;
}

function toolSubject(step: ExecutionStep): string {
  const name = step.toolName || String(step.metadata?.toolName || '');
  if (name) return name;
  if (step.type === 'command') return '命令';
  if (step.type === 'file_read' || step.type === 'file_write' || step.type === 'file_edit') return '文件';
  if (step.type === 'web_search' || step.type === 'web_fetch' || step.type === 'research') return '资料';
  return '工具';
}

function phraseForStep(step: ExecutionStep): string {
  if (step.status === 'retrying') return `正在重试 ${toolSubject(step)}`;
  if (step.type === 'command') return '正在运行命令';
  if (step.type === 'file_read') return '正在读取文件';
  if (step.type === 'file_write' || step.type === 'file_edit') return '正在修改文件';
  if (step.type === 'web_search') return '正在搜索网页';
  if (step.type === 'web_fetch') return '正在浏览页面';
  if (step.type === 'research') return '正在整理资料';
  return `正在调用工具 ${toolSubject(step)}`;
}

/**
 * Short label describing what the streaming assistant turn is currently doing —
 * the active tool/step phrase when one is running, otherwise "正在思考中".
 */
export function deriveThinkingLabel(message: Message): string {
  const execution = latestExecution(message.segments);
  const runningStep = latestRunningStep(execution);
  if (runningStep) return phraseForStep(runningStep);
  if (execution?.status === 'running') {
    if (execution.toolCallCount > 0 || execution.commandCount > 0) return '正在处理工具结果';
    return '正在推进工作流';
  }
  if (message.content.trim()) return '正在组织回复';
  return '正在思考中';
}
