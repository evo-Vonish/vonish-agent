import { useEffect, useState } from 'react';
import { History, PanelRightClose, RotateCcw } from 'lucide-react';
import { useUIStore } from '@/stores/uiStore';
import { isTabDirty, useWorkbenchStore, type WorkbenchTab } from '@/stores/workbenchStore';
import { useSettingsStore } from '@/stores/settingsStore';
import { getArtifactVersions, restoreArtifactVersion, type ArtifactVersionItem } from '@/services/api';
import { WorkbenchTabs } from './WorkbenchTabs';
import { FileRenderer } from './FileRenderer';
import { SettingsTab } from './SettingsTab';
import { ConfirmCloseDialog } from './ConfirmCloseDialog';
import { WorkspacePanel } from '@/components/workspace/WorkspacePanel';
import { useChatStore } from '@/stores/chatStore';
import { BrowserRenderer } from './BrowserRenderer';
import { ReaderRenderer } from './ReaderRenderer';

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
  const setRightPanelOpen = useUIStore((s) => s.setRightPanelOpen);
  const autoSave = useSettingsStore((s) => s.autoSave);
  const currentConversationId = useChatStore((s) => s.currentConversationId);
  const [pendingClose, setPendingClose] = useState<WorkbenchTab | null>(null);
  const [versionsOpen, setVersionsOpen] = useState(false);
  const [versionsLoading, setVersionsLoading] = useState(false);
  const [versionsError, setVersionsError] = useState('');
  const [versions, setVersions] = useState<ArtifactVersionItem[]>([]);

  const activeTab = tabs.find((t) => t.id === activeTabId) ?? null;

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

  return (
    <div className="relative flex h-full min-h-0 flex-col">
      <div className="flex h-10 shrink-0 items-stretch border-b border-white/[0.08] bg-[#141414]">
        <WorkbenchTabs onRequestClose={requestClose} />
        {activeTab?.type === 'file' && (
          <div className="relative border-l border-white/[0.06]">
            <button
              type="button"
              onClick={() => void loadVersions()}
              className="grid h-10 w-10 place-items-center text-foreground-subtle transition-colors hover:bg-white/[0.06] hover:text-foreground"
              title="版本"
            >
              <History className="h-4 w-4" />
            </button>
            {versionsOpen && (
              <div className="absolute right-0 top-10 z-30 w-72 rounded-md border border-white/10 bg-[#202020] p-2 text-xs text-foreground shadow-2xl">
                <div className="px-2 py-1 text-[11px] font-medium uppercase tracking-wide text-foreground-subtle">Artifact Versions</div>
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
                      className="flex w-full items-center gap-2 rounded px-2 py-2 text-left hover:bg-white/[0.06]"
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
          className="grid w-10 shrink-0 place-items-center border-l border-white/[0.08] text-foreground-subtle transition-colors hover:bg-white/[0.06] hover:text-foreground"
          title="关闭工作台面板"
        >
          <PanelRightClose className="h-4 w-4" />
        </button>
      </div>

      <div className="min-h-0 flex-1 overflow-hidden">
        {!activeTab && (
          <div className="flex h-full items-center justify-center text-[12px] text-foreground-subtle">没有打开的标签页</div>
        )}
        {activeTab?.type === 'workspace' && <WorkspacePanel currentConversationId={currentConversationId} />}
        {activeTab?.type === 'file' && <FileRenderer tab={activeTab} />}
        {activeTab?.type === 'settings' && <SettingsTab />}
        {activeTab?.type === 'browser' && <BrowserRenderer tab={activeTab} />}
        {activeTab?.type === 'reader' && <ReaderRenderer tab={activeTab} />}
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
