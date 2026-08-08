import { useState } from 'react';
import {
  ArrowUpRight,
  Check,
  Copy,
  FileCode2,
  FileSpreadsheet,
  FileText,
  FileType2,
  Globe2,
  Image,
  MessageSquareQuote,
  Pencil,
  Presentation,
  RotateCcw,
  Sparkles,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { formatBytes, copyToClipboard } from '@/lib/utils';
import type { ArtifactRef, Message, MessageSegment, Reference, UploadedFileMeta } from '@/types';
import { useChatStore } from '@/stores/chatStore';
import { useScopedConversationId, useScopedIsStreaming } from '@/hooks/useConversationScope';
import { useWorkbenchStore } from '@/stores/workbenchStore';
import { useReferenceStore, type NewReference } from '@/stores/referenceStore';
import { useInlinePromptStore } from '@/stores/inlinePromptStore';
import { useUIStore } from '@/stores/uiStore';
import { MarkdownRenderer } from './MarkdownRenderer';
import { useSmoothStream } from '@/lib/useSmoothStream';
import { ToolCard } from './ToolCard';
import { TodoCard } from './TodoCard';
import { ExecutionSegmentCard } from './ExecutionSegmentCard';
import { WorkflowErrorCard } from './WorkflowErrorCard';
import { ThinkingIndicator } from './ThinkingIndicator';
import { ComposingToolCallIndicator } from './ComposingToolCallIndicator';
import { ProcessPanel } from './ProcessPanel';
import { elementPopoverPosition } from '@/lib/selectionRef';
import { COMPOSER_MODE_MAP } from '@/lib/composerModes';

interface MessageBubbleProps {
  message: Message;
  className?: string;
  /** When true, render with reduced opacity and block interaction (messages queued for wipe on edit/retry). */
  dimmed?: boolean;
}

export function AssistantTextBlock({ content, streaming = false }: { content: string; streaming?: boolean }) {
  // Velocity-smoothed reveal while streaming; instant full text once done.
  const { shown } = useSmoothStream(content, streaming);
  if (!content) return null;
  return (
    <div
      className={cn(
        'mb-2 w-full text-[15px] leading-6 text-[#EAE5DA]',
        streaming && 'text-foreground',
      )}
    >
      <div data-quote-source="chat" className={streaming ? 'stream-caret-host' : undefined}>
        <MarkdownRenderer content={streaming ? shown : content} className="text-[15px] leading-6" />
      </div>
    </div>
  );
}

export function SegmentRenderer({
  segment,
  streaming,
  messageId,
}: {
  segment: MessageSegment;
  streaming?: boolean;
  messageId?: string;
}) {
  if (segment.type === 'thinking') {
    return null;
  }

  if (segment.type === 'tool') {
    return <ToolCard tool={segment.tool} />;
  }

  if (segment.type === 'execution') {
    return <ExecutionSegmentCard segment={segment.execution} />;
  }

  if (segment.type === 'workflow_error') {
    return (
      <WorkflowErrorCard
        error={segment.error}
        retryPrompt={segment.retryPrompt}
        messageId={messageId}
        segmentId={segment.id}
      />
    );
  }

  if (segment.type === 'artifact') {
    return <ArtifactCard artifact={segment.artifact} />;
  }

  return <AssistantTextBlock content={segment.content} streaming={streaming} />;
}

function FileIcon({ file }: { file: UploadedFileMeta }) {
  if (file.mimeType?.startsWith('image/')) return <Image className="h-3.5 w-3.5 text-primary" />;
  return <FileText className="h-3.5 w-3.5 text-foreground-subtle" />;
}

function CopyButton({
  text,
  className,
  iconClass = 'h-3.5 w-3.5',
  title = '复制',
}: {
  text: string;
  className?: string;
  iconClass?: string;
  title?: string;
}) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      onClick={(event) => {
        event.stopPropagation();
        void copyToClipboard(text).then((ok) => {
          if (!ok) return;
          setCopied(true);
          window.setTimeout(() => setCopied(false), 1200);
        });
      }}
      className={className}
      title={copied ? '已复制' : title}
    >
      {copied ? <Check className={iconClass} /> : <Copy className={iconClass} />}
    </button>
  );
}

function CardActions({ draft, copyText }: { draft: NewReference; copyText: string }) {
  const addReference = useReferenceStore((state) => state.addReference);
  const openPrompt = useInlinePromptStore((state) => state.openPrompt);
  return (
    <span className="ml-auto hidden shrink-0 items-center gap-0.5 group-hover:flex group-focus-within:flex">
      <button
        type="button"
        onClick={(event) => {
          event.stopPropagation();
          addReference(draft);
        }}
        className="rounded-md p-1 text-foreground-subtle transition-colors hover:bg-primary/10 hover:text-primary"
        title="引用"
      >
        <MessageSquareQuote className="h-3 w-3" />
      </button>
      <button
        type="button"
        onClick={(event) => {
          event.stopPropagation();
          openPrompt(draft, elementPopoverPosition(event.currentTarget, 340, 150));
        }}
        className="rounded-md p-1 text-foreground-subtle transition-colors hover:bg-primary/10 hover:text-primary"
        title="回复"
      >
        <Sparkles className="h-3 w-3" />
      </button>
      <CopyButton
        text={copyText}
        className="rounded-md p-1 text-foreground-subtle transition-colors hover:bg-primary/10 hover:text-primary"
        iconClass="h-3 w-3"
      />
    </span>
  );
}

function FileCard({ file, conversationId }: { file: UploadedFileMeta; conversationId: string | null }) {
  const openInWorkbench = useWorkbenchStore((state) => state.openFile);
  const canOpen = Boolean(conversationId && file.workspacePath);
  const openFile = () => {
    if (!canOpen || !conversationId) return;
    // Open the uploaded/generated file as an editable workbench tab.
    void openInWorkbench(conversationId, file.workspacePath);
  };
  const draft: NewReference = {
    sourceType: 'artifact-block',
    sourceId: file.id,
    title: file.originalName,
    preview: `Uploaded file: ${file.originalName}\nPath: ${file.workspacePath}\nType: ${file.mimeType}\nSize: ${formatBytes(file.size)}`,
    location: {
      filePath: file.workspacePath,
      workspaceId: conversationId ?? undefined,
    },
  };

  return (
    <div
      role="button"
      tabIndex={0}
      onClick={openFile}
      onKeyDown={(event) => {
        if ((event.key === 'Enter' || event.key === ' ') && canOpen) openFile();
      }}
      className={cn(
        'group flex max-w-[320px] items-center gap-2 rounded-lg border px-2.5 py-2 text-left text-xs transition-colors',
        file.status === 'failed'
          ? 'border-error/30 bg-error/10 text-error'
          : 'border-white/[0.14] bg-[rgba(16,17,19,0.6)] text-foreground hover:border-[#E3A455]/40 hover:bg-white/[0.04]',
        !canOpen && 'cursor-default',
      )}
    >
      <FileIcon file={file} />
      <span className="min-w-0 flex-1">
        <span className="block truncate font-medium">{file.originalName}</span>
        <span className="block truncate text-[10px] text-foreground-subtle">
          {file.status === 'failed' ? file.error || '解析失败' : `${file.ext || 'file'} · ${formatBytes(file.size)}`}
        </span>
      </span>
      <CardActions draft={draft} copyText={draft.preview} />
    </div>
  );
}

function ReferenceHistoryCard({ ref }: { ref: Reference }) {
  const openFile = useWorkbenchStore((state) => state.openFile);
  const focusSource = () => {
    if (ref.location?.filePath) {
      void openFile(ref.location.workspaceId ?? null, ref.location.filePath, {
        reveal: {
          lineStart: ref.location.lineStart,
          lineEnd: ref.location.lineEnd,
          blockId: ref.location.blockId,
          elementId: ref.location.elementId,
          cssPath: ref.location.cssPath,
          pageIndex: ref.location.pageIndex,
          sheetName: ref.location.sheetName,
          cellRange: ref.location.cellRange,
          slideIndex: ref.location.slideIndex,
        },
      });
      return;
    }
    if (ref.location?.messageId) {
      const el = document.querySelector(`[data-msg-id="${ref.location.messageId}"]`);
      el?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  };
  const draft: NewReference = {
    sourceType: ref.sourceType,
    sourceId: ref.sourceId,
    title: ref.title,
    preview: ref.preview,
    instruction: ref.instruction,
    location: ref.location,
    payload: ref.payload,
  };
  return (
    <div
      role="button"
      tabIndex={0}
      onClick={focusSource}
      onKeyDown={(event) => {
        if (event.key === 'Enter' || event.key === ' ') focusSource();
      }}
      className="group flex max-w-[320px] items-center gap-2 rounded-r-lg rounded-l-none border-l-2 border-[#E3A455]/50 bg-white/[0.03] px-2.5 py-2 text-left text-xs text-[#EAE5DA] transition-colors hover:bg-[#E3A455]/[0.06]"
      data-quote-card="reference"
    >
      <MessageSquareQuote className="h-3.5 w-3.5 shrink-0 text-[#E3A455]" />
      <span className="min-w-0 flex-1">
        <span className="block truncate font-medium">{ref.title}</span>
        <span className="block truncate text-[10px] text-foreground-subtle">{ref.sourceType}</span>
      </span>
      <CardActions draft={draft} copyText={`${ref.title}\n${ref.preview}`} />
    </div>
  );
}

function ModeHistoryCard({ modeId }: { modeId: string }) {
  const mode = COMPOSER_MODE_MAP[modeId];
  if (!mode) return null;
  const Icon = mode.icon;
  return (
    <div
      className="flex max-w-[280px] items-center gap-2 rounded-lg border border-primary/25 bg-primary/[0.05] px-2.5 py-2 text-left"
      title={mode.description}
    >
      <span className="grid h-7 w-7 shrink-0 place-items-center rounded-md border border-primary/20 bg-primary/[0.08] text-primary">
        <Icon className="h-3.5 w-3.5" />
      </span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-xs font-medium text-foreground">{mode.name}</span>
        <span className="block truncate font-mono text-[9.5px] text-foreground-subtle">能力提示 · 已随本轮发送</span>
      </span>
    </div>
  );
}

function artifactExtension(path: string) {
  const file = path.split(/[\\/]/).pop() || path;
  const dot = file.lastIndexOf('.');
  return dot >= 0 ? file.slice(dot + 1).toLowerCase() : '';
}

function ArtifactIcon({ artifact }: { artifact: ArtifactRef }) {
  const ext = artifactExtension(artifact.path);
  const mime = artifact.mimeType || '';
  const cls = 'h-5 w-5';
  if (mime.startsWith('image/')) return <Image className={cls} />;
  if (['html', 'htm'].includes(ext)) return <Globe2 className={cls} />;
  if (['py', 'ts', 'tsx', 'js', 'jsx', 'json', 'css'].includes(ext)) return <FileCode2 className={cls} />;
  if (['ppt', 'pptx'].includes(ext)) return <Presentation className={cls} />;
  if (['xls', 'xlsx', 'csv'].includes(ext)) return <FileSpreadsheet className={cls} />;
  if (['pdf', 'doc', 'docx', 'md', 'txt'].includes(ext)) return <FileType2 className={cls} />;
  return <FileText className={cls} />;
}

function artifactTypeLabel(artifact: ArtifactRef) {
  const ext = artifactExtension(artifact.path);
  if (artifact.kind) return artifact.kind;
  if (ext) return ext.toUpperCase();
  if (artifact.mimeType) return artifact.mimeType;
  return 'Artifact';
}

function ArtifactCard({ artifact }: { artifact: ArtifactRef }) {
  const openInWorkbench = useWorkbenchStore((state) => state.openFile);
  const openFile = () => {
    if (!artifact.path) return;
    void openInWorkbench(artifact.workspaceId ?? null, artifact.path);
  };
  const draft: NewReference = {
    sourceType: 'artifact-block',
    sourceId: artifact.id,
    title: artifact.title,
    preview: `Agent artifact: ${artifact.title}\nPath: ${artifact.path}${artifact.description ? `\n${artifact.description}` : ''}`,
    location: {
      filePath: artifact.path,
      workspaceId: artifact.workspaceId ?? undefined,
    },
  };
  const typeLabel = artifactTypeLabel(artifact);
  return (
    <div className="group/artifact hoverable relative my-1 w-full max-w-[680px] overflow-hidden rounded-xl border border-white/[0.12] bg-surface text-xs text-[#EAE5DA] shadow-[0_2px_10px_rgba(0,0,0,0.22)] transition-colors hover:border-[#E3A455]/40">
      <div className="pointer-events-none absolute -top-3.5 right-3 z-10 flex items-center gap-0.5 rounded-lg border border-white/[0.14] bg-[#101113] p-[3px] opacity-0 shadow-[0_8px_20px_rgba(0,0,0,0.4)] transition-all duration-150 group-hover/artifact:pointer-events-auto group-hover/artifact:translate-y-0 group-hover/artifact:opacity-100">
        <CardActions draft={draft} copyText={draft.preview} />
      </div>

      <div className="flex items-center gap-2 border-b border-white/[0.08] px-3.5 py-2">
        <span className="h-[6px] w-[6px] shrink-0 rotate-45 bg-[#E3A455]" />
        <span className="font-mono-code text-[9.5px] uppercase tracking-[1.5px] text-[#E3A455]">交付 · deliver</span>
      </div>

      <div
        role="button"
        tabIndex={0}
        onClick={openFile}
        onKeyDown={(event) => {
          if (event.key === 'Enter' || event.key === ' ') openFile();
        }}
        className="flex items-center gap-3.5 px-4 py-3.5 text-left"
        data-quote-card="artifact"
      >
        <div className="flex h-[54px] w-[74px] shrink-0 flex-col items-center justify-center gap-1 rounded-lg border border-white/[0.10] bg-white/[0.035] text-[#F0B96B]">
          <ArtifactIcon artifact={artifact} />
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex min-w-0 items-center gap-2">
            <span className="truncate font-mono-code text-[12px] text-[#EAE5DA]">{artifact.title}</span>
            <span className="shrink-0 rounded-md border border-[#E3A455]/20 bg-[#E3A455]/10 px-1.5 py-0.5 text-[9.5px] font-medium uppercase tracking-wide text-[#F0B96B]">
              {typeLabel}
            </span>
          </div>
          {artifact.size !== undefined && (
            <div className="mt-1.5 text-[11px] text-foreground-subtle">{formatBytes(artifact.size)}</div>
          )}
          {artifact.description && (
            <div className="mt-1.5 line-clamp-2 max-w-[420px] text-[11.5px] leading-5 text-foreground-subtle">
              {artifact.description}
            </div>
          )}
          <div className="mt-1.5 truncate font-mono-code text-[10px] text-foreground-subtle">{artifact.path}</div>
        </div>
        <button
          type="button"
          onClick={(event) => {
            event.stopPropagation();
            openFile();
          }}
          className="btn-amber flex h-[34px] shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg bg-[#E3A455] px-3.5 text-[12px] font-semibold text-[#241708] transition-colors hover:bg-[#F0B96B]"
        >
          <ArrowUpRight className="h-3.5 w-3.5" />
          在 Workbench 打开
        </button>
      </div>
    </div>
  );
}

export function MessageBubble({ message, className, dimmed }: MessageBubbleProps) {
  const isMobile = useUIStore((s) => s.isMobile);
  const isUser = message.role === 'user';
  const isAssistant = message.role === 'assistant';
  const hasContent = message.content && message.content.length > 0;
  const visibleSegments = message.segments?.filter((segment) => segment.type !== 'thinking') ?? [];
  const hasSegments = visibleSegments.length > 0;
  const fallbackToolSegments: MessageSegment[] =
    !hasSegments && message.toolCalls
      ? message.toolCalls.map((tool) => ({ id: `tool-${tool.id}`, type: 'tool' as const, tool }))
      : [];
  // Scope-aware: no provider (center panel) → this is `currentConversationId`, so
  // every read below is unchanged. Inside a ConversationScopeProvider (side panel)
  // it targets the scoped conversation instead.
  const conversationId = useScopedConversationId();
  const isStreaming = useScopedIsStreaming();
  const beginEditMessage = useChatStore((state) => state.beginEditMessage);
  const retryMessage = useChatStore((state) => state.retryMessage);
  // 编辑/重试 mutate center-only singleton state (editingTurn/inputText/references),
  // so they are center-only affordances in v1 — hidden inside a side scope.
  const isCenterScope = useChatStore((state) => conversationId === state.currentConversationId);
  const scopedConversation = useChatStore((state) =>
    state.conversations.find((item) => item.id === conversationId),
  );
  const workspaceId = String(
    scopedConversation?.metadata?.workspace_id ||
      scopedConversation?.metadata?.project_id ||
      conversationId ||
      '',
  );

  // Persisted system markers (e.g. "[自动恢复] …" rows written by the backend for
  // internal resume turns) render as a subtle centered note instead of a bubble.
  // System messages carrying segments (workflow error cards) keep the normal path.
  if (message.role === 'system' && !hasSegments) {
    if (!hasContent) return null;
    return (
      <div data-msg-id={message.id} className={cn('flex justify-center py-2', className)}>
        <span className="max-w-[80%] select-none text-center text-[11px] text-foreground-subtle">
          {message.content}
        </span>
      </div>
    );
  }

  // Every assistant turn is one work round: tuck the messy middle into a single
  // collapsible ProcessPanel and surface the final answer + deliverables in the
  // main flow. This keeps Chat/Work/Code consistent and prevents a long run from
  // spraying dozens of separate tool cards into the conversation.
  // Final answer = the run of trailing `text` segments at the tail of the sequence.
  let finalTextStart = visibleSegments.length;
  while (finalTextStart > 0 && visibleSegments[finalTextStart - 1].type === 'text') {
    finalTextStart -= 1;
  }
  const finalTextSegments = visibleSegments.slice(finalTextStart);
  // Artifacts are deliverables — always shown in the main flow, never tucked away.
  const artifactSegments = visibleSegments.filter((segment) => segment.type === 'artifact');
  // Interruption/error cards must stay visible so the user can click 继续任务 —
  // never bury them inside the collapsed process panel.
  const workflowErrorSegments = visibleSegments.filter(
    (segment) => segment.type === 'workflow_error',
  );
  // Process = everything else (tool / execution / interleaved text), minus the
  // trailing answer text, the artifacts, and the error cards in the main flow.
  const processSegments = visibleSegments
    .slice(0, finalTextStart)
    .filter((segment) => segment.type !== 'artifact' && segment.type !== 'workflow_error');

  return (
    <div
      data-msg-id={message.id}
      className={cn(
        'group flex py-3 transition-opacity duration-150',
        isUser && 'flex-row-reverse',
        dimmed && 'pointer-events-none select-none opacity-30',
        className,
      )}
    >
      <div className={cn('min-w-0', isUser ? 'ml-auto flex w-auto max-w-[94%] flex-col items-end sm:max-w-[88%]' : 'flex-1')}>
        {isUser && hasContent && (
          <div className="group/user relative mb-1 max-w-full">
            <div
              data-quote-source="chat"
              data-quote-msg={message.id}
              className="max-w-full rounded-xl rounded-tr-sm border border-white/[0.08] bg-[#242528] px-3.5 py-2.5 text-left text-[15px] leading-6 text-[#EAE5DA]"
            >
              <MarkdownRenderer content={message.content} className="text-[15px] leading-6" />
            </div>
            <div className="mt-1 flex items-center justify-end gap-0.5 self-end rounded-lg border border-white/[0.10] bg-[#101113] p-[3px] shadow-[0_8px_20px_rgba(0,0,0,0.4)] sm:absolute sm:-bottom-8 sm:right-1 sm:z-10 sm:mt-0 sm:hidden sm:border-white/[0.14] sm:group-hover/user:flex sm:group-focus-within/user:flex">
              <CopyButton
                text={message.content}
                className={cn('flex items-center justify-center rounded-md text-foreground-subtle hover:bg-primary/10 hover:text-primary', isMobile ? 'h-10 w-10' : 'p-1')}
                iconClass="h-3.5 w-3.5"
              />
              {isCenterScope && (
                <>
                  <button
                    type="button"
                    disabled={isStreaming}
                    onClick={() => beginEditMessage(message.id)}
                    className={cn('flex items-center justify-center rounded-md text-foreground-subtle hover:bg-primary/10 hover:text-primary disabled:cursor-not-allowed disabled:opacity-40', isMobile ? 'h-10 w-10' : 'p-1')}
                    title="修改"
                  >
                    <Pencil className="h-3.5 w-3.5" />
                  </button>
                  <button
                    type="button"
                    disabled={isStreaming}
                    onClick={() => void retryMessage(message.id)}
                    className={cn('flex items-center justify-center rounded-md text-foreground-subtle hover:bg-primary/10 hover:text-primary disabled:cursor-not-allowed disabled:opacity-40', isMobile ? 'h-10 w-10' : 'p-1')}
                    title="重试"
                  >
                    <RotateCcw className="h-3.5 w-3.5" />
                  </button>
                </>
              )}
            </div>
          </div>
        )}

        {isUser && ((message.files && message.files.length > 0) || (message.references && message.references.length > 0) || (message.modes && message.modes.length > 0)) && (
          <div className="mb-2 flex max-w-full flex-wrap justify-end gap-2">
            {message.files?.map((file) => (
              <FileCard key={file.id} file={file} conversationId={workspaceId || conversationId} />
            ))}
            {message.references?.map((ref) => (
              <ReferenceHistoryCard key={ref.id} ref={ref} />
            ))}
            {message.modes?.map((modeId) => (
              <ModeHistoryCard key={modeId} modeId={modeId} />
            ))}
          </div>
        )}

        {!isUser && hasSegments && (
          <div className="w-full space-y-2.5">
            {processSegments.length > 0 && <ProcessPanel segments={processSegments} message={message} />}
            {finalTextSegments.map((segment, index) => (
              <SegmentRenderer
                key={`${segment.id}-final-${index}`}
                segment={segment}
                streaming={message.status === 'streaming' && index === finalTextSegments.length - 1}
              />
            ))}
            {artifactSegments.map((segment, index) => (
              <SegmentRenderer key={`${segment.id}-artifact-${index}`} segment={segment} />
            ))}
            {workflowErrorSegments.map((segment, index) => (
              <SegmentRenderer
                key={`${segment.id}-wferr-${index}`}
                segment={segment}
                messageId={message.id}
              />
            ))}
          </div>
        )}

        {isAssistant && !hasSegments && (
          <>
            {hasContent && <AssistantTextBlock content={message.content} streaming={message.status === 'streaming'} />}

            {/* Todo Card */}
            {message.todo && message.todo.items && message.todo.items.length > 0 && (
              <TodoCard items={message.todo.items as any} count={message.todo.count} />
            )}

            {fallbackToolSegments.length > 0 && <ProcessPanel segments={fallbackToolSegments} message={message} />}
          </>
        )}

        {isAssistant && message.status === 'streaming' && <ComposingToolCallIndicator message={message} />}
        {isAssistant && message.status === 'streaming' && <ThinkingIndicator message={message} />}
      </div>
    </div>
  );
}
