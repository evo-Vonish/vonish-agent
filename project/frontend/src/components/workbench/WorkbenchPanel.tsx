import { useEffect, useState } from 'react';
import { Download, ExternalLink, History, Loader2, PanelRightClose, RotateCcw } from 'lucide-react';
import { useUIStore } from '@/stores/uiStore';
import { isTabDirty, useWorkbenchStore, type WorkbenchTab } from '@/stores/workbenchStore';
import { useSettingsStore } from '@/stores/settingsStore';
import { getArtifactVersions, restoreArtifactVersion, openWorkspaceFileInOffice, downloadWorkspaceFile, type ArtifactVersionItem } from '@/services/api';
import { WorkbenchTabs } from './WorkbenchTabs';
import { WorkbenchLauncher } from './WorkbenchLauncher';
import { FileRenderer } from './FileRenderer';
import { SettingsTab } from './SettingsTab';
import { ConfirmCloseDialog } from './ConfirmCloseDialog';
import { WorkspacePanel } from '@/components/workspace/WorkspacePanel';
import { useChatStore } from '@/stores/chatStore';
import { BrowserRenderer } from './BrowserRenderer';
import { ReaderRenderer } from './ReaderRenderer';
import { TerminalRenderer } from './TerminalRenderer';
import { SideChatTab } from './SideChatTab';
import { Composer } from '@/components/composer';

// File extensions we can hand off to the OS default app (Office / PDF viewer).
const OFFICE_EXTS = new Set(['docx', 'doc', 'pptx', 'ppt', 'xlsx', 'xls', 'pdf', 'csv']);

/**
 * The right-side workbench: a VS Code-style tab strip plus the active tab's
 * renderer. File tabs are editable; the pinned "Workspace" tab hosts files,
 * Git and artifact browsing.
 */
export function WorkbenchPanel() {
  const tabs = useWorkbenchStore((s) => s.tabs);
  const activeTabId = useWorkbenchStore((s) => s.activeTabId);
  const closeTab = useWorkbenchStore((s) => s.closeTab);
  const saveTab = useWorkbenchStore((s) => s.saveTab);
  const openFile = useWorkbenchStore((s) => s.openFile);
  const fileActivities = useWorkbenchStore((s) => s.fileActivities);
  const clearFileActivities = useWorkbenchStore((s) => s.clearFileActivities);
  const setRightPanelOpen = useUIStore((s) => s.setRightPanelOpen);
  const autoSave = useSettingsStore((s) => s.autoSave);
  const currentConversationId = useChatStore((s) => s.currentConversationId);
  const isStreaming = useChatStore((s) => s.isStreaming);
  const [pendingClose, setPendingClose] = useState<WorkbenchTab | null>(null);
  const [versionsOpen, setVersionsOpen] = useState(false);
  const [versionsLoading, setVersionsLoading] = useState(false);
  const [versionsError, setVersionsError] = useState('');
  const [versions, setVersions] = useState<ArtifactVersionItem[]>([]);
  const [openingOffice, setOpeningOffice] = useState(false);
  const [exporting, setExporting] = useState(false);

  const activeTab = tabs.find((t) => t.id === activeTabId) ?? null;
  const activeFileActivity = activeTab ? fileActivities[activeTab.id] : null;
  const officeOpenable =
    activeTab?.type === 'file' && !!activeTab.ext && OFFICE_EXTS.has(activeTab.ext.toLowerCase());

  const openInOffice = async () => {
    if (!activeTab || activeTab.type !== 'file' || !activeTab.workspaceId || !activeTab.path) return;
    setOpeningOffice(true);
    try {
      await openWorkspaceFileInOffice(activeTab.workspaceId, activeTab.path);
    } catch {
      // best-effort — the OS may still open it
    } finally {
      setOpeningOffice(false);
    }
  };

  // Download the active file to the user's machine (works on cloud, where the
  // OS-open above is useless). Any file type, not just Office ones.
  const exportFile = async () => {
    if (!activeTab || activeTab.type !== 'file' || !activeTab.workspaceId || !activeTab.path) return;
    setExporting(true);
    try {
      await downloadWorkspaceFile(activeTab.workspaceId, activeTab.path);
    } catch {
      // best-effort
    } finally {
      setExporting(false);
    }
  };

  // Keep-alive: mount visited tabs and hide inactive ones (display:none) so their
  // renderer state (scroll, slide index, zoom, scraped content) survives tab
  // switches — VS Code-style. Cap the live set (LRU) so many open decks don't pin
  // many heavy renderers at once; the active tab is always kept.
  const KEEP_ALIVE_MAX = 8;
  const [mountedTabs, setMountedTabs] = useState<string[]>(() => (activeTabId ? [activeTabId] : []));

  useEffect(() => {
    if (!activeTabId) return;
    setMountedTabs((prev) => {
      const next = [...prev.filter((id) => id !== activeTabId), activeTabId];
      return next.length > KEEP_ALIVE_MAX ? next.slice(next.length - KEEP_ALIVE_MAX) : next;
    });
  }, [activeTabId]);

  useEffect(() => {
    const ids = new Set(tabs.map((t) => t.id));
    setMountedTabs((prev) => {
      const next = prev.filter((id) => ids.has(id));
      return next.length === prev.length ? prev : next;
    });
  }, [tabs]);

  const requestClose = (tab: WorkbenchTab) => {
    if (isTabDirty(tab)) setPendingClose(tab);
    else closeTab(tab.id);
  };

  const loadVersions = async () => {
    if (!activeTab || activeTab.type !== 'file' || !activeTab.workspaceId || !activeTab.path) return;
    setVersionsOpen((value) => !value);
    setVersionsError('');
    setVersionsLoading(true);
    try {
      const result = await getArtifactVersions(activeTab.workspaceId, activeTab.path);
      setVersions(result.versions);
    } catch (error) {
      setVersionsError(error instanceof Error ? error.message : String(error));
    } finally {
      setVersionsLoading(false);
    }
  };

  const restoreVersion = async (version: number) => {
    if (!activeTab || activeTab.type !== 'file' || !activeTab.workspaceId || !activeTab.path) return;
    setVersionsError('');
    try {
      const result = await restoreArtifactVersion(activeTab.workspaceId, activeTab.path, version);
      if (!result.success) throw new Error(result.error || 'Restore failed');
      const { id, workspaceId, path } = activeTab;
      closeTab(id);
      await openFile(workspaceId ?? null, path);
      setVersionsOpen(false);
    } catch (error) {
      setVersionsError(error instanceof Error ? error.message : String(error));
    }
  };

  // Ctrl/Cmd+S saves the active file tab. (Ctrl+W is intentionally not bound —
  // most browsers reserve it for closing the browser tab.)
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
        if (activeTab && activeTab.type === 'file' && isTabDirty(activeTab)) {
          event.preventDefault();
          void saveTab(activeTab.id);
        }
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [activeTab, saveTab]);

  // Auto-save: debounce after edits.
  useEffect(() => {
    if (autoSave !== 'delay' || !activeTab || activeTab.type !== 'file' || !isTabDirty(activeTab)) return;
    const timer = window.setTimeout(() => { void saveTab(activeTab.id); }, 1200);
    return () => window.clearTimeout(timer);
  }, [autoSave, activeTab, saveTab]);

  // Auto-save: on window blur (focus change).
  useEffect(() => {
    if (autoSave !== 'blur') return;
    const onBlur = () => {
      useWorkbenchStore.getState().tabs.forEach((t) => {
        if (t.type === 'file' && isTabDirty(t)) void saveTab(t.id);
      });
    };
    window.addEventListener('blur', onBlur);
    return () => window.removeEventListener('blur', onBlur);
  }, [autoSave, saveTab]);

  useEffect(() => {
    setVersionsOpen(false);
    setVersions([]);
    setVersionsError('');
  }, [activeTabId]);

  useEffect(() => {
    if (!isStreaming) clearFileActivities();
  }, [clearFileActivities, isStreaming]);

  return (
    <div className="relative flex h-full min-h-0 flex-col">
      <div className="flex h-11 shrink-0 items-center border-b border-white/[0.09] bg-surface/95">
        <WorkbenchTabs onRequestClose={requestClose} />
        <div className="mx-0.5 flex h-8 w-8 shrink-0 items-center justify-center [&>div]:!px-0 [&>div>button]:!h-8 [&>div>button]:!w-8 [&>div>button]:!justify-center [&>div>button]:!gap-0 [&>div>button]:!overflow-hidden [&>div>button]:!rounded-lg [&>div>button]:!border-0 [&>div>button]:!bg-transparent [&>div>button]:!px-0 [&>div>button]:!text-[0px] [&>div>button]:!text-foreground-subtle [&>div>button:hover]:!bg-white/[0.07] [&>div>button:hover]:!text-foreground">
          <WorkbenchLauncher variant="strip" />
        </div>
        {officeOpenable && (
          <button
            type="button"
            onClick={() => void openInOffice()}
            disabled={openingOffice}
            className="mx-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-lg text-foreground-subtle transition-colors hover:bg-white/[0.07] hover:text-foreground disabled:opacity-50"
            title="用本机 Office / 默认程序打开原文件"
          >
            {openingOffice ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <ExternalLink className="h-4 w-4" />
            )}
            <span className="sr-only">用 Office 打开</span>
          </button>
        )}
        {activeTab?.type === 'file' && !!activeTab.workspaceId && (
          <button
            type="button"
            onClick={() => void exportFile()}
            disabled={exporting}
            className="mx-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-lg text-foreground-subtle transition-colors hover:bg-white/[0.07] hover:text-foreground disabled:opacity-50"
            title="下载此文件到本机"
          >
            {exporting ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Download className="h-4 w-4" />
            )}
            <span className="sr-only">导出</span>
          </button>
        )}
        {activeTab?.type === 'file' && (
          <div className="relative mx-0.5 h-8 w-8 shrink-0">
            <button
              type="button"
              onClick={() => void loadVersions()}
              className="grid h-8 w-8 place-items-center rounded-lg text-foreground-subtle transition-colors hover:bg-white/[0.07] hover:text-foreground"
              title="版本"
            >
              <History className="h-4 w-4" />
            </button>
            {versionsOpen && (
              <div className="absolute right-0 top-full z-30 mt-1 w-72 rounded-xl border border-white/[0.14] bg-surface p-2 text-xs text-foreground shadow-2xl">
                <div className="px-2 py-1 font-mono-code text-[9.5px] tracking-[2px] text-foreground-subtle">ARTIFACT VERSIONS</div>
                {versionsLoading && <div className="px-2 py-3 text-foreground-subtle">Loading...</div>}
                {!versionsLoading && versionsError && <div className="px-2 py-3 text-error">{versionsError}</div>}
                {!versionsLoading && !versionsError && versions.length === 0 && (
                  <div className="px-2 py-3 text-foreground-subtle">No versions yet</div>
                )}
                {!versionsLoading && !versionsError && versions.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => void restoreVersion(item.version)}
                      className="flex w-full items-center gap-2 rounded-lg px-2 py-2 text-left hover:bg-primary/[0.08]"
                  >
                    <RotateCcw className="h-3.5 w-3.5 text-foreground-subtle" />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate font-medium">V{item.version} · {item.label || item.commit_hash.slice(0, 10)}</span>
                      <span className="block truncate text-[10px] text-foreground-subtle">{item.created_at}</span>
                    </span>
                  </button>
                ))}
              </div>
            )}
          </div>
        )}
        <button
          type="button"
          onClick={() => setRightPanelOpen(false)}
          className="mx-0.5 mr-1.5 grid h-8 w-8 shrink-0 place-items-center rounded-lg text-foreground-subtle transition-colors hover:bg-white/[0.07] hover:text-foreground"
          aria-label="关闭工作台面板"
          title="关闭工作台面板"
        >
          <PanelRightClose className="h-4 w-4" />
        </button>
      </div>

      <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
        <div className="relative min-h-0 flex-1 overflow-hidden">
          {!activeTab && <WorkbenchLauncher variant="empty" />}
          {activeTab?.type === 'file' && activeFileActivity && isStreaming && (
            <div className="pointer-events-none absolute bottom-4 left-1/2 z-20 -translate-x-1/2">
              <div className="flex items-center gap-2 rounded-lg border border-primary/20 bg-surface px-3 py-1.5 text-[11.5px] text-primary shadow-[0_2px_10px_rgba(0,0,0,0.2)]">
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                <span>{activeFileActivity.status === 'modifying' ? '修改中' : '思考中'}</span>
              </div>
            </div>
          )}
          {tabs
            .filter((tab) => mountedTabs.includes(tab.id))
            .map((tab) => (
              <div
                key={tab.id}
                className="h-full w-full"
                style={{ display: tab.id === activeTabId ? undefined : 'none' }}
              >
                {tab.type === 'workspace' && <WorkspacePanel currentConversationId={currentConversationId} />}
                {tab.type === 'file' && <FileRenderer tab={tab} />}
                {tab.type === 'settings' && <SettingsTab />}
                {tab.type === 'browser' && <BrowserRenderer tab={tab} />}
                {tab.type === 'reader' && <ReaderRenderer tab={tab} />}
                {tab.type === 'terminal' && (
                  <TerminalRenderer
                    conversationId={tab.terminalConversationId ?? currentConversationId ?? ''}
                    workspaceId={tab.terminalConversationId ?? currentConversationId ?? null}
                  />
                )}
                {tab.type === 'chat' && tab.sideConversationId && (
                  <SideChatTab tabId={tab.id} conversationId={tab.sideConversationId} />
                )}
              </div>
            ))}
        </div>
        {activeTab?.type === 'file' && activeTab.path && <Composer fileTab={activeTab} />}
      </div>

      {pendingClose && (
        <ConfirmCloseDialog
          fileName={pendingClose.title}
          onCancel={() => setPendingClose(null)}
          onDiscard={() => { closeTab(pendingClose.id); setPendingClose(null); }}
          onSave={async () => {
            await saveTab(pendingClose.id);
            closeTab(pendingClose.id);
            setPendingClose(null);
          }}
        />
      )}
    </div>
  );
}
