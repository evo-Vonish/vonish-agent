import { create } from 'zustand';
import type { DesignAnchor, PropDefinition } from '@/lib/designRuntime';
import { ensureDesignIds } from '@/lib/designRuntime';

/**
 * The four operational views over ONE shared design-artifact.
 * These are NOT separate pages/routes — switching only swaps the toolbar
 * highlight + light chrome (comment popover / tweaks dropdown / edit overlay);
 * the canvas content is identical.
 */
export type DesignMode = 'comment' | 'tweaks' | 'edit' | 'present';

/** How the current presentation is displayed; 'newWindow' never lives in this
 * store — a new window boots its own store via the ?designPresent URL param. */
export type PresentSurface = 'window' | 'fullscreen';

/** An anchored piece of feedback living on a page. */
export interface DesignComment {
  id: string;
  anchor: DesignAnchor | null;
  text: string;
  createdAt: number;
  status: 'sent' | 'resolved';
}

export interface DesignPage {
  id: string;
  title: string;
  createdAt: number;
  updatedAt: number;
  /** Imported/generated page source; the canvas renders it in a sandboxed iframe. */
  html?: string;
  /** Bumped by Edit-save / Save-as-defaults — the artifact's revision counter. */
  revision: number;
  /** Workspace origin for agent-generated pages (e.g. "outputs/landing.html").
   * Same path re-delivered = same page updated — stable delivery identity. */
  sourcePath?: string;
  /** modified_at of the workspace file at last sync (skip unchanged files). */
  sourceMtime?: string;
  /** Fingerprint of the RAW workspace file content at last load — dedupes the
   * push (open_artifact) and pull (turn-end sync) delivery channels so the
   * same content never double-bumps the revision. */
  sourceDigest?: string;
  /** Current tweak values overriding the page's declared defaults. */
  propValues?: Record<string, unknown>;
  /** Anchored comments (sent history + resolution state). */
  comments?: DesignComment[];
  // Turn/Option fork model — fields reserved now, UI in a later phase.
  turnId?: string;
  optionId?: string;
  parentPageId?: string;
}

/** A single page's inventory line for the ephemeral design-turn note. Field
 * names are the on-the-wire contract the backend renders verbatim. */
export interface DesignPageInfo {
  id: string;
  title: string;
  updated_at: number;
  has_html: boolean;
  html_bytes: number;
  revision: number;
}

/** The user's current primary work location + live selection — the replaceable
 * singleton context block (rebuilt fresh every send, never appended). */
export interface DesignActiveContext {
  page_id: string | null;
  title: string | null;
  revision: number | null;
  design_mode: DesignMode;
  selection: {
    design_id: string | null;
    tag: string;
    dom_path: string;
    text: string;
  } | null;
}

/** What one send-turn drains from the design workspace: the full page
 * inventory plus the queued events/imports that describe what the user just
 * did. `imports` carries only ids — the html is looked up from `pages` at
 * upload time so large source is never duplicated into the queue. */
export interface DesignTurnContext {
  pages: DesignPageInfo[];
  active_page_id: string | null;
  active: DesignActiveContext;
  events: string[];
  imports: { pageId: string; fileName: string }[];
}

/** Pages are client-local scaffold state for now (localStorage); backend
 * persistence arrives with the real design-artifact pipeline. */
const PAGES_STORAGE_KEY = 'vonish.design.pages.v1';

function makePageId(): string {
  return `page_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;
}

function makeCommentId(): string {
  return `cm_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
}

/** Cheap stable fingerprint (djb2) of raw delivered content. */
function digestString(value: string): string {
  let hash = 5381;
  for (let i = 0; i < value.length; i += 1) {
    hash = ((hash << 5) + hash + value.charCodeAt(i)) | 0;
  }
  return `${value.length.toString(36)}:${(hash >>> 0).toString(36)}`;
}

function defaultPages(): DesignPage[] {
  const now = Date.now();
  return [{ id: makePageId(), title: '设计裁决画布', createdAt: now, updatedAt: now, revision: 1 }];
}

function loadPages(): { pages: DesignPage[]; activePageId: string | null } {
  try {
    const raw = localStorage.getItem(PAGES_STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw) as { pages?: DesignPage[]; activePageId?: string | null };
      const pages = Array.isArray(parsed.pages)
        ? parsed.pages
            .filter((p) => p && typeof p.id === 'string' && typeof p.title === 'string')
            // legacy rows predate the revision counter
            .map((p) => ({ ...p, revision: typeof p.revision === 'number' ? p.revision : 1 }))
        : [];
      if (pages.length > 0) {
        const activePageId = pages.some((p) => p.id === parsed.activePageId)
          ? (parsed.activePageId as string)
          : pages[0].id;
        return { pages, activePageId };
      }
    }
  } catch {
    // corrupted or unavailable storage — fall back to defaults
  }
  const pages = defaultPages();
  return { pages, activePageId: pages[0].id };
}

function persistPages(pages: DesignPage[], activePageId: string | null) {
  try {
    localStorage.setItem(PAGES_STORAGE_KEY, JSON.stringify({ pages, activePageId }));
  } catch {
    // Quota overflow (large imported html) — retry with page metadata only so
    // the page list itself survives reloads; oversized html stays in-memory.
    try {
      const slim = pages.map(({ html: _html, ...rest }) => rest);
      localStorage.setItem(PAGES_STORAGE_KEY, JSON.stringify({ pages: slim, activePageId }));
    } catch {
      // storage unavailable — state stays in-memory only
    }
  }
}

interface DesignState {
  activeDesignMode: DesignMode;
  /** null when not presenting. */
  presentSurface: PresentSurface | null;
  /** Mode restored when a presentation ends. */
  lastEditMode: Exclude<DesignMode, 'present'>;
  pages: DesignPage[];
  activePageId: string | null;
  /** Bumped by the toolbar refresh button; canvas consumers key a reload/pulse on it. */
  canvasRefreshToken: number;
  /** Human-readable Chinese lines describing this turn's workspace actions
   * (new/duplicate page, edit saves, checkpoint findings…). Drained + cleared
   * each send; never persisted. */
  pendingEvents: string[];
  /** Imports awaiting upload on the next send. Only ids are queued — the html
   * is read back from `pages` at send time, so it is never duplicated here.
   * Not persisted. */
  pendingImports: { pageId: string; fileName: string }[];
  /** Prop schema of the LIVE canvas page, as reported by the runtime's
   * design:ready message (empty = page declares no tweakables). */
  propSchema: PropDefinition[];
  /** The element currently selected on the canvas (comment/edit modes). */
  selectedAnchor: DesignAnchor | null;
  /** True while an Edit session has unsaved live patches in the iframe. */
  editDirty: boolean;

  setDesignMode: (mode: DesignMode) => void;
  enterPresent: (surface: PresentSurface) => void;
  exitPresent: () => void;
  addPage: (title?: string) => DesignPage;
  importPage: (title: string, html: string, fileName?: string) => DesignPage;
  /** Load/refresh a page from an agent-written workspace file (generation →
   * canvas link). Keyed by sourcePath: new path = new page (auto-selected),
   * known path = update that page (revision bump + canvas reload if active).
   * Queues a confirming [工作区事件] line; never queues an import upload. */
  upsertWorkspacePage: (params: {
    sourcePath: string;
    title: string;
    html: string;
    mtime?: string;
  }) => { page: DesignPage; created: boolean };
  duplicatePage: (id: string) => DesignPage | null;
  renamePage: (id: string, title: string) => void;
  deletePage: (id: string) => void;
  selectPage: (id: string) => void;
  refreshCanvas: () => void;
  setPropSchema: (defs: PropDefinition[]) => void;
  /** Persist a (host-validated) tweak value for the page. Does not bump revision. */
  setPropValue: (pageId: string, name: string, value: unknown) => void;
  resetPropValues: (pageId: string) => void;
  /** Replace a page's source (Edit-save / Save-as-defaults). Optionally bumps
   * the revision counter and queues a workspace event line. */
  updatePageHtml: (pageId: string, html: string, opts?: { bumpRevision?: boolean; event?: string }) => void;
  setSelectedAnchor: (anchor: DesignAnchor | null) => void;
  setEditDirty: (dirty: boolean) => void;
  addComment: (pageId: string, comment: { anchor: DesignAnchor | null; text: string }) => DesignComment | null;
  resolveComment: (pageId: string, commentId: string) => void;
  /** Queue a workspace event line for the next design send (comment anchors,
   * checkpoint packets, edit summaries…). */
  queueEvent: (text: string) => void;
  /** Snapshot the page inventory + queued events/imports for the current send
   * turn, then clear the queues. Returns the wire-shaped payload. */
  drainDesignTurnContext: () => DesignTurnContext;
}

export const useDesignStore = create<DesignState>((set, get) => {
  const initial = loadPages();
  const apply = (pages: DesignPage[], activePageId: string | null) => {
    persistPages(pages, activePageId);
    set({ pages, activePageId });
  };
  return {
    activeDesignMode: 'comment',
    presentSurface: null,
    lastEditMode: 'comment',
    pages: initial.pages,
    activePageId: initial.activePageId,
    canvasRefreshToken: 0,
    pendingEvents: [],
    pendingImports: [],
    propSchema: [],
    selectedAnchor: null,
    editDirty: false,
    setDesignMode: (mode) => {
      if (mode === 'present') {
        get().enterPresent('window');
        return;
      }
      set({ activeDesignMode: mode, lastEditMode: mode, presentSurface: null });
    },
    enterPresent: (surface) => {
      const current = get().activeDesignMode;
      set({
        activeDesignMode: 'present',
        presentSurface: surface,
        lastEditMode: current === 'present' ? get().lastEditMode : current,
      });
    },
    exitPresent: () =>
      set((s) => ({ activeDesignMode: s.lastEditMode, presentSurface: null })),
    addPage: (title = '未命名页面') => {
      const now = Date.now();
      const page: DesignPage = { id: makePageId(), title, createdAt: now, updatedAt: now, revision: 1 };
      apply([page, ...get().pages], page.id);
      set((s) => ({
        pendingEvents: [...s.pendingEvents, `用户新建了空白页面「${title}」(id=${page.id})。`],
      }));
      return page;
    },
    importPage: (title, html, fileName) => {
      const now = Date.now();
      // Persist stable element ids INTO the source once, at import — anchors
      // must survive reloads (DESIGN DECISION: ids live in the document).
      const page: DesignPage = {
        id: makePageId(),
        title,
        createdAt: now,
        updatedAt: now,
        html: ensureDesignIds(html),
        revision: 1,
      };
      apply([page, ...get().pages], page.id);
      // The import event line is composed at send time (after the source file is
      // uploaded and its saved path is known), so only queue the id + file name here.
      set((s) => ({
        pendingImports: [
          ...s.pendingImports,
          { pageId: page.id, fileName: fileName ?? `${title}.html` },
        ],
      }));
      return page;
    },
    upsertWorkspacePage: ({ sourcePath, title, html, mtime }) => {
      const state = get();
      const existing = state.pages.find((p) => p.sourcePath === sourcePath);
      const digest = digestString(html);
      // Same content re-delivered (push + pull channels overlap, or the agent
      // rewrote an identical file) → just reconcile the mtime bookkeeping;
      // no revision bump, no reload, no event.
      if (existing && existing.sourceDigest === digest) {
        if (mtime && existing.sourceMtime !== mtime) {
          apply(
            state.pages.map((p) => (p.id === existing.id ? { ...p, sourceMtime: mtime } : p)),
            state.activePageId,
          );
        }
        return { page: existing, created: false };
      }
      const instrumented = ensureDesignIds(html);
      if (existing) {
        const revision = existing.revision + 1;
        const pages = state.pages.map((p) =>
          p.id === existing.id
            ? {
                ...p,
                html: instrumented,
                updatedAt: Date.now(),
                revision,
                sourceMtime: mtime,
                sourceDigest: digest,
              }
            : p,
        );
        apply(pages, state.activePageId);
        set((s) => ({
          pendingEvents: [
            ...s.pendingEvents,
            `系统已将 ${sourcePath} 的新版本装载到画布页面「${existing.title}」(修订 ${revision})。`,
          ],
          // The frozen canvas doc only reloads on page switch / refresh — force
          // a reload when the updated page is the one on screen.
          ...(s.activePageId === existing.id
            ? { canvasRefreshToken: s.canvasRefreshToken + 1, selectedAnchor: null, editDirty: false }
            : {}),
        }));
        return { page: { ...existing, html: instrumented, revision }, created: false };
      }
      const now = Date.now();
      const page: DesignPage = {
        id: makePageId(),
        title,
        createdAt: now,
        updatedAt: now,
        html: instrumented,
        revision: 1,
        sourcePath,
        sourceMtime: mtime,
        sourceDigest: digest,
      };
      // new delivery lands on screen immediately
      apply([page, ...state.pages], page.id);
      set((s) => ({
        pendingEvents: [
          ...s.pendingEvents,
          `系统已将 agent 生成的 ${sourcePath} 装载为画布新页面「${title}」(id=${page.id})并置为当前页。`,
        ],
        selectedAnchor: null,
        editDirty: false,
      }));
      return { page, created: true };
    },
    duplicatePage: (id) => {
      const pages = [...get().pages];
      const at = pages.findIndex((p) => p.id === id);
      if (at === -1) return null;
      const source = pages[at];
      const now = Date.now();
      const page: DesignPage = {
        ...source,
        id: makePageId(),
        title: `${source.title} copy`,
        createdAt: now,
        updatedAt: now,
        revision: 1,
        comments: undefined,
        parentPageId: source.id,
      };
      // the copy sits directly above its source, matching the reference UI
      pages.splice(at, 0, page);
      apply(pages, page.id);
      set((s) => ({
        pendingEvents: [
          ...s.pendingEvents,
          `用户复制页面「${source.title}」→「${page.title}」(id=${page.id})。`,
        ],
      }));
      return page;
    },
    renamePage: (id, title) => {
      const trimmed = title.trim();
      if (!trimmed) return;
      const pages = get().pages.map((p) =>
        p.id === id ? { ...p, title: trimmed, updatedAt: Date.now() } : p,
      );
      apply(pages, get().activePageId);
    },
    deletePage: (id) => {
      let pages = get().pages.filter((p) => p.id !== id);
      // a project always keeps at least one page
      if (pages.length === 0) pages = defaultPages();
      let activePageId = get().activePageId;
      if (!pages.some((p) => p.id === activePageId)) activePageId = pages[0].id;
      apply(pages, activePageId);
    },
    selectPage: (id) => {
      if (!get().pages.some((p) => p.id === id)) return;
      // Switching the work location invalidates the live selection + schema
      // (the canvas remounts and the new page's runtime re-reports).
      set({ selectedAnchor: null, propSchema: [], editDirty: false });
      apply(get().pages, id);
    },
    refreshCanvas: () =>
      set((s) => ({
        canvasRefreshToken: s.canvasRefreshToken + 1,
        selectedAnchor: null,
        editDirty: false,
      })),
    setPropSchema: (defs) => set({ propSchema: defs }),
    setPropValue: (pageId, name, value) => {
      const pages = get().pages.map((p) =>
        p.id === pageId ? { ...p, propValues: { ...(p.propValues ?? {}), [name]: value } } : p,
      );
      apply(pages, get().activePageId);
    },
    resetPropValues: (pageId) => {
      const pages = get().pages.map((p) => (p.id === pageId ? { ...p, propValues: {} } : p));
      apply(pages, get().activePageId);
    },
    updatePageHtml: (pageId, html, opts) => {
      const pages = get().pages.map((p) =>
        p.id === pageId
          ? {
              ...p,
              html,
              updatedAt: Date.now(),
              revision: opts?.bumpRevision ? p.revision + 1 : p.revision,
            }
          : p,
      );
      apply(pages, get().activePageId);
      if (opts?.event) {
        set((s) => ({ pendingEvents: [...s.pendingEvents, opts.event as string] }));
      }
    },
    setSelectedAnchor: (anchor) => set({ selectedAnchor: anchor }),
    setEditDirty: (dirty) => set({ editDirty: dirty }),
    addComment: (pageId, comment) => {
      if (!comment.text.trim()) return null;
      const entry: DesignComment = {
        id: makeCommentId(),
        anchor: comment.anchor,
        text: comment.text.trim(),
        createdAt: Date.now(),
        status: 'sent',
      };
      const pages = get().pages.map((p) =>
        p.id === pageId ? { ...p, comments: [...(p.comments ?? []), entry] } : p,
      );
      apply(pages, get().activePageId);
      return entry;
    },
    resolveComment: (pageId, commentId) => {
      const pages = get().pages.map((p) =>
        p.id === pageId
          ? {
              ...p,
              comments: (p.comments ?? []).map((c) =>
                c.id === commentId ? { ...c, status: 'resolved' as const } : c,
              ),
            }
          : p,
      );
      apply(pages, get().activePageId);
    },
    queueEvent: (text) => set((s) => ({ pendingEvents: [...s.pendingEvents, text] })),
    drainDesignTurnContext: () => {
      const { pages, activePageId, pendingEvents, pendingImports, activeDesignMode, selectedAnchor } = get();
      const activePage = pages.find((p) => p.id === activePageId) ?? null;
      const context: DesignTurnContext = {
        pages: pages.map((page) => ({
          id: page.id,
          title: page.title,
          updated_at: page.updatedAt,
          has_html: Boolean(page.html),
          html_bytes: page.html?.length ?? 0,
          revision: page.revision,
        })),
        active_page_id: activePageId,
        active: {
          page_id: activePage?.id ?? null,
          title: activePage?.title ?? null,
          revision: activePage?.revision ?? null,
          design_mode: activeDesignMode,
          selection: selectedAnchor
            ? {
                design_id: selectedAnchor.designId,
                tag: selectedAnchor.tag,
                dom_path: selectedAnchor.domPath,
                text: selectedAnchor.text,
              }
            : null,
        },
        events: pendingEvents,
        imports: pendingImports,
      };
      set({ pendingEvents: [], pendingImports: [] });
      return context;
    },
  };
});
