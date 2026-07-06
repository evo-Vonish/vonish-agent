import { useEffect, useMemo, useRef, useState } from 'react';
import {
  ChevronDown,
  ChevronRight,
  Copy,
  Download,
  FilePlus2,
  FileText,
  Folder,
  FolderOpen,
  FolderPlus,
  GitBranch,
  Loader2,
  RefreshCw,
  Upload,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import type { FileNode } from '@/types';
import {
  createWorkspaceItem,
  downloadWorkspaceFile,
  uploadWorkspaceFiles,
} from '@/services/api';
import { useChatStore } from '@/stores/chatStore';
import { useWorkspaceStore } from '@/stores/workspaceStore';
import { useWorkbenchStore } from '@/stores/workbenchStore';
import { useI18n } from '@/i18n';

const gitBadge: Record<string, string> = {
  modified: 'M',
  added: 'A',
  deleted: 'D',
  untracked: 'U',
  conflict: '!',
};

function gitBadgeClass(status?: FileNode['gitStatus']) {
  if (status === 'modified') return 'bg-warning/15 text-warning';
  if (status === 'added') return 'bg-success/15 text-success';
  if (status === 'deleted') return 'bg-error/15 text-error';
  if (status === 'untracked') return 'bg-primary/15 text-primary';
  if (status === 'conflict') return 'bg-error/20 text-error';
  return '';
}

function FileTreeNode({
  node,
  depth = 0,
  selectedPath,
  onSelect,
  onOpen,
  onInsert,
  onDownload,
}: {
  node: FileNode;
  depth?: number;
  selectedPath?: string;
  onSelect: (node: FileNode) => void;
  onOpen: (node: FileNode) => void;
  onInsert: (path: string) => void;
  onDownload: (path: string) => void;
}) {
  const [expanded, setExpanded] = useState(true);
  const isFolder = node.type === 'folder';

  return (
    <div>
      <div
        className={cn(
          'group flex items-center gap-1.5 rounded-md px-2 py-[4px] text-xs text-foreground-muted transition-colors',
          selectedPath === node.path
            ? 'bg-primary/10 text-foreground ring-1 ring-primary/30'
            : 'hover:bg-surface-hover hover:text-foreground',
        )}
        style={{ paddingLeft: `${depth * 13 + 8}px` }}
      >
        <button
          type="button"
          className="min-w-0 flex flex-1 items-center gap-1.5 text-left"
          onClick={() => {
            if (isFolder) setExpanded((value) => !value);
            onSelect(node);
          }}
          onDoubleClick={() => {
            if (!isFolder) onOpen(node);
          }}
        >
          {isFolder ? (
            <Folder className="h-3.5 w-3.5 shrink-0 text-primary" />
          ) : (
            <FileText className="h-3.5 w-3.5 shrink-0 text-foreground-subtle" />
          )}
          <span className="min-w-0 flex-1 truncate">{node.name}</span>
        </button>
        {node.gitStatus && node.gitStatus !== 'clean' && (
          <span className={cn('rounded px-1 text-[9px] font-semibold', gitBadgeClass(node.gitStatus))}>
            {gitBadge[node.gitStatus]}
          </span>
        )}
        {!isFolder && (
          <div className="hidden items-center gap-0.5 group-hover:flex">
            <button
              className="rounded p-0.5 hover:bg-surface-hover"
              title="下载到本机"
              onClick={() => onDownload(node.path)}
            >
              <Download className="h-3 w-3" />
            </button>
            <button className="rounded p-0.5 hover:bg-surface-hover" title="插入聊天" onClick={() => onInsert(node.path)}>
              <Copy className="h-3 w-3" />
            </button>
          </div>
        )}
      </div>
      {isFolder && expanded && node.children?.map((child) => (
        <FileTreeNode
          key={child.id}
          node={child}
          depth={depth + 1}
          selectedPath={selectedPath}
          onSelect={onSelect}
          onOpen={onOpen}
          onInsert={onInsert}
          onDownload={onDownload}
        />
      ))}
    </div>
  );
}

export function WorkspacePanel({ currentConversationId }: { currentConversationId: string | null }) {
  const { t } = useI18n();
  const inputRef = useRef<HTMLInputElement>(null);
  const {
    fileTree,
    loading,
    loaded,
    workspaces,
    activeWorkspaceId,
    gitStatus,
    loadWorkspaceList,
    selectWorkspace,
    refreshActiveWorkspace,
    openActiveWorkspace,
  } = useWorkspaceStore();
  const inputText = useChatStore((state) => state.inputText);
  const setInputText = useChatStore((state) => state.setInputText);
  const openFile = useWorkbenchStore((state) => state.openFile);
  const [selectedPath, setSelectedPath] = useState('');
  const [treeCollapsed, setTreeCollapsed] = useState(false);
  const [busy, setBusy] = useState(false);

  const dirtyCount = useMemo(
    () => [
      ...(gitStatus?.staged ?? []),
      ...(gitStatus?.modified ?? []),
      ...(gitStatus?.untracked ?? []),
      ...(gitStatus?.deleted ?? []),
      ...(gitStatus?.conflicts ?? []),
    ].length,
    [gitStatus],
  );

  useEffect(() => {
    void loadWorkspaceList();
  }, [loadWorkspaceList]);

  const activeId = activeWorkspaceId ?? currentConversationId ?? '';

  // Single click: select the row AND open the file in a workbench tab (openFile
  // dedupes by tab id, so re-clicking the same file just re-focuses it — no spam).
  const selectFile = (node: FileNode) => {
    setSelectedPath(node.path);
    if (activeId && node.type === 'file') void openFile(activeId, node.path);
  };

  // Double click: same open path (kept for muscle memory / explicit open).
  const openInWorkbench = (node: FileNode) => {
    if (!activeId || node.type !== 'file') return;
    void openFile(activeId, node.path);
  };

  const insertPath = (path: string) => {
    setInputText(`${inputText}${inputText.endsWith(' ') || !inputText ? '' : ' '}\`${path}\``);
  };

  // Browser download (works on cloud deployments where OS-open cannot reach the
  // user's machine). Errors surface as a plain alert — rare and low-stakes.
  const downloadFile = (path: string) => {
    if (!activeId) return;
    void downloadWorkspaceFile(activeId, path).catch((err: unknown) => {
      window.alert(err instanceof Error ? err.message : '下载失败');
    });
  };

  const createItem = async (type: 'file' | 'folder') => {
    if (!activeId) return;
    const label = type === 'file' ? '新建文件路径' : '新建文件夹路径';
    const path = window.prompt(label, type === 'file' ? 'notes.md' : 'src/new-folder');
    if (!path) return;
    setBusy(true);
    try {
      await createWorkspaceItem(activeId, { path, type });
      await refreshActiveWorkspace();
    } finally {
      setBusy(false);
    }
  };

  const uploadFiles = async (files: FileList | null) => {
    if (!activeId || !files?.length) return;
    setBusy(true);
    try {
      await uploadWorkspaceFiles(activeId, Array.from(files));
      await refreshActiveWorkspace();
    } finally {
      setBusy(false);
      if (inputRef.current) inputRef.current.value = '';
    }
  };

  return (
    <div className="flex h-full flex-col overflow-hidden p-2">
      <div className="mb-2 rounded-xl border border-border bg-surface p-2">
        <div className="mb-2 flex items-center gap-2">
          <select
            value={activeId}
            onChange={(event) => {
              if (event.target.value) void selectWorkspace(event.target.value);
            }}
            className="min-w-0 flex-1 rounded-md border border-border bg-background px-2 py-1 text-xs text-foreground outline-none"
          >
            {!activeId && <option value="">Workspace</option>}
            {workspaces.map((workspace) => (
              <option key={workspace.id} value={workspace.id}>{workspace.name}</option>
            ))}
          </select>
          <button className="rounded-md p-1.5 text-foreground-muted hover:bg-surface-hover hover:text-foreground" title="刷新" onClick={() => void refreshActiveWorkspace()}>
            <RefreshCw className={cn('h-3.5 w-3.5', (loading || busy) && 'animate-spin')} />
          </button>
        </div>
        <div className="flex items-center gap-2 text-[11px] text-foreground-subtle">
          <GitBranch className="h-3.5 w-3.5" />
          {gitStatus?.is_git_repo ? (
            <>
              <span className="truncate">{gitStatus.branch || 'HEAD'}</span>
              <span>·</span>
              <span className={gitStatus.is_dirty ? 'text-warning' : 'text-success'}>
                {gitStatus.is_dirty ? `${dirtyCount} modified` : 'Clean'}
              </span>
            </>
          ) : (
            <span>未初始化 Git</span>
          )}
        </div>
      </div>

      <div className={cn('flex min-h-0 flex-col rounded-lg border border-border/60 bg-background/30', treeCollapsed ? '' : 'flex-1')}>
        <div className="flex items-center gap-1 border-b border-border/60 px-1.5 py-1">
          <button
            type="button"
            className="flex min-w-0 flex-1 items-center gap-1 rounded px-1 py-0.5 text-[11px] font-medium text-foreground-muted transition-colors hover:text-foreground"
            title={treeCollapsed ? '展开文件树' : '收起文件树'}
            onClick={() => setTreeCollapsed((value) => !value)}
          >
            {treeCollapsed ? <ChevronRight className="h-3.5 w-3.5 shrink-0" /> : <ChevronDown className="h-3.5 w-3.5 shrink-0" />}
            <span className="truncate">文件</span>
          </button>
          <button className="workspace-action-btn" title="上传文件" onClick={() => inputRef.current?.click()}><Upload className="h-3.5 w-3.5" /></button>
          <button className="workspace-action-btn" title="新建文件" onClick={() => void createItem('file')}><FilePlus2 className="h-3.5 w-3.5" /></button>
          <button className="workspace-action-btn" title="新建文件夹" onClick={() => void createItem('folder')}><FolderPlus className="h-3.5 w-3.5" /></button>
          <button className="workspace-action-btn" title="在资源管理器中打开" onClick={() => void openActiveWorkspace()}><FolderOpen className="h-3.5 w-3.5" /></button>
        </div>
        <input ref={inputRef} type="file" multiple className="hidden" onChange={(event) => void uploadFiles(event.target.files)} />

        {!treeCollapsed && (
          <div className="min-h-[120px] flex-1 overflow-y-auto p-1">
            {!activeId ? (
              <p className="p-2 text-xs text-foreground-subtle">{t('nav.workspace.empty')}</p>
            ) : loading ? (
              <div className="flex items-center gap-2 p-2 text-xs text-foreground-muted"><Loader2 className="h-3 w-3 animate-spin" />{t('nav.workspace.loading')}</div>
            ) : loaded && fileTree.length === 0 ? (
              <p className="p-2 text-xs text-foreground-subtle">{t('nav.workspace.noFiles')}</p>
            ) : (
              fileTree.map((node) => (
                <FileTreeNode
                  key={node.id}
                  node={node}
                  selectedPath={selectedPath}
                  onSelect={selectFile}
                  onOpen={openInWorkbench}
                  onInsert={insertPath}
                  onDownload={downloadFile}
                />
              ))
            )}
          </div>
        )}
      </div>
    </div>
  );
}
