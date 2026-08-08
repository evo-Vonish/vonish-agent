import { useCallback, useEffect, useRef, useState } from 'react';
import {
  ArrowRight,
  Check,
  ChevronDown,
  Copy,
  Download,
  MoreHorizontal,
  Pencil,
  Plus,
  RotateCcw,
  Trash2,
  Upload,
  X,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { useDesignStore, type DesignPage } from '@/stores/designStore';

/** Compact relative time for the page sub-line: 刚刚 / N分钟前 / N小时前 / N天前. */
function relativeTime(ts: number): string {
  const diff = Date.now() - ts;
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return '刚刚';
  if (mins < 60) return `${mins}分钟前`;
  const hours = Math.floor(diff / 3600000);
  if (hours < 24) return `${hours}小时前`;
  const days = Math.max(1, Math.floor(diff / 86400000));
  return `${days}天前`;
}

/**
 * Toolbar-left cluster: canvas refresh button + the active-page title that
 * drops down into the page manager (new / duplicate / rename / delete /
 * download). designStore is the single source of truth — this component holds
 * only ephemeral UI state (open / spin / which row is renaming or menu-open).
 */
export function PagesSwitcher() {
  const pages = useDesignStore((s) => s.pages);
  const activePageId = useDesignStore((s) => s.activePageId);
  const refreshCanvas = useDesignStore((s) => s.refreshCanvas);
  const addPage = useDesignStore((s) => s.addPage);
  const importPage = useDesignStore((s) => s.importPage);
  const duplicatePage = useDesignStore((s) => s.duplicatePage);
  const renamePage = useDesignStore((s) => s.renamePage);
  const deletePage = useDesignStore((s) => s.deletePage);
  const selectPage = useDesignStore((s) => s.selectPage);

  const active = pages.find((p) => p.id === activePageId) ?? pages[0];
  // The single most-recently-updated page wears the 'Recent' pill.
  const recentId = pages.reduce(
    (best, p) => (p.updatedAt > (best?.updatedAt ?? -Infinity) ? p : best),
    undefined as DesignPage | undefined,
  )?.id;

  const [open, setOpen] = useState(false);
  const [spinning, setSpinning] = useState(false);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameValue, setRenameValue] = useState('');
  const [menuOpenId, setMenuOpenId] = useState<string | null>(null);

  const containerRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const importInputRef = useRef<HTMLInputElement>(null);
  const spinTimeout = useRef<ReturnType<typeof setTimeout> | null>(null);

  const close = useCallback(() => {
    setOpen(false);
    setMenuOpenId(null);
    setRenamingId(null);
  }, []);

  // Outside-click + Esc dismiss, only wired while the dropdown is open.
  useEffect(() => {
    if (!open) return;
    const onDocMouseDown = (event: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) close();
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') close();
    };
    document.addEventListener('mousedown', onDocMouseDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onDocMouseDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [open, close]);

  // Focus + select-all whenever a row enters inline-rename.
  useEffect(() => {
    if (renamingId && inputRef.current) {
      inputRef.current.focus();
      inputRef.current.select();
    }
  }, [renamingId]);

  useEffect(() => () => {
    if (spinTimeout.current) clearTimeout(spinTimeout.current);
  }, []);

  const handleRefresh = () => {
    refreshCanvas();
    setSpinning(true);
    if (spinTimeout.current) clearTimeout(spinTimeout.current);
    spinTimeout.current = setTimeout(() => setSpinning(false), 500);
  };

  const startRename = (page: DesignPage) => {
    setMenuOpenId(null);
    setRenameValue(page.title);
    setRenamingId(page.id);
  };

  const confirmRename = () => {
    if (renamingId) renamePage(renamingId, renameValue);
    setRenamingId(null);
  };

  const cancelRename = () => setRenamingId(null);

  const handleNewBlank = () => {
    const page = addPage();
    startRename(page);
  };

  const handleImportFile = (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    void file.text().then((html) => {
      const title = file.name.replace(/\.[^.]+$/, '') || '导入页面';
      importPage(title, html, file.name);
      close();
    });
  };

  const handleDownload = (page: DesignPage) => {
    // Pages with real source export as .html; empty scaffolds export metadata.
    const blob = page.html
      ? new Blob([page.html], { type: 'text/html' })
      : new Blob(
          [
            JSON.stringify(
              {
                id: page.id,
                title: page.title,
                createdAt: page.createdAt,
                updatedAt: page.updatedAt,
                exportedAt: Date.now(),
                note: 'design page scaffold export — real canvas export lands with the artifact pipeline',
              },
              null,
              2,
            ),
          ],
          { type: 'application/json' },
        );
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = page.html ? `${page.title}.html` : `${page.title}.design.json`;
    anchor.click();
    URL.revokeObjectURL(url);
    setMenuOpenId(null);
  };

  return (
    <div ref={containerRef} className="relative flex min-w-0 items-center gap-1">
      <button
        type="button"
        title="刷新画布"
        onClick={handleRefresh}
        className="flex h-10 w-10 flex-shrink-0 items-center justify-center rounded-md text-foreground-subtle transition-colors hover:bg-surface-hover hover:text-foreground md:h-7 md:w-7"
      >
        <RotateCcw className={cn('h-3.5 w-3.5', spinning && 'animate-spin')} />
      </button>

      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className={cn(
          'flex h-10 min-w-0 items-center gap-1.5 rounded-md px-2 text-left transition-colors hover:bg-surface-hover md:h-auto md:py-1',
          open && 'bg-surface-hover',
        )}
      >
        <span className="flex min-w-0 flex-col leading-tight">
          <span className="max-w-[128px] truncate text-sm font-medium text-foreground sm:max-w-[168px]">
            {active?.title ?? '设计裁决画布'}
          </span>
          <span className="text-[10px] text-foreground-subtle">{pages.length} 个页面</span>
        </span>
        <ChevronDown
          className={cn(
            'h-3.5 w-3.5 flex-shrink-0 text-foreground-subtle transition-transform',
            open && 'rotate-180',
          )}
        />
      </button>

      {open && (
        <div className="absolute left-0 top-full z-50 mt-1.5 w-72 rounded-xl border border-border bg-surface shadow-lg">
          <div className="px-3 pb-1.5 pt-3 text-[11px] uppercase tracking-wide text-foreground-subtle">
            Pages
          </div>

          <div className="grid grid-cols-2 gap-1.5 px-2">
            <button
              type="button"
              onClick={handleNewBlank}
              className="flex items-center justify-center gap-1.5 rounded-lg border border-dashed border-border px-2 py-2 text-xs font-medium text-foreground-muted transition-colors hover:border-primary/40 hover:bg-surface-hover hover:text-foreground"
            >
              <Plus className="h-3.5 w-3.5 flex-shrink-0" />
              <span>新建空白页面</span>
            </button>
            <button
              type="button"
              title="导入 HTML 文件到新页面"
              onClick={() => importInputRef.current?.click()}
              className="flex items-center justify-center gap-1.5 rounded-lg border border-dashed border-border px-2 py-2 text-xs font-medium text-foreground-muted transition-colors hover:border-primary/40 hover:bg-surface-hover hover:text-foreground"
            >
              <Upload className="h-3.5 w-3.5 flex-shrink-0" />
              <span>导入 HTML</span>
            </button>
            <input
              ref={importInputRef}
              type="file"
              accept=".html,.htm,text/html"
              className="hidden"
              onChange={handleImportFile}
            />
          </div>

          <div className="max-h-[320px] space-y-0.5 overflow-y-auto p-2">
            {pages.map((page) => {
              const isActive = page.id === activePageId;
              const isRenaming = renamingId === page.id;
              const menuOpen = menuOpenId === page.id;
              return (
                <div
                  key={page.id}
                  onClick={() => {
                    if (isRenaming) return;
                    selectPage(page.id);
                    close();
                  }}
                  className={cn(
                    'group relative flex cursor-pointer items-center gap-2.5 rounded-lg px-2 py-1.5 transition-colors',
                    isActive ? 'bg-primary/10 ring-1 ring-primary/25' : 'hover:bg-surface-hover',
                  )}
                >
                  <div className="h-9 w-12 flex-shrink-0 rounded-md bg-surface-hover ring-1 ring-border" />

                  <div className="min-w-0 flex-1">
                    {isRenaming ? (
                      <div className="flex items-center gap-1" onClick={(event) => event.stopPropagation()}>
                        <input
                          ref={inputRef}
                          value={renameValue}
                          onChange={(event) => setRenameValue(event.target.value)}
                          onKeyDown={(event) => {
                            if (event.key === 'Enter') {
                              event.stopPropagation();
                              confirmRename();
                            } else if (event.key === 'Escape') {
                              event.stopPropagation();
                              cancelRename();
                            }
                          }}
                          className="min-w-0 flex-1 rounded-md border border-border bg-background px-1.5 py-0.5 text-xs text-foreground outline-none focus:border-primary/50"
                        />
                        <button
                          type="button"
                          title="确认"
                          onClick={confirmRename}
                          className="flex h-6 w-6 flex-shrink-0 items-center justify-center rounded-md text-foreground-subtle transition-colors hover:bg-primary/10 hover:text-primary"
                        >
                          <Check className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          title="取消"
                          onClick={cancelRename}
                          className="flex h-6 w-6 flex-shrink-0 items-center justify-center rounded-md text-foreground-subtle transition-colors hover:bg-surface-hover hover:text-foreground"
                        >
                          <X className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    ) : (
                      <>
                        <div
                          className="truncate text-xs font-medium text-foreground"
                          onDoubleClick={(event) => {
                            event.stopPropagation();
                            startRename(page);
                          }}
                        >
                          {page.title}
                        </div>
                        <div className="mt-0.5 flex items-center gap-1.5">
                          <span className="text-[10px] text-foreground-subtle">
                            {relativeTime(page.updatedAt)}
                          </span>
                          {page.id === recentId && (
                            <span className="rounded-full bg-primary/15 px-1.5 py-px text-[9px] font-medium leading-none text-primary">
                              Recent
                            </span>
                          )}
                        </div>
                      </>
                    )}
                  </div>

                  {!isRenaming && (
                    <div
                      onClick={(event) => event.stopPropagation()}
                      className={cn(
                        'flex flex-shrink-0 items-center gap-0.5 transition-opacity',
                        menuOpen ? 'opacity-100' : 'opacity-0 group-hover:opacity-100',
                      )}
                    >
                      <button
                        type="button"
                        title="复制"
                        onClick={() => {
                          duplicatePage(page.id);
                          setMenuOpenId(null);
                        }}
                        className="flex h-6 w-6 items-center justify-center rounded-md text-foreground-subtle transition-colors hover:bg-primary/10 hover:text-primary"
                      >
                        <Copy className="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        title="重命名"
                        onClick={() => startRename(page)}
                        className="flex h-6 w-6 items-center justify-center rounded-md text-foreground-subtle transition-colors hover:bg-primary/10 hover:text-primary"
                      >
                        <Pencil className="h-3.5 w-3.5" />
                      </button>
                      <div className="relative">
                        <button
                          type="button"
                          title="更多"
                          onClick={() => setMenuOpenId((v) => (v === page.id ? null : page.id))}
                          className="flex h-6 w-6 items-center justify-center rounded-md text-foreground-subtle transition-colors hover:bg-primary/10 hover:text-primary"
                        >
                          <MoreHorizontal className="h-3.5 w-3.5" />
                        </button>
                        {menuOpen && (
                          <div className="absolute right-0 top-full z-50 mt-1 w-32 overflow-hidden rounded-lg border border-border bg-surface shadow-lg">
                            <button
                              type="button"
                              onClick={() => handleDownload(page)}
                              className="flex w-full items-center gap-2 px-3 py-2 text-xs text-foreground-muted transition-colors hover:bg-surface-hover hover:text-foreground"
                            >
                              <Download className="h-3.5 w-3.5" />
                              <span>下载</span>
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                deletePage(page.id);
                                setMenuOpenId(null);
                              }}
                              className="flex w-full items-center gap-2 px-3 py-2 text-xs text-error transition-colors hover:bg-error/10"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                              <span>删除</span>
                            </button>
                          </div>
                        )}
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </div>

          <button
            type="button"
            title="即将推出"
            className="flex w-full items-center gap-1.5 rounded-b-xl border-t border-border px-3 py-2.5 text-xs text-foreground-muted transition-colors hover:bg-surface-hover"
          >
            <span className="flex-1 text-left">All project files</span>
            <ArrowRight className="h-3.5 w-3.5 flex-shrink-0" />
          </button>
        </div>
      )}
    </div>
  );
}
