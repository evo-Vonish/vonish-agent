import { useEffect, useRef, useState } from 'react';
import { renderAsync } from 'docx-preview';
import { readWorkspaceFile } from '@/services/api';
import { useWorkbenchStore } from '@/stores/workbenchStore';
import { CenteredMessage } from './RendererChrome';

/**
 * Raw .docx bytes cache, keyed by workspace:path:refresh (same invalidation
 * scheme as useDocumentPreview — artifactRefresh bumps when the file is
 * regenerated). Avoids re-downloading on tab switches / keep-alive remounts.
 */
const bytesCache = new Map<string, ArrayBuffer>();

function base64ToArrayBuffer(b64: string): ArrayBuffer {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return bytes.buffer;
}

/**
 * Neutral-backdrop overrides for docx-preview output. Pages (section.docx)
 * keep their own white background for fidelity; only the wrapper chrome is
 * restyled to sit on the app's dark surface. `safe center` keeps wide pages
 * reachable via horizontal scroll instead of clipping the left edge.
 */
const HOST_CSS = `
.docx-layout-host .docx-wrapper {
  background: transparent !important;
  padding: 28px 16px !important;
  align-items: safe center !important;
}
.docx-layout-host .docx-wrapper > section.docx {
  box-shadow: 0 14px 34px rgba(0, 0, 0, 0.4) !important;
  margin-bottom: 24px !important;
}
`;

/** Strip active content from docx-preview output (runs in the parent SPA origin). */
function sanitizeDocxHost(host: HTMLElement): void {
  host.querySelectorAll('script, iframe, object, embed, link[rel="import"]').forEach((el) => {
    el.remove();
  });
  host.querySelectorAll('*').forEach((node) => {
    const el = node as HTMLElement;
    for (const attr of Array.from(el.attributes)) {
      if (/^on/i.test(attr.name)) {
        el.removeAttribute(attr.name);
      }
    }
  });
  host.querySelectorAll('a[href]').forEach((anchor) => {
    const href = (anchor.getAttribute('href') || '').trim();
    if (!/^(https?:|mailto:|#)/i.test(href)) {
      anchor.removeAttribute('href');
    }
  });
}

/**
 * 版式 (Layout) mode: client-side faithful rendering of the original .docx via
 * docx-preview — real pagination, fonts, colors, inline images, tables.
 * On any failure it reports upward so DocxRenderer can fall back to 结构 mode.
 */
export function DocxLayoutView({
  workspaceId,
  path,
  onError,
}: {
  workspaceId: string | null | undefined;
  path: string | undefined;
  onError: (message: string) => void;
}) {
  const refreshKey = useWorkbenchStore((s) => s.artifactRefresh[`${workspaceId ?? ''}:${path}`] ?? 0);
  const cacheKey = `${workspaceId ?? ''}:${path}:${refreshKey}`;
  const hostRef = useRef<HTMLDivElement>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!workspaceId || !path) {
      onError('缺少工作区信息，无法加载原始文件');
      return;
    }
    let alive = true;
    setLoading(true);
    (async () => {
      let buf = bytesCache.get(cacheKey);
      if (!buf) {
        const res = await readWorkspaceFile(workspaceId, path);
        if (res.encoding !== 'base64') throw new Error('文件内容不是二进制格式');
        buf = base64ToArrayBuffer(res.content);
        bytesCache.set(cacheKey, buf);
      }
      if (!alive || !hostRef.current) return;
      hostRef.current.innerHTML = '';
      await renderAsync(buf, hostRef.current, undefined, {
        inWrapper: true,
        breakPages: true,
        ignoreLastRenderedPageBreak: false,
        renderHeaders: true,
        renderFooters: true,
        useBase64URL: true, // data URIs instead of blob URLs — nothing to revoke on unmount
      });
      sanitizeDocxHost(hostRef.current);
      if (alive) setLoading(false);
    })().catch((err: unknown) => {
      if (alive) onError(err instanceof Error ? err.message : '版式渲染失败');
    });
    return () => {
      alive = false;
    };
  }, [cacheKey, workspaceId, path, onError]);

  return (
    <div className="relative min-h-0 flex-1 overflow-auto bg-[#0D0E10]">
      <style>{HOST_CSS}</style>
      {loading && (
        <div className="absolute inset-0 z-10 bg-[#0D0E10]">
          <CenteredMessage spinning>渲染版式预览…</CenteredMessage>
        </div>
      )}
      <div ref={hostRef} className="docx-layout-host" />
    </div>
  );
}
