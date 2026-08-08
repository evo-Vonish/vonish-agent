import { create } from 'zustand';
import { baseName, detectFileType, type FileKind } from '@/lib/fileTypes';
import { openInBrowserRuntime, previewWorkspaceFile, readWorkspaceFile, saveWorkspaceFile } from '@/services/api';
import { useUIStore } from '@/stores/uiStore';
import { useWorkspaceStore } from '@/stores/workspaceStore';
import { useChatStore } from '@/stores/chatStore';

export type WorkbenchTabType = 'file' | 'settings' | 'workspace' | 'browser' | 'reader' | 'terminal' | 'chat';

export interface WorkbenchTab {
  id: string;
  type: WorkbenchTabType;
  title: string;
  workspaceId?: string | null;
  path?: string;
  ext?: string;
  kind?: FileKind;
  language?: string;
  mimeType?: string;
  size?: number;
  encoding?: 'utf-8' | 'base64';
  /** Current (possibly edited) text content, or base64 for images. */
  content?: string;
  /** Last persisted text content — used to compute the dirty flag. */
  savedContent?: string;
  editable?: boolean;
  readonly?: boolean;
  loading?: boolean;
  error?: string | null;
  truncated?: boolean;
  browserSessionId?: string;
  browserPageId?: string;
  browserUrl?: string;
  browserTitle?: string;
  browserViewport?: { width: number; height: number };
  browserSnapshot?: unknown;
  browserActionResult?: unknown;
  browserScreenshotRef?: string;
  browserSourceTool?: string;
  browserUpdatedAt?: string;
  /** Reader (crawler) panel: the URL being scraped/read. */
  readerUrl?: string;
  /** Terminal panel: the conversation id whose PTY this terminal is attached to. */
  terminalConversationId?: string;
  /** Chat panel: the conversation id of the independent parallel conversation this
   *  side-chat tab hosts (rendered scoped, streams in the background). */
  sideConversationId?: string;
}

export interface BrowserWorkbenchPayload {
  sessionId?: string | null;
  pageId?: string | null;
  url?: string | null;
  title?: string | null;
  viewport?: { width: number; height: number } | null;
  snapshot?: unknown;
  actionResult?: unknown;
  screenshotRef?: string | null;
  sourceTool?: string;
}

export interface RevealTarget {
  lineStart?: number;
  lineEnd?: number;
  blockId?: string;
  elementId?: string;
  cssPath?: string;
  pageIndex?: number;
  sheetName?: string;
  cellRange?: string;
  slideIndex?: number;
}

export interface RevealRequest extends RevealTarget {
  tabId: string;
  /** Bumped on each request so renderers re-run even for the same target. */
  token: number;
}

export type WorkbenchFileActivityStatus = 'thinking' | 'modifying';

export interface WorkbenchFileActivity {
  status: WorkbenchFileActivityStatus;
  prompt: string;
  startedAt: number;
}

const WORKSPACE_TAB: WorkbenchTab = { id: 'workspace', type: 'workspace', title: 'Workspace' };

function clampWidth(width: number): number {
  const vw = typeof window !== 'undefined' ? window.innerWidth : 1440;
  const ui = useUIStore.getState();
  const sidebarFootprint = ui.sidebarOpen ? ui.sidebarWidth + 12 : 40;
  const conversationFloor = Math.min(680, Math.max(440, Math.round(vw * 0.34)));
  const max = Math.max(
    360,
    Math.min(
      1100,
      Math.round(vw * 0.54),
      vw - sidebarFootprint - conversationFloor - 18,
    ),
  );
  const min = Math.min(420, max);
  return Math.max(min, Math.min(max, Math.round(width)));
}

function defaultPanelWidth(): number {
  const vw = typeof window !== 'undefined' ? window.innerWidth : 1440;
  return clampWidth(Math.round(vw * 0.42));
}

function editorWidthFloor(current: number): number {
  const vw = typeof window !== 'undefined' ? window.innerWidth : 1440;
  return clampWidth(Math.max(current, Math.round(vw * 0.42)));
}

function browserTitle(payload: BrowserWorkbenchPayload): string {
  const explicit = String(payload.title ?? '').trim();
  if (explicit) return explicit;
  const rawUrl = String(payload.url ?? '').trim();
  if (rawUrl) {
    try {
      return new URL(rawUrl).hostname || rawUrl;
    } catch {
      return rawUrl;
    }
  }
  return 'Browser';
}

function browserTabId(payload: BrowserWorkbenchPayload): string {
  const sessionId = String(payload.sessionId || 'session');
  const pageId = String(payload.pageId || 'page');
  return `browser:${sessionId}:${pageId}`;
}

let revealToken = 1;

interface WorkbenchState {
  tabs: WorkbenchTab[];
  activeTabId: string | null;
  panelWidth: number;
  reveal: RevealRequest | null;
  fileActivities: Record<string, WorkbenchFileActivity>;
  /** Per-(workspace:path) counter bumped when an artifact is regenerated, so
   *  an already-open renderer (e.g. a deck after agent patch/revert) re-fetches. */
  artifactRefresh: Record<string, number>;

  setPanelWidth: (width: number | ((prev: number) => number)) => void;
  setActiveTab: (id: string) => void;
  openSpecialTab: (type: 'settings' | 'workspace') => void;
  openBrowserTab: (payload: BrowserWorkbenchPayload) => void;
  /** Launch the in-app browser runtime at a URL and open/focus a Browser tab for it. */
  openBrowserUrl: (url: string) => Promise<void>;
  openTerminalTab: (conversationId: string | null | undefined) => void;
  /** Open (or focus) a side-chat tab hosting an independent parallel conversation.
   *  With no id, background-creates a fresh conversation (center stays put).
   *  Resolves to the side conversation's id (null if creation failed). */
  openSideChatTab: (conversationId?: string) => Promise<string | null>;
  /** Repoint an existing side-chat tab to a different conversation (in place). */
  setSideChatConversation: (tabId: string, conversationId: string) => void;
  openReaderTab: (url: string, opts?: { title?: string }) => void;
  signalArtifactRefresh: (workspaceId: string | null | undefined, path: string) => void;
  openFile: (
    workspaceId: string | null,
    path: string,
    opts?: { reveal?: RevealTarget },
  ) => Promise<void>;
  closeTab: (id: string) => void;
  updateContent: (id: string, content: string) => void;
  saveTab: (id: string) => Promise<void>;
  requestReveal: (tabId: string, target?: RevealTarget) => void;
  setFileActivity: (tabId: string, activity: WorkbenchFileActivity | null) => void;
  clearFileActivities: () => void;
}

export const useWorkbenchStore = create<WorkbenchState>((set, get) => ({
  tabs: [],
  activeTabId: null,
  panelWidth: defaultPanelWidth(),
  reveal: null,
  fileActivities: {},
  artifactRefresh: {},

  signalArtifactRefresh: (workspaceId, path) => {
    const key = `${workspaceId ?? ''}:${path}`;
    set((state) => ({ artifactRefresh: { ...state.artifactRefresh, [key]: (state.artifactRefresh[key] ?? 0) + 1 } }));
  },

  setPanelWidth: (width) =>
    set((state) => ({
      panelWidth: clampWidth(typeof width === 'function' ? width(state.panelWidth) : width),
    })),

  setActiveTab: (id) => {
    if (get().tabs.some((tab) => tab.id === id)) set({ activeTabId: id });
  },

  openSpecialTab: (type) => {
    useUIStore.getState().setRightPanelOpen(true);
    set((state) => {
      if (state.tabs.some((tab) => tab.id === type)) {
        return { activeTabId: type, panelWidth: editorWidthFloor(state.panelWidth) };
      }
      const tab: WorkbenchTab =
        type === 'workspace' ? WORKSPACE_TAB : { id: type, type, title: 'Settings' };
      return {
        tabs: [...state.tabs, tab],
        activeTabId: type,
        panelWidth: editorWidthFloor(state.panelWidth),
      };
    });
  },

  openBrowserTab: (payload) => {
    const id = browserTabId(payload);
    const now = new Date().toISOString();
    const title = browserTitle(payload);
    useUIStore.getState().setRightPanelOpen(true);
    set((state) => {
      const existing = state.tabs.find((tab) => tab.id === id);
      const nextPatch: Partial<WorkbenchTab> = {
        title,
        browserSessionId: payload.sessionId ? String(payload.sessionId) : existing?.browserSessionId,
        browserPageId: payload.pageId ? String(payload.pageId) : existing?.browserPageId,
        browserUrl: payload.url ? String(payload.url) : existing?.browserUrl,
        browserTitle: payload.title ? String(payload.title) : existing?.browserTitle,
        browserViewport: payload.viewport ?? existing?.browserViewport,
        browserSnapshot: payload.snapshot ?? existing?.browserSnapshot,
        browserActionResult: payload.actionResult ?? existing?.browserActionResult,
        browserScreenshotRef: payload.screenshotRef ? String(payload.screenshotRef) : existing?.browserScreenshotRef,
        browserSourceTool: payload.sourceTool ?? existing?.browserSourceTool,
        browserUpdatedAt: now,
        loading: false,
        error: null,
      };
      if (existing) {
        return {
          tabs: state.tabs.map((tab) => (tab.id === id ? { ...tab, ...nextPatch } : tab)),
          activeTabId: id,
          panelWidth: editorWidthFloor(state.panelWidth),
        };
      }
      const tab: WorkbenchTab = {
        id,
        type: 'browser',
        title,
        readonly: true,
        editable: false,
        ...nextPatch,
      };
      return {
        tabs: [...state.tabs, tab],
        activeTabId: id,
        panelWidth: editorWidthFloor(state.panelWidth),
      };
    });
  },

  openBrowserUrl: async (url) => {
    const clean = String(url ?? '').trim();
    if (!clean) return;
    // Open the panel + a placeholder Browser tab immediately so the launch is visible.
    useUIStore.getState().setRightPanelOpen(true);
    get().openBrowserTab({ url: clean, title: clean });
    const placeholderId = browserTabId({ url: clean });
    try {
      const result = await openInBrowserRuntime(clean);
      if (result.success) {
        const realId = browserTabId({ sessionId: result.session_id, pageId: result.page_id });
        // Drop the placeholder before opening the session-scoped tab (unless the
        // runtime returned no session ids, in which case the placeholder id is reused).
        if (realId !== placeholderId) get().closeTab(placeholderId);
        get().openBrowserTab({
          sessionId: result.session_id,
          pageId: result.page_id,
          url: result.url || clean,
          title: result.title ?? clean,
          snapshot: result.snapshot,
          sourceTool: 'launcher',
        });
      } else {
        set((state) => ({
          tabs: state.tabs.map((tab) =>
            tab.id === placeholderId
              ? { ...tab, loading: false, error: typeof result.error === 'string' ? result.error : '无法打开该网址。' }
              : tab,
          ),
        }));
      }
    } catch (err) {
      set((state) => ({
        tabs: state.tabs.map((tab) =>
          tab.id === placeholderId
            ? { ...tab, loading: false, error: err instanceof Error ? err.message : '无法打开该网址。' }
            : tab,
        ),
      }));
    }
  },

  openTerminalTab: (conversationId) => {
    const convId = String(conversationId ?? '').trim();
    const id = convId ? `terminal:${convId}` : 'terminal';
    useUIStore.getState().setRightPanelOpen(true);
    set((state) => {
      const existing = state.tabs.find((tab) => tab.id === id);
      if (existing) {
        return { activeTabId: id, panelWidth: editorWidthFloor(state.panelWidth) };
      }
      const tab: WorkbenchTab = {
        id,
        type: 'terminal',
        title: '终端',
        terminalConversationId: convId || undefined,
        readonly: true,
        editable: false,
      };
      return {
        tabs: [...state.tabs, tab],
        activeTabId: id,
        panelWidth: editorWidthFloor(state.panelWidth),
      };
    });
  },

  openSideChatTab: async (conversationId) => {
    const chat = useChatStore.getState();
    // Reuse an existing side-chat tab for the same conversation if present.
    if (conversationId) {
      const existing = get().tabs.find(
        (tab) => tab.type === 'chat' && tab.sideConversationId === conversationId,
      );
      if (existing) {
        useUIStore.getState().setRightPanelOpen(true);
        set((state) => ({ activeTabId: existing.id, panelWidth: editorWidthFloor(state.panelWidth) }));
        return conversationId;
      }
    }
    // Background-create a fresh conversation when none is supplied — the center
    // panel's current conversation is left untouched.
    let convId = conversationId;
    if (!convId) {
      try {
        convId = await chat.createConversationBackground('侧边会话');
      } catch {
        return null;
      }
    }
    if (!convId) return null;
    const id = `chat:${convId}`;
    const title =
      useChatStore.getState().conversations.find((c) => c.id === convId)?.title || '侧边会话';
    useUIStore.getState().setRightPanelOpen(true);
    set((state) => {
      const existing = state.tabs.find((tab) => tab.id === id);
      if (existing) {
        return { activeTabId: id, panelWidth: editorWidthFloor(state.panelWidth) };
      }
      const tab: WorkbenchTab = {
        id,
        type: 'chat',
        title,
        sideConversationId: convId,
        readonly: true,
        editable: false,
      };
      return {
        tabs: [...state.tabs, tab],
        activeTabId: id,
        panelWidth: editorWidthFloor(state.panelWidth),
      };
    });
    return convId;
  },

  setSideChatConversation: (tabId, conversationId) => {
    if (!conversationId) return;
    const title =
      useChatStore.getState().conversations.find((c) => c.id === conversationId)?.title || '侧边会话';
    set((state) => ({
      tabs: state.tabs.map((tab) =>
        tab.id === tabId && tab.type === 'chat'
          ? { ...tab, sideConversationId: conversationId, title }
          : tab,
      ),
    }));
  },

  openReaderTab: (url, opts) => {
    const clean = String(url ?? '').trim();
    if (!clean) return;
    const id = `reader:${clean}`;
    let title = opts?.title?.trim() || '';
    if (!title) {
      try {
        title = new URL(clean).hostname || clean;
      } catch {
        title = clean;
      }
    }
    useUIStore.getState().setRightPanelOpen(true);
    set((state) => {
      const existing = state.tabs.find((tab) => tab.id === id);
      if (existing) {
        return { activeTabId: id, panelWidth: editorWidthFloor(state.panelWidth) };
      }
      const tab: WorkbenchTab = {
        id,
        type: 'reader',
        title,
        readerUrl: clean,
        readonly: true,
        editable: false,
      };
      return {
        tabs: [...state.tabs, tab],
        activeTabId: id,
        panelWidth: editorWidthFloor(state.panelWidth),
      };
    });
  },

  openFile: async (workspaceId, path, opts) => {
    const id = `file:${workspaceId ?? ''}:${path}`;
    useUIStore.getState().setRightPanelOpen(true);

    const existing = get().tabs.find((tab) => tab.id === id);
    if (existing) {
      set({ activeTabId: id });
      if (opts?.reveal) get().requestReveal(id, opts.reveal);
      return;
    }

    const info = detectFileType(path);
    const tab: WorkbenchTab = {
      id,
      type: 'file',
      title: baseName(path),
      workspaceId,
      path,
      ext: info.ext,
      kind: info.kind,
      language: info.language,
      mimeType: info.mime,
      editable: info.editable,
      readonly: !info.editable,
      loading: true,
      error: null,
    };
    set((state) => ({
      tabs: [...state.tabs, tab],
      activeTabId: id,
      panelWidth: editorWidthFloor(state.panelWidth),
    }));

    const patch = (changes: Partial<WorkbenchTab>) =>
      set((state) => ({ tabs: state.tabs.map((t) => (t.id === id ? { ...t, ...changes } : t)) }));

    if (!workspaceId) {
      patch({ loading: false, error: '未选择 Workspace，无法打开文件。' });
      return;
    }

    try {
      if (info.editable) {
        const res = await readWorkspaceFile(workspaceId, path);
        if (res.encoding === 'base64') {
          // Extension looked like text, but the bytes are not UTF-8 — treat as binary.
          patch({ loading: false, kind: 'binary', editable: false, readonly: true });
        } else {
          patch({ loading: false, content: res.content, savedContent: res.content, encoding: 'utf-8' });
        }
      } else if (info.kind === 'image') {
        const preview = await previewWorkspaceFile(workspaceId, path);
        patch({
          loading: false,
          content: preview.content || '',
          encoding: 'base64',
          mimeType: preview.mime_type ?? info.mime,
          size: preview.size,
          truncated: !preview.content,
          readonly: true,
        });
      } else {
        const preview = await previewWorkspaceFile(workspaceId, path).catch(() => null);
        patch({ loading: false, size: preview?.size, mimeType: preview?.mime_type ?? info.mime, readonly: true });
      }
    } catch (err) {
      patch({ loading: false, error: err instanceof Error ? err.message : '无法打开文件。' });
    }

    if (opts?.reveal) get().requestReveal(id, opts.reveal);
  },

  closeTab: (id) => {
    set((state) => {
      const index = state.tabs.findIndex((tab) => tab.id === id);
      if (index === -1) return state;
      const tabs = state.tabs.filter((tab) => tab.id !== id);
      let activeTabId = state.activeTabId;
      if (activeTabId === id) {
        const next = tabs[index] ?? tabs[index - 1] ?? tabs[tabs.length - 1] ?? null;
        activeTabId = next ? next.id : null;
      }
      return { tabs, activeTabId };
    });
  },

  updateContent: (id, content) => {
    set((state) => ({ tabs: state.tabs.map((tab) => (tab.id === id ? { ...tab, content } : tab)) }));
  },

  saveTab: async (id) => {
    const tab = get().tabs.find((item) => item.id === id);
    if (!tab || tab.type !== 'file' || tab.readonly || tab.content === undefined) return;
    await saveWorkspaceFile(tab.workspaceId ?? '', tab.path ?? '', tab.content);
    set((state) => ({
      tabs: state.tabs.map((item) => (item.id === id ? { ...item, savedContent: item.content } : item)),
    }));
    // Refresh the explorer/git so the saved change is reflected.
    void useWorkspaceStore.getState().refreshActiveWorkspace();
  },

  requestReveal: (tabId, target) => {
    revealToken += 1;
    set({ reveal: { tabId, token: revealToken, ...(target ?? {}) } });
  },

  setFileActivity: (tabId, activity) => {
    set((state) => {
      const next = { ...state.fileActivities };
      if (activity) next[tabId] = activity;
      else delete next[tabId];
      return { fileActivities: next };
    });
  },

  clearFileActivities: () => set({ fileActivities: {} }),
}));

/** A file tab is dirty when its editable content differs from what was saved. */
export function isTabDirty(tab: WorkbenchTab): boolean {
  return tab.type === 'file' && !tab.readonly && tab.content !== undefined && tab.content !== tab.savedContent;
}
