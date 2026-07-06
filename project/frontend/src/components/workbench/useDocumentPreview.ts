import { useEffect, useState } from 'react';
import { getDocumentPreview, type DocumentPreviewResult } from '@/services/api';
import { useWorkbenchStore } from '@/stores/workbenchStore';

/**
 * Module-level cache so switching away and back to an office/pdf tab (or a
 * keep-alive remount) does not re-fetch + reparse the whole document. Keyed by
 * workspace:path:refresh — the refresh counter (store.artifactRefresh) bumps when
 * an artifact is regenerated, invalidating the stale entry.
 */
const cache = new Map<string, DocumentPreviewResult>();

/** Fetches a structured document preview (pdf/docx/xlsx/pptx) for a workbench tab. */
export function useDocumentPreview(workspaceId: string | null | undefined, path: string | undefined) {
  const refreshKey = useWorkbenchStore((s) =>
    path ? (s.artifactRefresh[`${workspaceId ?? ''}:${path}`] ?? 0) : 0,
  );
  const cacheKey = `${workspaceId ?? ''}:${path ?? ''}:${refreshKey}`;

  const [data, setData] = useState<DocumentPreviewResult | null>(() => cache.get(cacheKey) ?? null);
  const [loading, setLoading] = useState(() => !cache.has(cacheKey));

  useEffect(() => {
    if (!workspaceId || !path) {
      setLoading(false);
      setData(null);
      return;
    }
    const cached = cache.get(cacheKey);
    if (cached) {
      setData(cached);
      setLoading(false);
      return;
    }
    let alive = true;
    setLoading(true);
    setData(null);
    getDocumentPreview(workspaceId, path)
      .then((res) => {
        if (res.success) cache.set(cacheKey, res); // don't cache transient failures
        if (alive) {
          setData(res);
          setLoading(false);
        }
      })
      .catch(() => {
        if (alive) {
          setData({ success: false, error: { code: 'FETCH_FAILED', message: '加载文档预览失败' } });
          setLoading(false);
        }
      });
    return () => {
      alive = false;
    };
  }, [cacheKey, workspaceId, path]);

  return { data, loading };
}
