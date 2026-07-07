import type { ElementType, ReactNode } from 'react';
import {
  Archive,
  Brain,
  Camera,
  Check,
  CheckCircle2,
  ChevronRight,
  Clock,
  Copy,
  Cpu,
  ExternalLink,
  FilePlus,
  FileText,
  FolderSearch,
  FolderTree,
  GitBranch,
  GitCompare,
  Globe,
  History,
  Image,
  Keyboard,
  ListChecks,
  Loader2,
  MessageSquareQuote,
  MousePointerClick,
  Pencil,
  RotateCcw,
  ScrollText,
  Search,
  ShieldAlert,
  Sparkles,
  Terminal,
  Trash2,
  Wrench,
  X,
  XCircle,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { useWorkbenchStore } from '@/stores/workbenchStore';
import type { ToolCall } from '@/types';
import { formatDuration } from '@/lib/utils';
import { ExecutionCollapse } from './ExecutionCollapse';
import { SmoothStreamingText } from './SmoothStreamingText';
import { useExecutionDisclosure } from './useExecutionDisclosure';
import { useInlinePromptStore } from '@/stores/inlinePromptStore';
import { useReferenceStore, type NewReference } from '@/stores/referenceStore';
import { elementPopoverPosition } from '@/lib/selectionRef';
import { DiffViewer } from './CodeBlock';

interface ToolCardProps {
  tool: ToolCall;
  className?: string;
}

const toolIconMap: Record<string, ElementType> = {
  browser_open: Globe,
  browser_snapshot: Camera,
  browser_click: MousePointerClick,
  browser_input: Keyboard,
  browser_scroll: ScrollText,
  browser_wait: Clock,
  browser_screenshot: Camera,
  browser_close: X,
  web_search: Search,
  search_web: Search,
  web_fetch: FileText,
  fetch_url: FileText,
  research: Search,
  deep_research: Search,
  github_search: GitBranch,
  image_search: Search,
  visual_asset_search: Image,
  visual_asset_fetch: Image,
  visual_asset_prepare: Image,
  read_file: FileText,
  file_read: FileText,
  write_file: FilePlus,
  write_to_file: FilePlus,
  edit_file: Pencil,
  apply_patch: Pencil,
  delete_file: Trash2,
  search_workspace: FolderSearch,
  glob_search: FolderSearch,
  list_directory: FolderTree,
  list_files: FolderTree,
  snapshot: FolderTree,
  git_status: GitBranch,
  git_diff: GitCompare,
  git_history: History,
  git_commit: CheckCircle2,
  git_restore: RotateCcw,
  set_todo_list: ListChecks,
  list_artifact_skills: Sparkles,
  read_artifact_skill: ScrollText,
  skill_activate: Sparkles,
  approval_request: ShieldAlert,
  request_approval: ShieldAlert,
  ask_user_question: ShieldAlert,
  model_call: Cpu,
  context_compact: Archive,
  shell_command: Terminal,
  powershell: Terminal,
  cmd: Terminal,
  bash: Terminal,
  ipython: Terminal,
  thinking: Brain,
};

const statusConfig: Record<ToolCall['status'], { color: string; icon: ReactNode; label: string; title: string }> = {
  pending: {
    color: 'var(--v-text-faint)',
    icon: <Clock className="h-3.5 w-3.5" />,
    label: '等待中',
    title: '等待调用工具',
  },
  running: {
    color: 'var(--v-accent)',
    icon: <Loader2 className="h-3.5 w-3.5 animate-spin" />,
    label: '执行中',
    title: '正在调用工具',
  },
  success: {
    color: 'var(--v-accent)',
    icon: <Check className="h-3.5 w-3.5" />,
    label: '已完成',
    title: '已调用工具',
  },
  error: {
    color: 'var(--v-error)',
    icon: <XCircle className="h-3.5 w-3.5" />,
    label: '失败',
    title: '工具调用失败',
  },
};

function compactJson(value: unknown) {
  if (value === undefined || value === null) return '';
  if (typeof value === 'string') return value;
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

function titleForTool(name: string) {
  const map: Record<string, string> = {
    shell_command: 'Shell',
    powershell: 'PowerShell',
    cmd: 'CMD',
    ipython: 'iPython',
    web_search: 'Web Search',
    search_web: 'Web Search',
    web_fetch: 'Web Fetch',
    fetch_url: 'Web Fetch',
    research: 'Research',
    deep_research: 'Deep Research',
    image_search: 'Image Search',
    visual_asset_search: 'Image Search',
    visual_asset_fetch: 'Fetch Image',
    visual_asset_prepare: 'Prepare Image',
    read_file: 'Read File',
    file_read: 'Read File',
    write_file: 'Write File',
    write_to_file: 'Write File',
    edit_file: 'Edit File',
    apply_patch: 'Apply Patch',
    delete_file: 'Delete File',
    search_workspace: 'Search Workspace',
    glob_search: 'Glob Search',
    list_directory: 'List Directory',
    snapshot: 'Snapshot',
    set_todo_list: 'Task List',
    list_artifact_skills: 'Artifact Skills',
    read_artifact_skill: 'Read Skill',
    git_status: 'Git Status',
    git_diff: 'Git Diff',
    git_history: 'Git History',
  };
  return map[name] ?? name;
}

function panelTitle(name: string) {
  if (name === 'shell_command') return 'Shell';
  if (name === 'powershell') return 'PowerShell';
  if (name === 'cmd') return 'CMD';
  if (name === 'ipython') return 'Python';
  if (name.startsWith('git_')) return 'Git';
  if (name.startsWith('visual_asset') || name === 'image_search') return 'Image';
  if (name.startsWith('web_') || name.includes('search') || name.includes('fetch')) return 'Web';
  return 'Tool';
}

function resultObject(result: unknown): Record<string, unknown> | null {
  if (!result || typeof result !== 'object' || Array.isArray(result)) return null;
  return result as Record<string, unknown>;
}

function extractSearchResults(result: unknown) {
  if (Array.isArray(result)) {
    return result
      .filter((item) => item && typeof item === 'object')
      .slice(0, 8)
      .map((item) => {
        const record = item as Record<string, unknown>;
        return {
          title: String(record.title ?? record.name ?? record.url ?? 'Untitled'),
          url: String(record.url ?? record.link ?? ''),
          snippet: String(record.snippet ?? record.summary ?? record.content ?? record.text ?? ''),
        };
      });
  }
  const data = resultObject(result);
  const candidates = [
    data?.results,
    data?.items,
    data?.hits,
    data?.data,
    data?.sources,
  ].find(Array.isArray) as Array<Record<string, unknown>> | undefined;
  return (candidates ?? [])
    .filter((item) => item && typeof item === 'object')
    .slice(0, 8)
    .map((item) => ({
      title: String(item.title ?? item.name ?? item.url ?? 'Untitled'),
      url: String(item.url ?? item.link ?? ''),
      snippet: String(item.snippet ?? item.summary ?? item.content ?? item.text ?? ''),
    }));
}

function SearchResultView({ result }: { result: unknown }) {
  const items = extractSearchResults(result);
  const openReaderTab = useWorkbenchStore((s) => s.openReaderTab);
  if (!items.length) return null;
  return (
    <div className="flex flex-col gap-0.5 py-1">
      {items.map((item, index) => (
        <div
          key={`${item.url}-${index}`}
          onClick={() => item.url && openReaderTab(item.url)}
          className={cn(
            'group/result flex items-center gap-2.5 rounded-md px-1 py-1 transition-colors',
            item.url && 'cursor-pointer hover:bg-primary/[0.06]',
          )}
          title={item.url ? '在右侧阅读器中爬取并查看' : undefined}
        >
          <span
            className="h-3.5 w-3.5 shrink-0 rounded-sm border"
            style={{ background: 'var(--v-accent-16)', borderColor: 'var(--v-accent-24)' }}
          />
          <span className="min-w-0 flex-1 truncate text-[12px] text-foreground-muted transition-colors group-hover/result:text-foreground">
            {item.title}
          </span>
          {item.url && (
            <span className="shrink-0 font-mono-code text-[9.5px] text-foreground-subtle">
              {item.url.replace(/^https?:\/\//, '').split('/')[0]}
            </span>
          )}
          {item.url && (
            <span className="shrink-0 text-[10px] text-foreground-subtle opacity-0 transition-opacity group-hover/result:text-primary group-hover/result:opacity-100">
              打开 <ExternalLink className="inline h-2.5 w-2.5 align-[-1px]" />
            </span>
          )}
        </div>
      ))}
    </div>
  );
}

function extractImageCandidates(result: unknown) {
  const data = resultObject(result);
  const candidates = (Array.isArray(data?.candidates) ? data?.candidates : []) as Array<Record<string, unknown>>;
  return candidates.slice(0, 8).map((item) => ({
    assetId: String(item.asset_id ?? ''),
    provider: String(item.provider ?? ''),
    title: String(item.title ?? item.asset_id ?? 'Untitled image'),
    thumbnail: String(item.thumbnail_url ?? ''),
    source: String(item.source_url ?? ''),
    license: String(item.license ?? 'unknown'),
    licenseStatus: String(item.license_status ?? 'candidate_only'),
    width: item.width ? Number(item.width) : undefined,
    height: item.height ? Number(item.height) : undefined,
  }));
}

function ImageCandidateView({ result }: { result: unknown }) {
  const items = extractImageCandidates(result);
  if (!items.length) return null;
  return (
    <div className="grid grid-cols-2 gap-2 py-1 sm:grid-cols-4">
      {items.map((item, index) => {
        const canPreview = item.thumbnail.startsWith('http://') || item.thumbnail.startsWith('https://');
        return (
          <div
            key={`${item.assetId}-${index}`}
            className="group/img relative aspect-[4/3] overflow-hidden rounded-lg border border-border transition-colors hover:border-primary/50"
          >
            {canPreview ? (
              <img src={item.thumbnail} alt="" className="h-full w-full object-cover" loading="lazy" />
            ) : (
              <div className="h-full w-full bg-surface-elevated" />
            )}
            <span
              className={cn(
                'absolute bottom-1 left-1 rounded-full px-1.5 py-0.5 font-mono-code text-[8px] tracking-wide backdrop-blur',
                item.licenseStatus === 'cleared'
                  ? 'bg-success/20 text-success'
                  : item.licenseStatus === 'blocked'
                    ? 'bg-error/20 text-error'
                    : 'bg-primary/20 text-primary',
              )}
            >
              {item.licenseStatus}
            </span>
            {item.width && item.height && (
              <span className="absolute bottom-1 right-1 rounded bg-black/40 px-1 py-0.5 font-mono-code text-[8px] text-foreground/70">
                {item.width}x{item.height}
              </span>
            )}
            {item.source && (
              <a
                href={item.source}
                target="_blank"
                rel="noopener noreferrer"
                onClick={(event) => event.stopPropagation()}
                className="absolute inset-0 flex items-end justify-center bg-black/0 pb-1 opacity-0 transition-all group-hover/img:bg-black/40 group-hover/img:opacity-100"
                title={item.title}
              >
                <span className="inline-flex items-center gap-1 text-[10px] text-foreground">
                  source <ExternalLink className="h-2.5 w-2.5" />
                </span>
              </a>
            )}
          </div>
        );
      })}
    </div>
  );
}

function StoredImageView({ result }: { result: unknown }) {
  const data = resultObject(result);
  if (!data || !data.path) return null;
  return (
    <div className="space-y-2 rounded-md border border-border bg-surface px-3 py-2 text-xs">
      <div className="flex items-center gap-2 text-foreground">
        <Image className="h-3.5 w-3.5 text-primary" />
        <span className="font-medium">{String(data.path)}</span>
      </div>
      <div className="flex flex-wrap gap-2 font-mono-code text-[10.5px] text-foreground-subtle">
        {Boolean(data.width && data.height) && <span>{String(data.width)}x{String(data.height)}</span>}
        {Boolean(data.mime_type) && <span>{String(data.mime_type)}</span>}
        {Boolean(data.size_bytes) && <span>{String(data.size_bytes)} bytes</span>}
        {Boolean(data.license_status) && <span>{String(data.license_status)}</span>}
      </div>
      {Boolean(data.source_url) && (
        <a href={String(data.source_url)} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-[11px] text-primary/80 hover:text-primary">
          source <ExternalLink className="h-2.5 w-2.5" />
        </a>
      )}
    </div>
  );
}

function GitResultView({ tool }: { tool: ToolCall }) {
  const data = resultObject(tool.result);
  if (!data || !tool.name.startsWith('git_')) return null;
  if (data.is_git_repo === false) {
    return <div className="rounded-md bg-surface px-3 py-2 text-xs text-foreground-muted">当前 Workspace 不是 Git 仓库。</div>;
  }
  if (tool.name === 'git_status') {
    const rows = ['staged', 'modified', 'untracked', 'deleted', 'conflicts']
      .flatMap((key) => (Array.isArray(data[key]) ? (data[key] as string[]).map((path) => ({ key, path })) : []));
    return (
      <div className="space-y-1.5 rounded-md bg-surface px-3 py-2 text-xs">
        <div className="text-foreground">{String(data.branch ?? 'HEAD')} · {rows.length ? `${rows.length} changed` : 'Clean'}</div>
        {rows.slice(0, 20).map((row) => (
          <div key={`${row.key}-${row.path}`} className="flex gap-2 text-foreground-muted">
            <span className="w-16 text-foreground-subtle">{row.key}</span>
            <span className="min-w-0 truncate">{row.path}</span>
          </div>
        ))}
      </div>
    );
  }
  if (tool.name === 'git_diff') {
    const files = Array.isArray(data.files) ? data.files as Array<Record<string, unknown>> : [];
    return (
      <div className="space-y-2 text-xs">
        <div className="text-foreground-muted">
          {files.length} files changed · <span className="text-success">+{String(data.additions ?? 0)}</span>{' '}
          <span className="text-error">-{String(data.deletions ?? 0)}</span>
        </div>
        {files.slice(0, 5).map((file) => (
          <details key={String(file.path)} className="overflow-hidden rounded-md bg-surface" open={files.length === 1}>
            <summary className="cursor-pointer px-3 py-2 text-foreground">
              {String(file.path)} <span className="text-success">+{String(file.additions ?? 0)}</span>{' '}
              <span className="text-error">-{String(file.deletions ?? 0)}</span>
            </summary>
            <div className="border-t border-border p-2">
              <DiffViewer code={String(file.patch ?? '')} />
            </div>
          </details>
        ))}
      </div>
    );
  }
  return null;
}

function SkillResultView({ result }: { result: unknown }) {
  const data = resultObject(result);
  if (!data?.artifact_skill && !data?.skill_result) return null;
  const files = Array.isArray(data.files_read) ? data.files_read as Array<Record<string, unknown>> : [];
  const missing = Array.isArray(data.missing_files) ? data.missing_files.map(String) : [];
  const display = resultObject(data.display);
  const family = String(data.skill_family ?? display?.family ?? 'artifact');
  const accent = family === 'research' ? 'var(--v-accent)' : 'var(--v-accent)';
  return (
    <div className="space-y-3 rounded-md bg-surface px-3 py-3 text-xs">
      <div>
        <div className="text-[13px] font-semibold text-foreground">
          {String(display?.title ?? `Read ${String(data.skill ?? family).toUpperCase()} skill`)}
        </div>
        <div className="mt-1 leading-5 text-foreground-muted">
          {String(display?.summary ?? `Loaded ${files.length} skill files.`)}
        </div>
      </div>
      <div className="grid gap-1.5 sm:grid-cols-2">
        {files.map((file) => (
          <div key={String(file.path ?? file.name)} className="flex min-w-0 items-center gap-2 rounded border border-border bg-black/10 px-2 py-1.5">
            <ScrollText className="h-3.5 w-3.5 shrink-0" style={{ color: accent }} />
            <span className="min-w-0 flex-1 truncate text-foreground-muted">{String(file.name ?? 'skill file')}</span>
            <span className="shrink-0 font-mono-code text-[10.5px] text-foreground-subtle">{String(file.chars ?? 0)} chars</span>
          </div>
        ))}
      </div>
      {missing.length > 0 && (
        <div className="rounded border border-error/25 bg-error/10 px-2 py-1.5 text-error">
          缺失参考：{missing.join(', ')}
        </div>
      )}
      <div className="text-[11px] leading-5 text-foreground-subtle">
        Skill 原文已进入模型上下文；前端仅显示读取摘要，避免长文档占满工具卡片。
      </div>
    </div>
  );
}

function DefaultResultView({ tool }: { tool: ToolCall }) {
  if (tool.name === 'read_artifact_skill') {
    return <SkillResultView result={tool.result} />;
  }
  if (tool.name === 'image_search' || tool.name === 'visual_asset_search') {
    return <ImageCandidateView result={tool.result} />;
  }
  if (tool.name === 'visual_asset_fetch' || tool.name === 'visual_asset_prepare') {
    return <StoredImageView result={tool.result} />;
  }
  const searchView = (tool.name.includes('search') || tool.name === 'web_fetch' || tool.name === 'research' || tool.name === 'deep_research')
    ? <SearchResultView result={tool.result} />
    : null;
  const gitView = <GitResultView tool={tool} />;
  if (searchView || gitView) {
    return (
      <div className="space-y-2">
        {searchView}
        {gitView}
      </div>
    );
  }
  return null;
}

function hasStructuredResult(tool: ToolCall) {
  if (tool.name === 'read_artifact_skill') {
    const result = resultObject(tool.result);
    if (result?.artifact_skill || result?.skill_result) return true;
  }
  if (tool.name.startsWith('git_') && resultObject(tool.result)) return true;
  if ((tool.name === 'image_search' || tool.name === 'visual_asset_search') && extractImageCandidates(tool.result).length > 0) return true;
  if ((tool.name === 'visual_asset_fetch' || tool.name === 'visual_asset_prepare') && resultObject(tool.result)?.path) return true;
  if ((tool.name.includes('search') || tool.name === 'web_fetch' || tool.name === 'research' || tool.name === 'deep_research') && extractSearchResults(tool.result).length > 0) return true;
  return false;
}

export function ToolCard({ tool, className }: ToolCardProps) {
  const disclosure = useExecutionDisclosure({
    id: tool.id,
    status: tool.status,
    defaultExpanded: tool.status === 'running' || tool.status === 'error',
    runningStatuses: ['running'],
    failedStatuses: ['error'],
    terminalStatuses: ['success', 'error'],
  });
  const expanded = disclosure.expanded;
  const config = statusConfig[tool.status];
  const Icon = toolIconMap[tool.name] ?? Wrench;
  const title = titleForTool(tool.name);
  const showStructuredResult = hasStructuredResult(tool);
  const structuredResult = showStructuredResult ? <DefaultResultView tool={tool} /> : null;
  const argsText = compactJson(tool.arguments);
  const resultText = compactJson(tool.result);
  const addReference = useReferenceStore((state) => state.addReference);
  const openPrompt = useInlinePromptStore((state) => state.openPrompt);
  const fullText = [title, argsText, resultText, tool.error].filter(Boolean).join('\n\n');
  const draft: NewReference = {
    sourceType: 'artifact-block',
    sourceId: tool.id,
    title: `Tool · ${title}`,
    preview: fullText.slice(0, 4000),
    location: { blockId: tool.id, blockType: 'tool' },
    payload: { tool },
  };

  return (
    <div
      className={cn(
        'group/toolrow relative rounded-[9px] border bg-primary/[0.02] transition-colors',
        tool.status === 'error' ? 'border-error/25' : 'border-border hover:border-border-hover',
        className,
      )}
    >
      <div className="flex items-center gap-2.5 px-3 py-2">
        <button
          type="button"
          onClick={() => disclosure.toggle()}
          className="flex min-w-0 flex-1 items-center gap-2.5 text-left"
        >
          <span className="w-3.5 shrink-0 text-center" style={{ color: config.color }}>
            {tool.status === 'running' ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : tool.status === 'error' ? (
              <XCircle className="h-3.5 w-3.5" />
            ) : (
              <Icon className="h-3.5 w-3.5" />
            )}
          </span>
          <span className="shrink-0 font-mono-code text-[11.5px] text-foreground">{tool.name}</span>
          <span
            className="execution-title min-w-0 flex-1 truncate text-[11px] text-foreground-subtle"
            data-motion={disclosure.titleMotion}
            data-tone={disclosure.tone}
            data-kind={tool.name === 'shell_command' || tool.name === 'powershell' || tool.name === 'cmd' || tool.name === 'ipython' ? 'command' : tool.name.startsWith('web_') ? 'web' : 'tool'}
          >
            <SmoothStreamingText text={config.title} active={tool.status === 'running'} />
            <span className="ml-1">{title}</span>
          </span>
          {tool.duration !== undefined && (
            <span className="shrink-0 font-mono-code text-[9.5px] text-foreground-subtle">
              {formatDuration(tool.duration)}
            </span>
          )}
          <ChevronRight
            className="h-3 w-3 shrink-0 text-foreground-subtle transition-transform duration-200"
            style={{ transform: expanded ? 'rotate(90deg)' : 'rotate(0deg)' }}
          />
        </button>
        <span className="hidden shrink-0 items-center gap-0.5 group-hover/toolrow:flex group-focus-within/toolrow:flex" data-quote-card="tool">
          <button type="button" onClick={() => addReference(draft)} className="rounded p-0.5 text-foreground-subtle hover:bg-white/5 hover:text-foreground" title="引用完整工具">
            <MessageSquareQuote className="h-3.5 w-3.5" />
          </button>
          <button type="button" onClick={(event) => openPrompt(draft, elementPopoverPosition(event.currentTarget, 340, 150))} className="rounded p-0.5 text-foreground-subtle hover:bg-white/5 hover:text-primary-hover" title="回复">
            <Sparkles className="h-3.5 w-3.5" />
          </button>
          <button type="button" onClick={() => void navigator.clipboard?.writeText(fullText).catch(() => {})} className="rounded p-0.5 text-foreground-subtle hover:bg-white/5 hover:text-foreground" title="复制完整工具">
            <Copy className="h-3.5 w-3.5" />
          </button>
        </span>
      </div>
      <ExecutionCollapse open={expanded}>
        <div
          className={cn(
            'codex-panel-reveal border-t border-dashed px-3 py-2.5',
            tool.status === 'error' ? 'border-error/20' : 'border-border',
          )}
        >
          <div className="mb-2 flex items-center gap-2 font-mono-code text-[9.5px] uppercase tracking-[1.5px] text-foreground-subtle">
            <Icon className="h-3 w-3" style={{ color: config.color }} />
            {panelTitle(tool.name)}
          </div>
          <div className="max-h-[360px] space-y-3 overflow-auto font-mono text-sm leading-6">
            {tool.status === 'running' && tool.argumentsRaw ? (
              <div>
                <span className="font-mono-code text-[10.5px] uppercase tracking-[0.08em] text-foreground-subtle">参数</span>
                <pre className="mt-1 whitespace-pre-wrap break-words text-foreground-muted">
                  <SmoothStreamingText text={tool.argumentsRaw} active chunkSize={4} />
                </pre>
              </div>
            ) : (
              argsText && (
                <div>
                  <span className="font-mono-code text-[10.5px] uppercase tracking-[0.08em] text-foreground-subtle">参数</span>
                  <pre className="mt-1 whitespace-pre-wrap break-words text-foreground-muted">{argsText}</pre>
                </div>
              )
            )}
            {tool.result !== undefined && (
              <div>
                <span className="font-mono-code text-[10.5px] uppercase tracking-[0.08em] text-foreground-subtle">结果</span>
                <div className="mt-1">{structuredResult}</div>
                {!showStructuredResult && <pre className="mt-1 whitespace-pre-wrap break-words text-foreground-muted">{resultText}</pre>}
              </div>
            )}
            {tool.error && (
              <div>
                <span className="font-mono-code text-[10.5px] uppercase tracking-[0.08em] text-error/70">错误</span>
                <pre className="mt-1 whitespace-pre-wrap break-words text-error">{tool.error}</pre>
              </div>
            )}
            {!argsText && tool.result === undefined && !tool.error && (
              <span className="text-foreground-subtle">无输出</span>
            )}
          </div>
          <div className={cn('mt-2 flex items-center justify-end gap-1.5 text-[11px]', tool.status === 'error' ? 'text-error' : 'text-foreground-subtle')}>
            {config.icon}
            <span>{config.label}</span>
          </div>
        </div>
      </ExecutionCollapse>
    </div>
  );
}
