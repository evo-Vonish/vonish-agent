import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Copy,
  Download,
  FileText,
  Folder,
  FolderPlus,
  Hammer,
  History,
  Link2,
  Loader2,
  MessageSquare,
  MoreHorizontal,
  Package,
  Palette,
  Pencil,
  Plus,
  Search,
  SlidersHorizontal,
  Trash2,
  Wrench,
  X,
} from 'lucide-react';
import { cn, formatTime } from '@/lib/utils';
import { useUIStore, type AppMode } from '@/stores/uiStore';
import { useChatStore, latestConversationForMode } from '@/stores/chatStore';
import { useDesignStore } from '@/stores/designStore';
import { normalizeChatMode } from '@/types';
import { useSessionDraftStore } from '@/stores/sessionDraftStore';
import { useWorkspaceStore } from '@/stores/workspaceStore';
import { useI18n } from '@/i18n';
import type { Conversation } from '@/types';
import { Tooltip } from '@/components/ui/Tooltip';
import {
  exportConversation,
  searchConversations,
  type ConversationSearchResult,
  type ExportConversationOptions,
} from '@/services/api';
import { useWorkbenchStore } from '@/stores/workbenchStore';
import { AccountMenu } from '@/components/layout/AccountMenu';
import { VersionBadge } from '@/components/layout/VersionBadge';

interface SidebarProps {
  className?: string;
}

const modeTabs = [
  { id: 'chat' as const, label: 'Chat', icon: MessageSquare },
  { id: 'build' as const, label: 'Build', icon: Hammer },
  { id: 'design' as const, label: 'Design', icon: Palette },
];

const modeCopy: Record<AppMode, {
  newLabel: string;
  projectTitle: string;
  conversationTitle: string;
  searchPlaceholder: string;
  clearLabel: string;
}> = {
  chat: {
    newLabel: 'New chat',
    projectTitle: '',
    conversationTitle: 'Recents',
    searchPlaceholder: 'Search chats',
    clearLabel: 'Clear all chats',
  },
  build: {
    newLabel: 'New task',
    projectTitle: 'Projects',
    conversationTitle: 'Build recents',
    searchPlaceholder: 'Search build',
    clearLabel: 'Clear all projects and tasks',
  },
  design: {
    newLabel: 'New design',
    projectTitle: 'Projects',
    conversationTitle: 'Designs',
    searchPlaceholder: 'Search designs',
    clearLabel: 'Clear all designs',
  },
};

const defaultExportOptions = (title = ''): ExportConversationOptions => ({
  format: 'html',
  anonymize: true,
  includeBasicInfo: true,
  includeModelName: true,
  modelNameMode: 'generic',
  customModelName: '',
  includeUserMessages: true,
  includeAssistantMessages: true,
  includeFinalText: true,
  includeThinking: false,
  includeExecution: true,
  includeToolCalls: true,
  includeToolPayload: false,
  includeToolResult: true,
  includeToolErrors: true,
  includeAttachments: true,
  includeWorkspace: false,
  includeSystemEvents: true,
  customTitle: title,
});

function HighlightSnippet({ snippet, ranges }: { snippet: string; ranges: [number, number][] }) {
  if (!ranges.length) return <>{snippet}</>;
  const parts: React.ReactNode[] = [];
  let last = 0;
  ranges.forEach(([start, end], i) => {
    if (start > last) parts.push(<span key={`t-${i}`}>{snippet.slice(last, start)}</span>);
    parts.push(
      <mark key={`m-${i}`} className="rounded bg-primary/20 px-0.5 text-primary">
        {snippet.slice(start, end)}
      </mark>,
    );
    last = end;
  });
  if (last < snippet.length) parts.push(<span key="tail">{snippet.slice(last)}</span>);
  return <>{parts}</>;
}

function SidebarIconButton({
  title,
  onClick,
  children,
  danger,
}: {
  title: string;
  onClick: (event: React.MouseEvent) => void;
  children: React.ReactNode;
  danger?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      title={title}
      className={cn(
        'grid h-10 w-10 place-items-center rounded-md text-foreground-subtle opacity-100 transition-all hover:bg-primary/10 focus-visible:opacity-100 md:h-7 md:w-7 md:opacity-0 md:group-hover:opacity-100',
        danger ? 'hover:text-error' : 'hover:text-primary',
      )}
    >
      {children}
    </button>
  );
}

/** Flat nav row in the Claude-Desktop style: 16px icon + 13px label, 34px tall. */
function NavRow({
  icon,
  label,
  onClick,
  title,
  trailing,
}: {
  icon: React.ReactNode;
  label: string;
  onClick: () => void;
  title?: string;
  trailing?: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      title={title}
      className="flex h-11 w-full items-center gap-2.5 rounded-lg px-2.5 text-left text-[13px] font-normal text-foreground-muted transition-colors hover:bg-white/[0.05] hover:text-foreground md:h-[34px]"
    >
      <span className="grid h-4 w-4 shrink-0 place-items-center">{icon}</span>
      <span className="min-w-0 flex-1 truncate">{label}</span>
      {trailing}
    </button>
  );
}

function ConversationRow({
  conversation,
  active,
  searchResult,
  nested = false,
  onSelect,
  onExport,
  onDelete,
  onMove,
  moveTarget,
  isRunning = false,
}: {
  conversation: Conversation;
  active: boolean;
  searchResult?: ConversationSearchResult;
  nested?: boolean;
  onSelect: () => void;
  onExport: () => void;
  onDelete: () => void;
  onMove?: () => void;
  moveTarget?: AppMode;
  isRunning?: boolean;
}) {
  const moveLabel = moveTarget === 'build' ? '移到 Build' : moveTarget === 'chat' ? '移到 Chat' : '';
  const matches = searchResult?.matches ?? [];
  return (
    <div
      role="button"
      tabIndex={0}
      onClick={onSelect}
      onKeyDown={(event) => event.key === 'Enter' && onSelect()}
      className={cn(
        'group flex min-h-11 cursor-pointer items-center gap-2 rounded-lg px-2.5 text-left transition-colors md:min-h-0',
        matches.length ? 'py-2 md:min-h-[34px] md:py-1.5' : 'md:h-[34px]',
        nested && 'ml-6',
        active
          ? 'bg-white/[0.075] text-foreground'
          : 'text-foreground-muted hover:bg-white/[0.04] hover:text-foreground',
      )}
    >
      <div className="min-w-0 flex-1">
        <div className="truncate text-[13.5px] leading-5">{conversation.title}</div>
        {matches.length > 0 && (
          <div className="mt-1 space-y-0.5">
            {matches.slice(0, 2).map((match) => (
              <div key={match.message_id} className="text-[11px] leading-tight text-foreground-subtle">
                <HighlightSnippet snippet={match.snippet} ranges={match.highlight_ranges} />
              </div>
            ))}
          </div>
        )}
      </div>
      <div className={cn('shrink-0 items-center gap-0.5', active ? 'flex' : 'hidden md:flex')}>
        {isRunning && (
          <span className="grid h-7 w-7 place-items-center" title="运行中 · 后台继续">
            <Loader2 className="h-3.5 w-3.5 animate-spin text-primary" />
          </span>
        )}
        {onMove && moveTarget && (
          <span className="hidden md:block">
            <SidebarIconButton title={moveLabel} onClick={(event) => { event.stopPropagation(); onMove(); }}>
              {moveTarget === 'build' ? <Hammer className="h-3.5 w-3.5" /> : <MessageSquare className="h-3.5 w-3.5" />}
            </SidebarIconButton>
          </span>
        )}
        <SidebarIconButton title="导出" onClick={(event) => { event.stopPropagation(); onExport(); }}>
          <Download className="h-3.5 w-3.5" />
        </SidebarIconButton>
        <SidebarIconButton title="删除" danger onClick={(event) => { event.stopPropagation(); onDelete(); }}>
          <Trash2 className="h-3.5 w-3.5" />
        </SidebarIconButton>
      </div>
    </div>
  );
}

function ExportModal({
  conversation,
  onClose,
}: {
  conversation: Conversation;
  onClose: () => void;
}) {
  const [options, setOptions] = useState<ExportConversationOptions>(() => defaultExportOptions(conversation.title));
  const [exporting, setExporting] = useState(false);
  const [error, setError] = useState('');

  const setOption = <K extends keyof ExportConversationOptions>(key: K, value: ExportConversationOptions[K]) => {
    setOptions((current) => ({ ...current, [key]: value }));
  };

  const checkbox = (key: keyof ExportConversationOptions, label: string, note?: string) => (
    <label className="flex items-start gap-2 rounded-lg px-2 py-1.5 text-[12px] text-foreground-muted transition-colors hover:bg-white/[0.045] hover:text-foreground">
      <input
        type="checkbox"
        checked={Boolean(options[key])}
        onChange={(event) => setOption(key as any, event.target.checked as any)}
        className="mt-0.5 rounded border-white/15 bg-[#151515]"
      />
      <span className="min-w-0">
        <span className="block text-foreground">{label}</span>
        {note && <span className="block text-[11px] text-foreground-subtle">{note}</span>}
      </span>
    </label>
  );

  const saveBlob = async () => {
    setError('');
    setExporting(true);
    try {
      const { blob, filename } = await exportConversation(conversation.id, options);
      if ('showSaveFilePicker' in window) {
        try {
          const handle = await (window as any).showSaveFilePicker({
            suggestedName: filename,
            types: [
              {
                description: 'Conversation export',
                accept: {
                  [options.format === 'html' ? 'text/html' : options.format === 'txt' ? 'text/plain' : 'text/markdown']:
                    [`.${options.format}`],
                },
              },
            ],
          });
          const writer = await handle.createWritable();
          await writer.write(blob);
          await writer.close();
          onClose();
          return;
        } catch (saveError: any) {
          if (saveError?.name === 'AbortError') return;
          throw saveError;
        }
      }
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = filename;
      anchor.click();
      URL.revokeObjectURL(url);
      onClose();
    } catch (exportError: any) {
      setError(exportError?.message || String(exportError));
    } finally {
      setExporting(false);
    }
  };

  if (typeof document === 'undefined') return null;

  return createPortal(
    <>
      <div className="fixed inset-0 z-[90] bg-black/55 backdrop-blur-sm" onClick={onClose} />
      <div className="fixed inset-0 z-[91] grid place-items-center p-3 sm:p-4" onClick={onClose}>
        <div
          className="flex max-h-[calc(100dvh-24px)] w-[min(720px,calc(100vw-24px))] min-w-0 flex-col overflow-hidden rounded-xl border border-white/[0.12] bg-surface shadow-[0_24px_80px_rgba(0,0,0,0.55)]"
          onClick={(event) => event.stopPropagation()}
        >
          <div className="shrink-0 border-b border-white/10 px-5 py-4">
            <div className="flex items-start justify-between gap-4">
              <div className="min-w-0">
                <div className="text-sm font-semibold text-foreground">导出会话模板</div>
                <div className="mt-1 truncate text-xs text-foreground-subtle">{conversation.title}</div>
              </div>
              <button className="rounded p-1 text-foreground-muted hover:bg-white/10 hover:text-foreground" onClick={onClose}>
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>
          <div className="grid min-h-0 flex-1 gap-4 overflow-y-auto p-4 sm:p-5 md:grid-cols-[220px_minmax(0,1fr)]">
            <div className="space-y-3">
              <div>
                <div className="mb-1 text-[11px] font-medium text-foreground-subtle">格式</div>
                <div className="grid grid-cols-3 gap-1 rounded-md bg-black/20 p-1">
                  {(['html', 'md', 'txt'] as const).map((format) => (
                    <button
                      key={format}
                      type="button"
                      onClick={() => setOption('format', format)}
                      className={cn(
                        'rounded px-2 py-1.5 text-xs font-medium transition-colors',
                        options.format === format ? 'bg-primary/15 text-primary' : 'text-foreground-muted hover:text-foreground',
                      )}
                    >
                      {format.toUpperCase()}
                    </button>
                  ))}
                </div>
              </div>
              <div>
                <label className="mb-1 block text-[11px] font-medium text-foreground-subtle">模板标题</label>
                <input
                  value={options.customTitle || ''}
                  onChange={(event) => setOption('customTitle', event.target.value)}
                  className="w-full rounded-md border border-white/10 bg-black/20 px-3 py-2 text-sm text-foreground outline-none transition-colors focus:border-white/20"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] font-medium text-foreground-subtle">模型名称</label>
                <select
                  value={options.modelNameMode}
                  onChange={(event) => setOption('modelNameMode', event.target.value as ExportConversationOptions['modelNameMode'])}
                  className="w-full rounded-md border border-white/10 bg-black/20 px-3 py-2 text-sm text-foreground outline-none"
                >
                  <option value="generic">通用名称</option>
                  <option value="actual">真实模型</option>
                  <option value="custom">自定义</option>
                  <option value="hidden">隐藏</option>
                </select>
              </div>
              {options.modelNameMode === 'custom' && (
                <input
                  value={options.customModelName || ''}
                  onChange={(event) => setOption('customModelName', event.target.value)}
                  placeholder="例如：研究助手"
                  className="w-full rounded-md border border-white/10 bg-black/20 px-3 py-2 text-sm text-foreground outline-none"
                />
              )}
            </div>
            <div className="space-y-3">
              <div className="grid gap-1 sm:grid-cols-2">
                {checkbox('anonymize', '匿名化个人信息', '隐藏本地路径、UUID、邮箱、密钥样式文本')}
                {checkbox('includeBasicInfo', '基础信息')}
                {checkbox('includeWorkspace', 'Workspace 信息')}
                {checkbox('includeModelName', '模型名称')}
                {checkbox('includeUserMessages', '用户消息')}
                {checkbox('includeAssistantMessages', '助手消息')}
                {checkbox('includeFinalText', '最终回复文本')}
                {checkbox('includeThinking', 'Thinking 标签')}
                {checkbox('includeExecution', '处理回合')}
                {checkbox('includeToolCalls', 'Tool 标签')}
                {checkbox('includeToolPayload', 'Tool 参数', '默认关闭，避免外泄路径和敏感输入')}
                {checkbox('includeToolResult', 'Tool 结果')}
                {checkbox('includeToolErrors', 'Tool 错误')}
                {checkbox('includeAttachments', '附件列表')}
                {checkbox('includeSystemEvents', '系统/工作流事件')}
              </div>
              {error && <div className="rounded-md border border-error/30 bg-error/10 px-3 py-2 text-xs text-error">{error}</div>}
            </div>
          </div>
          <div className="flex shrink-0 flex-col gap-3 border-t border-white/10 px-5 py-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="min-w-0 text-[11px] text-foreground-subtle">默认使用 HTML 精美模板，适合外发；Markdown 适合归档。</div>
            <button
              type="button"
              onClick={saveBlob}
              disabled={exporting}
              className="inline-flex items-center gap-2 rounded-md bg-primary px-4 py-2 text-sm font-semibold text-[#241708] transition-colors hover:bg-primary-hover disabled:opacity-60"
            >
              <Download className="h-4 w-4" />
              {exporting ? '导出中' : '导出'}
            </button>
          </div>
        </div>
      </div>
    </>,
    document.body,
  );
}

type ConversationManagerScope = 'all' | AppMode;

function ConversationManagerModal({
  initialScope,
  initialQuery = '',
  onClose,
  onExport,
}: {
  initialScope: AppMode;
  /** Seed the search box (e.g. carried over from the sidebar quick-search on Enter). */
  initialQuery?: string;
  onClose: () => void;
  onExport: (conversationId: string) => void;
}) {
  const {
    conversations,
    currentConversationId,
    selectConversation,
    deleteConversations,
    renameConversation,
    moveConversationMode,
  } = useChatStore();
  const [scope, setScope] = useState<ConversationManagerScope>(initialScope);
  const [query, setQuery] = useState(initialQuery);
  const [rows, setRows] = useState<Conversation[]>([]);
  const [matches, setMatches] = useState<Record<string, ConversationSearchResult>>({});
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const searchTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const scopeMode = scope === 'all' ? undefined : scope;
  const selectedIds = Array.from(selected);
  const visibleIds = rows.map((row) => row.id);
  const allVisibleSelected = visibleIds.length > 0 && visibleIds.every((id) => selected.has(id));

  useEffect(() => {
    if (searchTimerRef.current) clearTimeout(searchTimerRef.current);
    setLoading(true);
    searchTimerRef.current = setTimeout(async () => {
      const raw = query.trim();
      const effectiveQuery = raw || '*';
      const glob = !raw || /[*?]/.test(raw);
      try {
        const data = await searchConversations(effectiveQuery, scopeMode, { glob, limit: 120 });
        const byId: Record<string, ConversationSearchResult> = {};
        const mapped = data.results.map((result) => {
          byId[result.conversation_id] = result;
          const local = conversations.find((conversation) => conversation.id === result.conversation_id);
          if (local) {
            return {
              ...local,
              title: result.title || local.title,
              updatedAt: Date.parse(result.updated_at) || local.updatedAt,
              messageCount: result.message_count ?? local.messageCount,
              mode: normalizeChatMode(result.mode ?? local.mode),
            };
          }
          return {
            id: result.conversation_id,
            title: result.title,
            messages: [],
            model: '',
            createdAt: Date.parse(result.updated_at) || Date.now(),
            updatedAt: Date.parse(result.updated_at) || Date.now(),
            messageCount: result.message_count ?? result.matches.length,
            mode: normalizeChatMode(result.mode ?? scopeMode),
            metadata: {},
          } satisfies Conversation;
        });
        setMatches(byId);
        setRows(mapped);
        setSelected((current) => new Set(Array.from(current).filter((id) => mapped.some((row) => row.id === id))));
      } catch {
        const fallback = conversations
          .filter((conversation) => !scopeMode || normalizeChatMode(conversation.mode) === scopeMode)
          .sort((a, b) => b.updatedAt - a.updatedAt)
          .slice(0, 120);
        setMatches({});
        setRows(fallback);
      } finally {
        setLoading(false);
      }
    }, 140);
    return () => {
      if (searchTimerRef.current) clearTimeout(searchTimerRef.current);
    };
  }, [conversations, query, scopeMode]);

  const toggleSelected = (id: string) => {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const toggleAllVisible = () => {
    setSelected((current) => {
      const next = new Set(current);
      if (allVisibleSelected) visibleIds.forEach((id) => next.delete(id));
      else visibleIds.forEach((id) => next.add(id));
      return next;
    });
  };

  const openConversation = (conversation: Conversation) => {
    if (!conversations.some((item) => item.id === conversation.id)) {
      useChatStore.setState((state) => ({
        conversations: [conversation, ...state.conversations.filter((item) => item.id !== conversation.id)],
      }));
    }
    void selectConversation(conversation.id);
    onClose();
  };

  const renameOne = async () => {
    if (selectedIds.length !== 1) return;
    const target = rows.find((row) => row.id === selectedIds[0]);
    const nextTitle = window.prompt('编辑会话标题', target?.title || '');
    if (!nextTitle?.trim()) return;
    setBusy(true);
    try {
      await renameConversation(selectedIds[0], nextTitle.trim());
      setRows((current) =>
        current.map((row) => (row.id === selectedIds[0] ? { ...row, title: nextTitle.trim(), updatedAt: Date.now() } : row)),
      );
    } finally {
      setBusy(false);
    }
  };

  const deleteSelected = async () => {
    if (selectedIds.length === 0) return;
    if (!window.confirm(`删除选中的 ${selectedIds.length} 个会话？此操作不可撤销。`)) return;
    setBusy(true);
    try {
      await deleteConversations(selectedIds);
      setRows((current) => current.filter((row) => !selected.has(row.id)));
      setSelected(new Set());
    } finally {
      setBusy(false);
    }
  };

  const moveSelected = async (mode: AppMode) => {
    if (selectedIds.length === 0) return;
    setBusy(true);
    try {
      for (const id of selectedIds) {
        await moveConversationMode(id, mode);
      }
      if (scope !== 'all' && scope !== mode) {
        setRows((current) => current.filter((row) => !selected.has(row.id)));
      } else {
        setRows((current) => current.map((row) => (selected.has(row.id) ? { ...row, mode } : row)));
      }
      setSelected(new Set());
    } finally {
      setBusy(false);
    }
  };

  const scopeItems: Array<{ id: ConversationManagerScope; label: string }> = [
    { id: 'all', label: '全部' },
    { id: 'chat', label: 'Chat' },
    { id: 'build', label: 'Build' },
    { id: 'design', label: 'Design' },
  ];

  return createPortal(
    <>
      <div className="fixed inset-0 z-[92] bg-black/60 backdrop-blur-sm" onClick={onClose} />
      <div className="fixed inset-0 z-[93] flex items-center justify-center p-3 sm:p-5" onClick={onClose}>
        <div
          className="flex h-[min(820px,calc(100dvh-40px))] w-[min(1180px,calc(100vw-32px))] flex-col overflow-hidden rounded-2xl border border-white/[0.12] bg-surface shadow-[0_28px_90px_rgba(0,0,0,0.65)]"
          onClick={(event) => event.stopPropagation()}
        >
          <div className="flex shrink-0 items-center gap-3 border-b border-white/[0.08] px-5 py-4">
            <span className="h-2.5 w-2.5 shrink-0 rotate-45 rounded-[2px] bg-primary" />
            <div className="min-w-0 flex-1">
              <div className="text-[15px] font-semibold text-foreground">历史管理器</div>
              <div className="mt-0.5 text-xs text-foreground-subtle">搜索标题和对话正文，支持 * 和 ? glob；可多选后批量编辑。</div>
            </div>
            <span className="hidden shrink-0 font-mono text-[11px] text-foreground-subtle sm:inline">
              共 {rows.length} 项{selectedIds.length > 0 ? ` · 已选 ${selectedIds.length}` : ''}
            </span>
            <button className="rounded p-1.5 text-foreground-muted hover:bg-white/[0.08] hover:text-foreground" onClick={onClose}>
              <X className="h-5 w-5" />
            </button>
          </div>

          {/* Scope tabs */}
          <div className="flex shrink-0 gap-5 border-b border-white/[0.08] px-5">
            {scopeItems.map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => {
                  setScope(item.id);
                  setSelected(new Set());
                }}
                className={cn(
                  '-mb-px border-b-2 py-2.5 text-[12.5px] transition-colors',
                  scope === item.id
                    ? 'border-primary font-semibold text-foreground'
                    : 'border-transparent text-foreground-subtle hover:text-foreground-muted',
                )}
              >
                {item.label}
              </button>
            ))}
          </div>

          <div className="flex shrink-0 items-center gap-2.5 border-b border-white/[0.06] px-5 py-3.5">
            <span className="font-mono text-[11px] text-foreground-subtle">glob</span>
            <div className="relative min-w-0 flex-1">
              <Search className="absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-foreground-subtle" />
              <input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="按名称匹配，支持通配符 * ?"
                className="h-9 w-full rounded-lg border border-white/[0.10] bg-white/[0.05] pl-9 pr-3 font-mono text-[12.5px] text-foreground outline-none placeholder:text-foreground-subtle placeholder:font-sans focus:border-primary/50"
                autoFocus
              />
            </div>
          </div>

          <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-white/[0.06] px-5 py-2.5">
            <button
              type="button"
              onClick={toggleAllVisible}
              className="rounded-md border border-white/[0.10] px-3 py-1.5 text-xs text-foreground-muted hover:border-primary/40 hover:text-foreground"
            >
              {allVisibleSelected ? '取消全选' : '选择当前结果'}
            </button>
            <button
              type="button"
              disabled={selectedIds.length !== 1 || busy}
              onClick={() => void renameOne()}
              className="rounded-md border border-white/[0.10] px-3 py-1.5 text-xs text-foreground-muted hover:border-primary/40 hover:text-foreground disabled:opacity-40"
            >
              编辑标题
            </button>
            <button
              type="button"
              disabled={selectedIds.length === 0 || busy}
              onClick={() => void moveSelected('chat')}
              className="rounded-md border border-white/[0.10] px-3 py-1.5 text-xs text-foreground-muted hover:border-primary/40 hover:text-foreground disabled:opacity-40"
            >
              移到 Chat
            </button>
            <button
              type="button"
              disabled={selectedIds.length === 0 || busy}
              onClick={() => void moveSelected('build')}
              className="rounded-md border border-white/[0.10] px-3 py-1.5 text-xs text-foreground-muted hover:border-primary/40 hover:text-foreground disabled:opacity-40"
            >
              移到 Build
            </button>
            <button
              type="button"
              disabled={selectedIds.length === 0 || busy}
              onClick={() => void deleteSelected()}
              className="rounded-md border border-error/35 px-3 py-1.5 text-xs text-error hover:bg-error/10 disabled:opacity-40"
            >
              删除
            </button>
            <div className="ml-auto text-xs text-foreground-subtle">
              {loading ? '搜索中...' : `${rows.length} 条结果`}
              {selectedIds.length > 0 ? ` · 已选 ${selectedIds.length}` : ''}
            </div>
          </div>

          <div className="min-h-0 flex-1 overflow-y-auto px-5 py-3">
            <div className="mx-auto max-w-4xl space-y-1">
              {rows.map((conversation) => {
                const result = matches[conversation.id];
                const checked = selected.has(conversation.id);
                const active = currentConversationId === conversation.id;
                return (
                  <div
                    key={conversation.id}
                    className={cn(
                      'group grid grid-cols-[28px_minmax(0,1fr)_auto] gap-3 rounded-md px-3 py-3 transition-colors',
                      active ? 'bg-primary/[0.07]' : 'hover:bg-white/[0.03]',
                    )}
                  >
                    <button
                      type="button"
                      onClick={() => toggleSelected(conversation.id)}
                      className={cn(
                        'mt-0.5 grid h-5 w-5 place-items-center rounded-full border text-[10px]',
                        checked ? 'border-primary/60 text-primary' : 'border-white/[0.20] text-foreground',
                      )}
                      aria-label="选择会话"
                    >
                      {checked ? '✓' : ''}
                    </button>
                    <button type="button" onClick={() => openConversation(conversation)} className="min-w-0 text-left">
                      <div className="flex min-w-0 items-center gap-2">
                        <span className={cn('truncate text-sm', checked ? 'font-medium text-foreground' : 'text-foreground-muted')}>
                          {conversation.title}
                        </span>
                      </div>
                      <div className="mt-1 font-mono text-[10.5px] text-foreground-subtle">
                        {normalizeChatMode(conversation.mode)} · {formatTime(conversation.updatedAt)} · {conversation.messageCount} 条消息
                      </div>
                      {result?.matches.length ? (
                        <div className="mt-2 space-y-1">
                          {result.matches.slice(0, 2).map((match) => (
                            <div key={match.message_id} className="line-clamp-2 text-xs leading-relaxed text-foreground-muted">
                              <HighlightSnippet snippet={match.snippet} ranges={match.highlight_ranges as [number, number][]} />
                            </div>
                          ))}
                        </div>
                      ) : null}
                    </button>
                    <div className="flex items-start gap-1 opacity-0 transition-opacity group-hover:opacity-100">
                      <button
                        type="button"
                        title="导出"
                        onClick={() => onExport(conversation.id)}
                        className="rounded p-1.5 text-foreground-subtle hover:bg-white/[0.08] hover:text-foreground"
                      >
                        <Download className="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        title="重命名"
                        onClick={async () => {
                          const nextTitle = window.prompt('编辑会话标题', conversation.title);
                          if (!nextTitle?.trim()) return;
                          setBusy(true);
                          try {
                            await renameConversation(conversation.id, nextTitle.trim());
                            setRows((current) =>
                              current.map((row) =>
                                row.id === conversation.id
                                  ? { ...row, title: nextTitle.trim(), updatedAt: Date.now() }
                                  : row,
                              ),
                            );
                          } finally {
                            setBusy(false);
                          }
                        }}
                        className="rounded p-1.5 text-foreground-subtle hover:bg-white/[0.08] hover:text-foreground"
                      >
                        <Pencil className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                );
              })}
              {!loading && rows.length === 0 && (
                <div className="flex flex-col items-center gap-2.5 rounded-md border border-white/[0.08] bg-white/[0.02] px-4 py-12 text-center">
                  <span className="grid h-9 w-9 place-items-center rounded-lg border border-dashed border-white/20 text-foreground-subtle">
                    <Search className="h-4 w-4" />
                  </span>
                  <div className="text-[12.5px] text-foreground-muted">没有匹配「{query || '*'}」的会话</div>
                  <div className="text-[11px] text-foreground-subtle">换一个更宽泛的通配符，或清空搜索查看全部</div>
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </>,
    document.body,
  );
}

function CreateProjectModal({
  onClose,
  onCreate,
}: {
  onClose: () => void;
  onCreate: (input: { name: string; directoryPath?: string }) => Promise<void>;
}) {
  const [name, setName] = useState('');
  const [directoryPath, setDirectoryPath] = useState('');
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState('');

  const chooseDirectory = async () => {
    setError('');
    try {
      if ('showDirectoryPicker' in window) {
        const handle = await (window as any).showDirectoryPicker({ mode: 'readwrite' });
        setDirectoryPath(handle.name || '');
        if (!name.trim()) setName(handle.name || '新项目');
        return;
      }
      setError('当前浏览器不暴露原生目录选择器，请手动输入本地目录路径。');
    } catch (err: any) {
      if (err?.name !== 'AbortError') setError(err?.message || String(err));
    }
  };

  const submit = async () => {
    const projectName = name.trim() || directoryPath.split(/[\\/]/).filter(Boolean).pop() || '新项目';
    setCreating(true);
    setError('');
    try {
      await onCreate({ name: projectName, directoryPath: directoryPath.trim() || undefined });
      onClose();
    } catch (err: any) {
      setError(err?.message || String(err));
    } finally {
      setCreating(false);
    }
  };

  return (
    <>
      <div className="fixed inset-0 z-50 bg-black/55 backdrop-blur-sm" onClick={onClose} />
      <div className="fixed inset-0 z-50 flex items-center justify-center p-4" onClick={onClose}>
        <div
          className="w-full max-w-lg overflow-hidden rounded-xl border border-white/[0.12] bg-surface shadow-[0_24px_80px_rgba(0,0,0,0.55)]"
          onClick={(event) => event.stopPropagation()}
        >
          <div className="border-b border-white/10 px-5 py-4">
            <div className="flex items-center justify-between">
              <div>
                <div className="text-sm font-semibold text-foreground">创建项目 Workspace</div>
                <div className="mt-1 text-xs text-foreground-subtle">选择目录后会创建项目 workspace，并自动新建第一条会话。</div>
              </div>
              <button className="rounded p-1 text-foreground-muted hover:bg-white/10 hover:text-foreground" onClick={onClose}>
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>
          <div className="space-y-4 p-5">
            <div>
              <label className="mb-1 block text-[11px] font-medium text-foreground-subtle">项目名称</label>
              <input
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder="例如 VonishAgent"
                className="w-full rounded-md border border-white/10 bg-black/20 px-3 py-2 text-sm text-foreground outline-none transition-colors focus:border-white/20"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] font-medium text-foreground-subtle">本地目录</label>
              <div className="flex gap-2">
                <input
                  value={directoryPath}
                  onChange={(event) => setDirectoryPath(event.target.value)}
                  placeholder="F:\\Projects\\YourProject"
                  className="min-w-0 flex-1 rounded-md border border-white/10 bg-black/20 px-3 py-2 text-sm text-foreground outline-none transition-colors focus:border-white/20"
                />
                <button
                  type="button"
                  onClick={chooseDirectory}
                  className="inline-flex items-center gap-1.5 rounded-md border border-white/10 px-3 py-2 text-sm text-foreground-muted transition-colors hover:border-primary/40 hover:text-primary"
                >
                  <Folder className="h-4 w-4" />
                  选择
                </button>
              </div>
              <div className="mt-1 text-[11px] text-foreground-subtle">
                浏览器无法读取完整路径时，可手动填入；后端会创建内部 workspace 并记录该目录。
              </div>
            </div>
            {error && <div className="rounded-md border border-error/30 bg-error/10 px-3 py-2 text-xs text-error">{error}</div>}
          </div>
          <div className="flex items-center justify-end gap-2 border-t border-white/10 px-5 py-3">
            <button className="rounded-md px-3 py-2 text-sm text-foreground-muted hover:bg-white/[0.06]" onClick={onClose}>
              取消
            </button>
            <button
              className="inline-flex items-center gap-2 rounded-md bg-primary px-4 py-2 text-sm font-semibold text-[#241708] hover:bg-primary-hover disabled:opacity-60"
              onClick={submit}
              disabled={creating}
            >
              <FolderPlus className="h-4 w-4" />
              {creating ? '创建中' : '创建项目'}
            </button>
          </div>
        </div>
      </div>
    </>
  );
}

export function Sidebar({ className }: SidebarProps) {
  const {
    activeMode,
    setActiveMode,
    sidebarOpen,
    sidebarWidth,
    setSidebarWidth,
    toggleSidebar,
    sidebarHoverOpen,
    setSidebarHoverOpen,
    isMobile,
    mobileSidebarOpen,
    setMobileSidebarOpen,
  } = useUIStore();
  const {
    conversations,
    currentConversationId,
    conversationRuntimes,
    selectConversation,
    deleteConversation,
    createConversation,
    moveConversationMode,
    clearMessages,
    createProject,
    renameProject,
    deleteProject,
    clearAll,
  } = useChatStore();
  const loadWorkspaceList = useWorkspaceStore((state) => state.loadWorkspaceList);
  const setDraftWorkspaceId = useSessionDraftStore((state) => state.setWorkspaceId);
  // Design pages — the SAME live source as the workspace toolbar dropdown.
  // The 项目 section below only renders in design mode (see markup).
  const designPages = useDesignStore((state) => state.pages);
  const designActivePageId = useDesignStore((state) => state.activePageId);
  const addDesignPage = useDesignStore((state) => state.addPage);
  const duplicateDesignPage = useDesignStore((state) => state.duplicatePage);
  const selectDesignPage = useDesignStore((state) => state.selectPage);
  const { t } = useI18n();
  // Quick-search box is a LAUNCHER only: Enter opens the full history manager
  // seeded with the query (the old inline result list is gone).
  const [searchQuery, setSearchQuery] = useState('');
  const [projectsExpanded, setProjectsExpanded] = useState(true);
  const [conversationsExpanded, setConversationsExpanded] = useState(true);
  const [expandedProjects, setExpandedProjects] = useState<Set<string>>(() => new Set());
  const [createProjectOpen, setCreateProjectOpen] = useState(false);
  const [managerOpen, setManagerOpen] = useState(false);
  const [exportConversationId, setExportConversationId] = useState<string | null>(null);
  const [renameProjectId, setRenameProjectId] = useState<string | null>(null);
  const [renameProjectText, setRenameProjectText] = useState('');
  const hoverTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const searchTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const dragRef = useRef<{ startX: number; startWidth: number } | null>(null);

  useEffect(() => {
    void loadWorkspaceList();
  }, [loadWorkspaceList]);

  // Conversations belonging to the currently active mode. Legacy 'work' / 'code'
  // rows normalize to 'build', so migrated conversations still list under Build.
  const modeConversations = useMemo(
    () => conversations.filter((conversation) => normalizeChatMode(conversation.mode) === activeMode),
    [conversations, activeMode],
  );

  const projectGroups = useMemo(() => {
    return modeConversations
      .reduce<Array<{ id: string; name: string; workspaceId: string; conversations: Conversation[] }>>((items, conversation) => {
        const projectId = String(conversation.metadata?.project_id ?? '');
        if (!projectId) return items;
        let group = items.find((item) => item.id === projectId);
        if (!group) {
          group = {
            id: projectId,
            name: String(conversation.metadata?.project_name ?? projectId),
            workspaceId: String(conversation.metadata?.workspace_id ?? projectId),
            conversations: [],
          };
          items.push(group);
        }
        group.conversations.push(conversation);
        return items;
      }, [])
      .sort((a, b) => Math.max(...b.conversations.map((c) => c.updatedAt)) - Math.max(...a.conversations.map((c) => c.updatedAt)));
  }, [modeConversations]);

  const looseConversations =
    activeMode === 'chat'
      ? modeConversations
      : modeConversations.filter((conversation) => !conversation.metadata?.project_id);
  const exportTarget = exportConversationId ? conversations.find((conversation) => conversation.id === exportConversationId) : undefined;
  const copy = modeCopy[activeMode];
  const showProjects = activeMode !== 'chat';
  const closeMobileSidebar = () => {
    if (isMobile) setMobileSidebarOpen(false);
  };
  const openWorkbenchTab = (tab: 'workspace' | 'settings') => {
    useWorkbenchStore.getState().openSpecialTab(tab);
    closeMobileSidebar();
  };

  const handleMouseDown = useCallback(
    (event: React.MouseEvent) => {
      dragRef.current = { startX: event.clientX, startWidth: sidebarWidth };
      document.body.style.cursor = 'col-resize';
      document.body.style.userSelect = 'none';
      const move = (moveEvent: MouseEvent) => {
        if (!dragRef.current) return;
        setSidebarWidth(dragRef.current.startWidth + moveEvent.clientX - dragRef.current.startX);
      };
      const up = () => {
        dragRef.current = null;
        document.body.style.cursor = '';
        document.body.style.userSelect = '';
        document.removeEventListener('mousemove', move);
        document.removeEventListener('mouseup', up);
      };
      document.addEventListener('mousemove', move);
      document.addEventListener('mouseup', up);
    },
    [setSidebarWidth, sidebarWidth],
  );

  const handleMouseEnter = useCallback(() => {
    if (!sidebarOpen && !isMobile) {
      if (hoverTimeoutRef.current) clearTimeout(hoverTimeoutRef.current);
      setSidebarHoverOpen(true);
    }
  }, [isMobile, setSidebarHoverOpen, sidebarOpen]);

  const handleMouseLeave = useCallback(() => {
    if (!sidebarOpen && !isMobile) {
      hoverTimeoutRef.current = setTimeout(() => setSidebarHoverOpen(false), 260);
    }
  }, [isMobile, setSidebarHoverOpen, sidebarOpen]);

  useEffect(() => () => {
    if (hoverTimeoutRef.current) clearTimeout(hoverTimeoutRef.current);
  }, []);

  const toggleProject = (projectId: string) => {
    setExpandedProjects((current) => {
      const next = new Set(current);
      if (next.has(projectId)) next.delete(projectId);
      else next.add(projectId);
      return next;
    });
  };

  const selectProjectConversation = (conversation: Conversation) => {
    setDraftWorkspaceId(String(conversation.metadata?.project_id || conversation.metadata?.workspace_id || ''));
    void selectConversation(conversation.id);
    setSearchQuery('');
    closeMobileSidebar();
  };

  const createProjectAndExpand = async (input: { name: string; directoryPath?: string }) => {
    const projectId = await createProject(input);
    setProjectsExpanded(true);
    setExpandedProjects((current) => new Set(current).add(projectId));
  };

  const switchMode = (mode: AppMode) => {
    setActiveMode(mode);
    setSearchQuery('');
    // Land on the most recent conversation of the target mode, if any.
    // (Design typically has none, which simply clears the selection.)
    const latest = latestConversationForMode(conversations, mode);
    if (latest) {
      setDraftWorkspaceId(
        mode === 'chat'
          ? null
          : String(latest.metadata?.project_id || latest.metadata?.workspace_id || '') || null,
      );
      void selectConversation(latest.id);
    } else {
      setDraftWorkspaceId(null);
      clearMessages();
    }
    closeMobileSidebar();
  };

  const promptClearAll = () => {
    const token = 'CLEAR_ALL_CONVERSATIONS';
    const typed = window.prompt(
      activeMode === 'chat'
        ? `清空所有会话？此操作不可撤销。\n请输入 ${token} 确认。`
        : `清空所有项目、会话和工作目录？此操作不可撤销。\n请输入 ${token} 确认。`,
    );
    if (typed === token) void clearAll(token);
  };

  const sidebarBody = (
    <div className="va-mobile-scroll flex h-full min-h-0 flex-col px-3 pb-3 pt-2">
      <div className="mb-2 flex h-10 items-center justify-between px-1">
        <div className="flex min-w-0 items-center gap-2 px-1.5">
          <span className="h-2.5 w-2.5 shrink-0 rotate-45 rounded-[2px] bg-primary" />
          <span className="truncate text-[15px] font-semibold tracking-[-0.01em] text-foreground">Vonish</span>
        </div>
        <Tooltip content="收起">
          <button
            type="button"
            onClick={() => (isMobile ? setMobileSidebarOpen(false) : toggleSidebar())}
            className="grid h-10 w-10 place-items-center rounded-lg text-foreground-subtle transition-colors hover:bg-white/[0.08] hover:text-foreground md:h-8 md:w-8"
            aria-label={isMobile ? '关闭导航' : undefined}
          >
            <ChevronLeft className="h-3.5 w-3.5" />
          </button>
        </Tooltip>
      </div>

      <button
        type="button"
        onClick={() => {
          setDraftWorkspaceId(null);
          void createConversation();
          closeMobileSidebar();
        }}
        className="flex h-11 flex-none items-center justify-start gap-2.5 rounded-lg px-2.5 text-[13.5px] font-medium text-foreground transition-colors hover:bg-white/[0.06] md:h-9"
      >
        <Plus className="h-3.5 w-3.5" />
        {copy.newLabel}
      </button>

      {/* Three-mode switch */}
      <div className="mt-2 flex flex-none border-b border-white/[0.07] px-1">
        {modeTabs.map((tab) => {
          const on = activeMode === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => switchMode(tab.id)}
              className={cn(
                'relative flex min-h-10 flex-1 items-center justify-center gap-1.5 rounded-md px-2 py-[6px] text-[12.5px] font-medium transition-colors hover:bg-white/[0.035] md:h-9 md:min-h-0',
                on
                  ? tab.id === 'build'
                    ? 'font-semibold text-primary'
                    : 'font-semibold text-foreground'
                  : 'text-foreground-subtle hover:text-foreground',
              )}
            >
              <tab.icon className="h-3.5 w-3.5" />
              {tab.label}
              {on && (
                <span
                  className={cn(
                    'absolute inset-x-3 -bottom-px h-px',
                    tab.id === 'build' ? 'bg-primary' : 'bg-foreground-muted',
                  )}
                />
              )}
            </button>
          );
        })}
      </div>

      {/* Nav list */}
      <div className="mt-1 space-y-0.5">
        <NavRow
          icon={<History className="h-4 w-4" />}
          label="History"
          title="打开历史会话管理"
          onClick={() => setManagerOpen(true)}
        />

        {showProjects && (
          <>
            <div className="group flex h-[34px] items-center rounded-lg pr-1 transition-colors hover:bg-white/[0.055]">
              <button
                type="button"
                onClick={() => setProjectsExpanded((value) => !value)}
                className="flex h-full min-w-0 flex-1 items-center gap-2.5 px-2.5 text-left text-[13px] font-medium text-foreground-muted transition-colors hover:text-foreground"
              >
                <Folder className="h-4 w-4 shrink-0" />
                <span className="min-w-0 flex-1 truncate">{copy.projectTitle}</span>
                <span className="grid h-4 w-4 place-items-center text-foreground-subtle opacity-100 transition-opacity md:opacity-0 md:group-hover:opacity-100">
                  {projectsExpanded ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                </span>
              </button>
              <SidebarIconButton title="新建项目" onClick={() => setCreateProjectOpen(true)}>
                <FolderPlus className="h-3.5 w-3.5" />
              </SidebarIconButton>
            </div>

            {projectsExpanded && projectGroups.length > 0 && (
              <div className="space-y-0.5">
                {projectGroups.map((project) => {
                  const expanded = expandedProjects.has(project.id);
                  return (
                    <div key={project.id}>
                      <div className="group flex h-[34px] items-center gap-1 rounded-lg pl-2.5 pr-1 text-[13px] text-foreground-muted transition-colors hover:bg-white/[0.055] hover:text-foreground">
                        <button className="flex h-full min-w-0 flex-1 items-center gap-2 text-left" onClick={() => toggleProject(project.id)}>
                          <span className="grid h-4 w-4 shrink-0 place-items-center text-foreground-subtle">
                            {expanded ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                          </span>
                          <span className="h-2 w-2 shrink-0 rotate-45 rounded-[1px] bg-primary" />
                          {renameProjectId === project.id ? (
                            <input
                              value={renameProjectText}
                              onChange={(event) => setRenameProjectText(event.target.value)}
                              onClick={(event) => event.stopPropagation()}
                              onKeyDown={(event) => {
                                if (event.key === 'Enter') {
                                  void renameProject(project.id, renameProjectText.trim() || project.name);
                                  setRenameProjectId(null);
                                }
                                if (event.key === 'Escape') setRenameProjectId(null);
                              }}
                              onBlur={() => {
                                void renameProject(project.id, renameProjectText.trim() || project.name);
                                setRenameProjectId(null);
                              }}
                              className="min-w-0 flex-1 rounded-md border border-white/15 bg-black/30 px-1.5 py-0.5 text-xs text-foreground outline-none"
                              autoFocus
                            />
                          ) : (
                            <span className="min-w-0 flex-1 truncate">{project.name}</span>
                          )}
                          <span className="text-[11px] text-foreground-subtle">{project.conversations.length}</span>
                        </button>
                        <SidebarIconButton
                          title="新建项目会话"
                          onClick={(event) => {
                            event.stopPropagation();
                            setDraftWorkspaceId(project.id);
                            void createConversation();
                            setExpandedProjects((current) => new Set(current).add(project.id));
                            closeMobileSidebar();
                          }}
                        >
                          <Plus className="h-3.5 w-3.5" />
                        </SidebarIconButton>
                        <SidebarIconButton
                          title="重命名项目"
                          onClick={(event) => {
                            event.stopPropagation();
                            setRenameProjectId(project.id);
                            setRenameProjectText(project.name);
                          }}
                        >
                          <Pencil className="h-3.5 w-3.5" />
                        </SidebarIconButton>
                        <SidebarIconButton
                          title="删除项目"
                          danger
                          onClick={(event) => {
                            event.stopPropagation();
                            if (window.confirm(`删除项目“${project.name}”及其所有会话和文件？`)) void deleteProject(project.id);
                          }}
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </SidebarIconButton>
                      </div>
                      {expanded && (
                        <div className="space-y-0.5">
                          {project.conversations.map((conversation) => (
                            <ConversationRow
                              key={conversation.id}
                              conversation={conversation}
                              active={currentConversationId === conversation.id}
                              isRunning={Boolean(conversationRuntimes[conversation.id]?.isStreaming)}
                              nested
                              onSelect={() => selectProjectConversation(conversation)}
                              onExport={() => setExportConversationId(conversation.id)}
                              onDelete={() => {
                                if (window.confirm('删除该会话？')) void deleteConversation(conversation.id);
                              }}
                              moveTarget="chat"
                              onMove={() => void moveConversationMode(conversation.id, 'chat')}
                            />
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </>
        )}

        {activeMode !== 'chat' && (
          <NavRow
            icon={<Package className="h-4 w-4" />}
            label="Artifacts"
            title="打开 Workspace 工件面板"
            onClick={() => openWorkbenchTab('workspace')}
          />
        )}
        <NavRow
          icon={<SlidersHorizontal className="h-4 w-4" />}
          label="Customize"
          title="打开设置"
          onClick={() => openWorkbenchTab('settings')}
        />

        <div className="relative !mt-2">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-foreground-subtle" />
          <input
            type="text"
            placeholder={copy.searchPlaceholder || t('chat.search')}
            value={searchQuery}
            onChange={(event) => setSearchQuery(event.target.value)}
            onKeyDown={(event) => {
              // Enter launches the full history-manager search seeded with the query.
              if (event.key === 'Enter') {
                event.preventDefault();
                setManagerOpen(true);
              }
            }}
            className="h-11 w-full rounded-lg bg-white/[0.045] pl-8 pr-2.5 text-[13px] text-foreground outline-none transition-colors placeholder:text-foreground-subtle focus:bg-white/[0.075] md:h-8"
          />
        </div>
      </div>

      {/* Design pages — moved out of the in-workspace project column into the
          app sidebar. Renders only in design mode; the toolbar dropdown and
          this list share one source of truth (useDesignStore). */}
      {activeMode === 'design' && (
        <div className="mt-3 flex-none border-t border-white/[0.07] pt-3">
          {/* header row: 项目 + hover-revealed page actions */}
          <div className="group flex h-7 items-center gap-0.5 px-1.5">
            <span className="min-w-0 flex-1 truncate text-[11.5px] font-medium tracking-normal text-foreground-subtle">
              项目
            </span>
            <SidebarIconButton title="新建页面" onClick={() => { addDesignPage(); }}>
              <Plus className="h-3.5 w-3.5" />
            </SidebarIconButton>
            <SidebarIconButton
              title="复制当前页"
              onClick={() => {
                if (designActivePageId) duplicateDesignPage(designActivePageId);
              }}
            >
              <Copy className="h-3.5 w-3.5" />
            </SidebarIconButton>
            <SidebarIconButton title="链接" onClick={() => {}}>
              <Link2 className="h-3.5 w-3.5" />
            </SidebarIconButton>
            <SidebarIconButton title="更多" onClick={() => {}}>
              <MoreHorizontal className="h-3.5 w-3.5" />
            </SidebarIconButton>
          </div>

          {/* 页面 — live list, active row shares the toolbar dropdown's selection */}
          <div className="mt-1.5">
            <div className="mb-1 px-1.5 text-[11.5px] font-medium tracking-normal text-foreground-subtle">
              页面
            </div>
            <div className="max-h-48 space-y-0.5 overflow-y-auto">
              {designPages.map((page) => (
                <button
                  key={page.id}
                  type="button"
                  onClick={() => {
                    selectDesignPage(page.id);
                    closeMobileSidebar();
                  }}
                  className={cn(
                    'flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-[12.5px] transition-colors',
                    page.id === designActivePageId
                      ? 'bg-primary/10 text-foreground ring-1 ring-primary/25'
                      : 'text-foreground-muted hover:bg-white/[0.04] hover:text-foreground',
                  )}
                >
                  <FileText className="h-3.5 w-3.5 shrink-0" />
                  <span className="truncate">{page.title}</span>
                </button>
              ))}
            </div>
          </div>

          {/* 项目文件 — placeholder until the design-artifact pipeline lands */}
          <div className="mt-3">
            <div className="mb-1 px-1.5 text-[11.5px] font-medium tracking-normal text-foreground-subtle">
              项目文件
            </div>
            <div className="flex items-center gap-2 rounded-lg border border-dashed border-white/20 px-2.5 py-3 text-[12px] text-foreground-subtle">
              <Folder className="h-3.5 w-3.5 shrink-0" />
              <span className="truncate">暂无文件</span>
            </div>
          </div>
        </div>
      )}

      {/* Recents — grouped under a mono section label, matching design's secLabel/convItem atoms */}
      <div className="min-h-0 flex-1 overflow-y-auto pt-3">
        <div className="group flex h-7 items-center gap-1 px-1.5">
          <button
            type="button"
            onClick={() => setConversationsExpanded((value) => !value)}
            className="flex h-7 min-w-0 flex-1 items-center text-left text-[11.5px] font-medium tracking-normal text-foreground-subtle transition-colors hover:text-foreground-muted"
          >
            <span className="truncate">{copy.conversationTitle}</span>
          </button>
          {conversations.length > 0 && (
            <SidebarIconButton title={copy.clearLabel} danger onClick={promptClearAll}>
              <Trash2 className="h-3.5 w-3.5" />
            </SidebarIconButton>
          )}
        </div>
        {conversationsExpanded && (
          <div className="mt-1.5 space-y-1">
            {looseConversations.map((conversation) => (
              <ConversationRow
                key={conversation.id}
                conversation={conversation}
                active={currentConversationId === conversation.id}
                isRunning={Boolean(conversationRuntimes[conversation.id]?.isStreaming)}
                onSelect={() => {
                  void selectConversation(conversation.id);
                  setDraftWorkspaceId(null);
                  closeMobileSidebar();
                }}
                onExport={() => setExportConversationId(conversation.id)}
                onDelete={() => {
                  if (window.confirm('删除该会话？')) void deleteConversation(conversation.id);
                }}
                moveTarget={activeMode === 'build' ? 'chat' : activeMode === 'chat' ? 'build' : undefined}
                onMove={
                  activeMode === 'chat' || activeMode === 'build'
                    ? () => void moveConversationMode(conversation.id, activeMode === 'build' ? 'chat' : 'build')
                    : undefined
                }
              />
            ))}
            {looseConversations.length === 0 && (
              <div className="flex flex-col items-center gap-2.5 px-4 py-9 text-center">
                <span className="grid h-[34px] w-[34px] place-items-center rounded-lg border border-dashed border-white/20 text-base text-foreground-subtle/60">
                  ✦
                </span>
                <span className="text-[12.5px] text-foreground-muted">还没有会话</span>
                <span className="max-w-[180px] text-[11px] leading-relaxed text-foreground-subtle">
                  点击上方「{copy.newLabel}」，把第一件事交给 澈
                </span>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Pinned bottom: Tools entry + account row */}
      <div className="mt-1 shrink-0 space-y-0.5 border-t border-white/[0.07] pt-2">
        <NavRow
          icon={<Wrench className="h-4 w-4" />}
          label="Tools"
          title="工具与集成（设置 → 工具）"
          onClick={() => openWorkbenchTab('settings')}
          trailing={
            <span className="rounded-md bg-primary/15 px-1.5 py-0.5 text-[10px] font-semibold leading-none text-primary">
              New
            </span>
          }
        />
        <AccountMenu />
        <VersionBadge />
      </div>
    </div>
  );

  if (isMobile) {
    return (
      <>
        {mobileSidebarOpen && (
          <>
            <div className="fixed inset-0 z-40 bg-black/60 backdrop-blur-[2px]" onClick={() => setMobileSidebarOpen(false)} />
            <aside className={cn('va-mobile-safe-sidebar va-mobile-sidebar fixed bottom-0 left-0 top-0 z-50 flex w-[min(88vw,340px)] flex-col border-r border-border bg-surface shadow-[20px_0_60px_rgba(0,0,0,0.42)]', className)}>
              {sidebarBody}
            </aside>
            {createProjectOpen && showProjects && <CreateProjectModal onClose={() => setCreateProjectOpen(false)} onCreate={createProjectAndExpand} />}
            {managerOpen && (
              <ConversationManagerModal
                initialScope={activeMode}
                initialQuery={searchQuery.trim()}
                onClose={() => setManagerOpen(false)}
                onExport={(conversationId) => setExportConversationId(conversationId)}
              />
            )}
            {exportTarget && <ExportModal conversation={exportTarget} onClose={() => setExportConversationId(null)} />}
          </>
        )}
      </>
    );
  }

  if (!sidebarOpen) {
    return (
      <div className="relative flex-shrink-0" onMouseEnter={handleMouseEnter} onMouseLeave={handleMouseLeave}>
        <div className={cn('flex h-full w-10 flex-col items-center gap-2 py-3', className)}>
          <button className="rounded-lg p-1.5 text-foreground-muted transition-colors hover:bg-primary/10 hover:text-primary" onClick={toggleSidebar}>
            <ChevronRight className="h-4 w-4" />
          </button>
          <div className="h-px w-5 bg-border" />
          <button className="rounded-lg p-1.5 text-foreground-muted transition-colors hover:bg-primary/10 hover:text-primary" onClick={() => void createConversation()}>
            <MessageSquare className="h-4 w-4" />
          </button>
        </div>
        {sidebarHoverOpen && (
          <div className="absolute left-full top-2 z-40 ml-2 w-[240px] overflow-hidden rounded-xl border border-border bg-surface-elevated shadow-2xl">
            <div className="px-3 py-2 text-xs font-medium text-foreground">最近对话</div>
            <div className="max-h-[360px] space-y-0.5 overflow-y-auto p-2 pt-0">
              {modeConversations.slice(0, 8).map((conversation) => (
                <button
                  key={conversation.id}
                  className="flex h-[34px] w-full items-center gap-2 rounded-lg px-2 text-left text-xs text-foreground-muted hover:bg-surface-hover hover:text-foreground"
                  onClick={() => {
                    void selectConversation(conversation.id);
                    setSidebarHoverOpen(false);
                    toggleSidebar();
                  }}
                >
                  <MessageSquare className="h-3.5 w-3.5 shrink-0" />
                  <span className="truncate">{conversation.title}</span>
                </button>
              ))}
            </div>
          </div>
        )}
      </div>
    );
  }

  return (
    <aside
      className={cn('relative flex flex-shrink-0 flex-col bg-transparent', className)}
      style={{ width: sidebarWidth }}
      onMouseEnter={handleMouseEnter}
      onMouseLeave={handleMouseLeave}
    >
      <div className="absolute bottom-0 right-0 top-0 z-30 w-1.5 cursor-col-resize transition-colors hover:bg-white/[0.08]" onMouseDown={handleMouseDown} />
      {sidebarBody}
      {createProjectOpen && showProjects && <CreateProjectModal onClose={() => setCreateProjectOpen(false)} onCreate={createProjectAndExpand} />}
      {managerOpen && (
        <ConversationManagerModal
          initialScope={activeMode}
          initialQuery={searchQuery.trim()}
          onClose={() => setManagerOpen(false)}
          onExport={(conversationId) => setExportConversationId(conversationId)}
        />
      )}
      {exportTarget && <ExportModal conversation={exportTarget} onClose={() => setExportConversationId(null)} />}
    </aside>
  );
}
