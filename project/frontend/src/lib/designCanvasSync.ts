import { listWorkspaceFiles, readWorkspaceFile } from '@/services/api';
import { useDesignStore } from '@/stores/designStore';

/**
 * Generation → canvas link, two delivery channels over ONE upsert:
 *
 * PUSH — the agent explicitly submits with the core `open_artifact` tool (the
 * same deliverable mechanism the Build surface uses to auto-open Workbench);
 * on the design surface an .html artifact routes HERE instead and lands on the
 * canvas immediately, mid-turn.
 *
 * PULL — after each design-surface turn ends, the workspace's outputs/ is
 * scanned for .html files the agent wrote without announcing (backstop).
 *
 * Both funnel into designStore.upsertWorkspacePage, which binds pages to their
 * workspace path (same path = same page) and dedupes identical content via a
 * digest, so overlapping channels never double-bump a revision.
 */

/** Push channel: load one announced artifact onto the canvas right now. */
export async function loadArtifactPageToCanvas(
  workspaceId: string,
  path: string,
  title?: string,
): Promise<boolean> {
  try {
    const rel = path.replace(/\\/g, '/');
    const read = await readWorkspaceFile(workspaceId, rel);
    if (read.encoding !== 'text' || !read.content.trim()) return false;
    const fileName = rel.split('/').pop() ?? rel;
    const baseName = fileName.replace(/\.[^.]+$/, '');
    useDesignStore.getState().upsertWorkspacePage({
      sourcePath: rel,
      title: title && title !== fileName ? title : baseName || '页面',
      html: read.content,
      // mtime unknown on the push path — the digest guard keeps the later
      // pull pass from re-delivering, and it reconciles the mtime.
      mtime: '',
    });
    return true;
  } catch {
    return false;
  }
}

/** Pull channel: scan outputs/ for delivered/updated .html files. */
export async function syncDesignPagesFromWorkspace(conversationId: string): Promise<void> {
  try {
    const files = await listWorkspaceFiles(conversationId, 'outputs');
    const htmlFiles = files.filter((f) => f.type === 'file' && /\.html?$/i.test(f.name));
    for (const file of htmlFiles) {
      const rel = file.path.replace(/\\/g, '/');
      const sourcePath = rel.startsWith('outputs/') ? rel : `outputs/${rel}`;
      const state = useDesignStore.getState();
      const existing = state.pages.find((p) => p.sourcePath === sourcePath);
      // unchanged since last sync → skip (no content fetch)
      if (existing && existing.sourceMtime && existing.sourceMtime === (file.modified_at ?? '')) {
        continue;
      }
      // never clobber an in-progress edit draft on the visible page
      if (existing && state.editDirty && state.activePageId === existing.id) continue;
      let read: { content: string; encoding: string };
      try {
        read = await readWorkspaceFile(conversationId, sourcePath);
      } catch {
        continue; // deleted mid-sync / transient error — next turn retries
      }
      if (read.encoding !== 'text' || !read.content.trim()) continue;
      useDesignStore.getState().upsertWorkspacePage({
        sourcePath,
        title: file.name.replace(/\.[^.]+$/, ''),
        html: read.content,
        mtime: file.modified_at ?? '',
      });
    }
  } catch {
    // workspace not created yet / offline — nothing to load this turn
  }
}
