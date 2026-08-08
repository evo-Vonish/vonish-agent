import { useEffect, useRef, useState } from 'react';
import {
  ChevronLeft,
  ChevronRight,
  FilePlus2,
  FolderTree,
  Globe2,
  Loader2,
  MessagesSquare,
  Plus,
  TerminalSquare,
  Upload,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { useWorkbenchStore } from '@/stores/workbenchStore';
import { useChatStore } from '@/stores/chatStore';
import { useWorkspaceStore } from '@/stores/workspaceStore';
import { createWorkspaceItem, uploadWorkspaceFiles } from '@/services/api';
import { useUIStore } from '@/stores/uiStore';

interface LauncherOption {
  key: string;
  label: string;
  hint: string;
  icon: typeof Plus;
}

const OPTIONS: LauncherOption[] = [
  { key: 'chat', label: '侧边会话', hint: '并行的独立 AI 对话', icon: MessagesSquare },
  { key: 'workspace', label: '工作台', hint: '文件树 · Git · 制品', icon: FolderTree },
  { key: 'terminal', label: '终端', hint: 'PowerShell 命令行', icon: TerminalSquare },
  { key: 'browser', label: '浏览器', hint: '在内置运行时打开网址', icon: Globe2 },
  { key: 'file', label: '文件', hint: '新建或从本机打开', icon: FilePlus2 },
];

type Submenu = null | 'browser' | 'file';

/**
 * The Codex-style "新建 +" launcher. Renders as a compact button in the tab
 * strip (`variant="strip"`) and as a large call-to-action in the empty state
 * (`variant="empty"`). Opening any option routes through the workbench store,
 * which also opens the right panel when needed.
 */
export function WorkbenchLauncher({ variant = 'strip' }: { variant?: 'strip' | 'empty' }) {
  const isMobile = useUIStore((s) => s.isMobile);
  const openSpecialTab = useWorkbenchStore((s) => s.openSpecialTab);
  const openTerminalTab = useWorkbenchStore((s) => s.openTerminalTab);
  const openSideChatTab = useWorkbenchStore((s) => s.openSideChatTab);
  const openBrowserUrl = useWorkbenchStore((s) => s.openBrowserUrl);
  const openFile = useWorkbenchStore((s) => s.openFile);
  const currentConversationId = useChatStore((s) => s.currentConversationId);
  const activeWorkspaceId = useWorkspaceStore((s) => s.activeWorkspaceId);

  const [open, setOpen] = useState(variant === 'empty');
  const [submenu, setSubmenu] = useState<Submenu>(null);
  const [urlValue, setUrlValue] = useState('https://');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const rootRef = useRef<HTMLDivElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const workspaceId = activeWorkspaceId ?? currentConversationId ?? null;

  // Close the popover on outside click / Escape (strip variant only — the empty
  // state keeps its menu always visible).
  useEffect(() => {
    if (variant === 'empty' || !open) return;
    const onDown = (event: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        setOpen(false);
        setSubmenu(null);
      }
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setOpen(false);
        setSubmenu(null);
      }
    };
    window.addEventListener('mousedown', onDown);
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('mousedown', onDown);
      window.removeEventListener('keydown', onKey);
    };
  }, [open, variant]);

  const reset = () => {
    setSubmenu(null);
    setUrlValue('https://');
    setError('');
    setBusy(false);
    if (variant === 'strip') setOpen(false);
  };

  const handleOption = (key: string) => {
    setError('');
    if (key === 'chat') {
      void openSideChatTab();
      reset();
    } else if (key === 'workspace') {
      openSpecialTab('workspace');
      reset();
    } else if (key === 'terminal') {
      openTerminalTab(currentConversationId);
      reset();
    } else if (key === 'browser') {
      setSubmenu('browser');
    } else if (key === 'file') {
      setSubmenu('file');
    }
  };

  const submitBrowser = async () => {
    const url = urlValue.trim();
    if (!url || url === 'https://') {
      setError('请输入有效网址。');
      return;
    }
    void openBrowserUrl(url);
    reset();
  };

  const newFile = async () => {
    if (!workspaceId) {
      setError('未选择 Workspace，无法新建文件。');
      return;
    }
    const name = window.prompt('新建文件名（可含子目录，如 notes/todo.md）：');
    const path = name?.trim();
    if (!path) return;
    setBusy(true);
    setError('');
    try {
      await createWorkspaceItem(workspaceId, { path, type: 'file' });
      await openFile(workspaceId, path);
      void useWorkspaceStore.getState().refreshActiveWorkspace();
      reset();
    } catch (err) {
      setError(err instanceof Error ? err.message : '新建文件失败。');
      setBusy(false);
    }
  };

  const onPickFiles = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(event.target.files ?? []);
    event.target.value = '';
    if (files.length === 0) return;
    if (!workspaceId) {
      setError('未选择 Workspace，无法打开文件。');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const result = await uploadWorkspaceFiles(workspaceId, files);
      void useWorkspaceStore.getState().refreshActiveWorkspace();
      const first = result.uploaded[0];
      if (first?.path) await openFile(workspaceId, first.path);
      reset();
    } catch (err) {
      setError(err instanceof Error ? err.message : '打开文件失败。');
      setBusy(false);
    }
  };

  const menu = (
    <div
      className={cn(
        'flex flex-col gap-0.5 rounded-xl border border-white/[0.14] bg-surface p-1.5 shadow-2xl',
        variant === 'strip' ? 'w-60' : 'w-72',
      )}
    >
      {submenu === null && (
        <>
          {OPTIONS.map((opt) => {
            const Icon = opt.icon;
            const expandable = opt.key === 'browser' || opt.key === 'file';
            return (
              <button
                key={opt.key}
                type="button"
                onClick={() => handleOption(opt.key)}
                className="group flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-left transition-colors hover:bg-primary/[0.08]"
              >
                <Icon className="h-[15px] w-[15px] shrink-0 text-foreground-muted group-hover:text-primary" />
                <span className="min-w-0 flex-1">
                  <span className="block text-[12.5px] font-medium text-foreground">{opt.label}</span>
                  <span className="block text-[11px] text-foreground-subtle">{opt.hint}</span>
                </span>
                {expandable && (
                  <ChevronRight className="h-3 w-3 shrink-0 text-foreground-subtle group-hover:text-primary" />
                )}
              </button>
            );
          })}
        </>
      )}

      {submenu === 'browser' && (
        <div className="p-1">
          <button
            type="button"
            onClick={() => { setSubmenu(null); setError(''); }}
            className="mb-2 inline-flex items-center gap-1 text-[11px] text-foreground-subtle transition-colors hover:text-foreground"
          >
            <ChevronLeft className="h-3 w-3" />
            返回
          </button>
          <div className="mb-1.5 font-mono-code text-[10px] tracking-[1.4px] text-foreground-subtle">打开网址</div>
          <div className="flex h-8 items-center gap-1.5 rounded-md border border-white/[0.12] bg-white/[0.05] px-2.5">
            <span className="font-mono-code text-[11px] text-foreground-subtle">https://</span>
            <input
              type="url"
              autoFocus
              value={urlValue.replace(/^https:\/\//, '')}
              onChange={(e) => setUrlValue(`https://${e.target.value}`)}
              onKeyDown={(e) => { if (e.key === 'Enter') void submitBrowser(); }}
              placeholder="粘贴或输入网址"
              className="w-full min-w-0 flex-1 bg-transparent text-[11px] text-foreground outline-none placeholder:text-foreground-subtle"
            />
          </div>
          <button
            type="button"
            onClick={() => void submitBrowser()}
            className="mt-2 flex w-full items-center justify-center gap-1.5 rounded-md bg-primary-muted px-2.5 py-1.5 text-[12px] font-medium text-primary transition-colors hover:bg-accent"
          >
            <Globe2 className="h-3.5 w-3.5" />
            打开页面
          </button>
        </div>
      )}

      {submenu === 'file' && (
        <>
          <button
            type="button"
            onClick={() => { setSubmenu(null); setError(''); }}
            className="mb-1 inline-flex items-center gap-1 px-1.5 py-1 text-[11px] text-foreground-subtle transition-colors hover:text-foreground"
          >
            <ChevronLeft className="h-3 w-3" />
            返回
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => void newFile()}
            className="flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-left transition-colors hover:bg-primary/[0.08] disabled:opacity-50"
          >
            <FilePlus2 className="h-[15px] w-[15px] shrink-0 text-foreground-muted" />
            <span className="min-w-0">
              <span className="block text-[12.5px] font-medium text-foreground">新建文件</span>
              <span className="block text-[11px] text-foreground-subtle">在 Workspace 中创建空文件</span>
            </span>
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => fileInputRef.current?.click()}
            className="flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-left transition-colors hover:bg-primary/[0.08] disabled:opacity-50"
          >
            {busy ? (
              <Loader2 className="h-[15px] w-[15px] shrink-0 animate-spin text-foreground-muted" />
            ) : (
              <Upload className="h-[15px] w-[15px] shrink-0 text-foreground-muted" />
            )}
            <span className="min-w-0">
              <span className="block text-[12.5px] font-medium text-foreground">上传文件</span>
              <span className="block text-[11px] text-foreground-subtle">从本机上传并打开</span>
            </span>
          </button>
        </>
      )}

      {error && <div className="px-2.5 pb-1 pt-1 text-[11px] text-error">{error}</div>}
    </div>
  );

  if (variant === 'empty') {
    return (
      <div ref={rootRef} className="va-workbench-empty relative flex h-full flex-col items-center justify-center overflow-hidden px-6 text-center">
        <span className="inline-block h-4 w-4 rotate-45 rounded-[2px] bg-primary" />
        <div className="mt-[22px] text-[19px] font-semibold text-foreground">Workbench 还是空的</div>
        <div className="mt-2 text-[12.5px] text-foreground-subtle">打开一个界面开始工作 —— 工作台、终端、浏览器，或是一个文件。</div>
        <div className="mt-7">{menu}</div>
        <input ref={fileInputRef} type="file" multiple className="hidden" onChange={onPickFiles} />
      </div>
    );
  }

  return (
    <div ref={rootRef} className="relative flex shrink-0 items-stretch px-1.5">
      <button
        type="button"
        onClick={() => { setOpen((v) => !v); setSubmenu(null); setError(''); }}
        className={cn(
          'my-auto flex items-center gap-1.5 rounded-lg border border-dashed border-primary/45 bg-primary/[0.06] px-3 text-[11.5px] font-semibold text-primary transition-colors',
          isMobile ? 'h-10' : 'h-[30px]',
          open ? 'bg-primary/[0.12]' : 'hover:bg-primary/[0.12]',
        )}
        title="新建面板"
      >
        <Plus className="h-3.5 w-3.5" />
        新建
      </button>
      {open && (
        /* The 新建 button sits at the strip's right edge — anchor the popover to
           the RIGHT so it expands leftward inside the panel instead of clipping. */
        <div className="absolute right-0 top-full z-40 mt-1">
          {menu}
        </div>
      )}
      <input ref={fileInputRef} type="file" multiple className="hidden" onChange={onPickFiles} />
    </div>
  );
}
