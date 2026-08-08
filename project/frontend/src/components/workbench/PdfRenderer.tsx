import { useEffect, useRef, useState } from 'react';
import { ChevronLeft, ChevronRight, ZoomIn, ZoomOut } from 'lucide-react';
import { cn } from '@/lib/utils';
import { getDocumentPage, type PdfBlock, type PdfPageInfo, type PdfPageResult } from '@/services/api';
import type { NewReference } from '@/stores/referenceStore';
import { useWorkbenchStore, type WorkbenchTab } from '@/stores/workbenchStore';
import { useUIStore } from '@/stores/uiStore';
import { useDocumentPreview } from './useDocumentPreview';
import { useSelectable } from './useSelectable';
import { CenteredMessage, ErrorView } from './RendererChrome';

function pdfDraft(tab: WorkbenchTab, page: number, block: PdfBlock): NewReference {
  return {
    sourceType: 'pdf-selection',
    title: `${tab.title} · P${page + 1}`,
    preview: block.text.slice(0, 600),
    location: {
      filePath: tab.path,
      workspaceId: tab.workspaceId ?? undefined,
      pageIndex: page,
      blockId: block.id,
      bbox: block.bbox as [number, number, number, number],
    },
  };
}

/** One PDF text-block bbox overlay. Hover pops the floating 回复/引用/复制 toolbar; click pins it. */
function PdfBlockOverlay({
  tab,
  page,
  block,
  width,
  height,
  active,
}: {
  tab: WorkbenchTab;
  page: number;
  block: PdfBlock;
  width: number;
  height: number;
  active: boolean;
}) {
  const sel = useSelectable(() => pdfDraft(tab, page, block), `pdf:${tab.id}:${block.id}`);
  const [x0, y0, x1, y1] = block.bbox;
  const W = width || 1;
  const H = height || 1;
  return (
    <div
      {...sel}
      data-block-id={block.id}
      title={block.text.slice(0, 120)}
      className={cn(
        'absolute cursor-pointer rounded-sm transition-colors',
        active ? 'bg-primary/25 ring-1 ring-primary/70' : 'hover:bg-primary/10',
      )}
      style={{
        left: `${(x0 / W) * 100}%`,
        top: `${(y0 / H) * 100}%`,
        width: `${((x1 - x0) / W) * 100}%`,
        height: `${((y1 - y0) / H) * 100}%`,
      }}
    />
  );
}

export function PdfRenderer({ tab }: { tab: WorkbenchTab }) {
  const isMobile = useUIStore((s) => s.isMobile);
  const { data, loading } = useDocumentPreview(tab.workspaceId, tab.path);
  const [page, setPage] = useState(0);
  const [zoom, setZoom] = useState(1.3);
  const [img, setImg] = useState<string | null>(null);
  const [imgLoading, setImgLoading] = useState(false);
  const [revealedId, setRevealedId] = useState<string | null>(null);
  const reveal = useWorkbenchStore((s) => (s.reveal && s.reveal.tabId === tab.id ? s.reveal : null));
  const pageRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (reveal?.pageIndex != null) {
      setPage(reveal.pageIndex);
      setRevealedId(reveal.blockId ?? null);
    }
  }, [reveal]);

  useEffect(() => {
    if (!revealedId || !pageRef.current) return;
    const el = pageRef.current.querySelector(`[data-block-id="${revealedId}"]`);
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'center' });
      el.classList.add('ref-flash');
      window.setTimeout(() => el.classList.remove('ref-flash'), 1600);
    }
  }, [revealedId, img]);

  useEffect(() => {
    let alive = true;
    if (!tab.workspaceId || !tab.path || !data?.success) return;
    setImgLoading(true);
    getDocumentPage(tab.workspaceId, tab.path, page, 2)
      .then((res: PdfPageResult) => {
        if (!alive) return;
        setImg(res.success ? res.image ?? null : null);
        setImgLoading(false);
      })
      .catch(() => {
        if (alive) {
          setImg(null);
          setImgLoading(false);
        }
      });
    return () => {
      alive = false;
    };
  }, [tab.workspaceId, tab.path, page, data?.success]);

  if (loading) return <CenteredMessage spinning>解析 PDF…</CenteredMessage>;
  if (!data?.success || !data.pages) return <ErrorView message={data?.error?.message || '无法解析 PDF'} />;

  const pageCount = data.pageCount ?? data.pages.length;
  const pageInfo: PdfPageInfo | undefined = data.pages[page];
  const displayWidth = (pageInfo?.width ?? 600) * zoom;

  return (
    <div className="flex h-full min-h-0 flex-col bg-surface">
      <div className={cn('flex shrink-0 items-center gap-1.5 overflow-x-auto border-b border-border', isMobile ? 'h-12 px-2' : 'h-[42px] px-3.5')}>
        <span className="truncate text-[12px] font-medium text-foreground">{tab.title}</span>
        <div className="h-4 w-px shrink-0 bg-border" />
        <button
          onClick={() => setPage((p) => Math.max(0, p - 1))}
          disabled={page <= 0}
          title="上一页"
          className={cn('flex shrink-0 items-center justify-center rounded-md text-foreground-muted transition-colors hover:bg-white/[0.06] hover:text-foreground disabled:opacity-30 disabled:hover:bg-transparent disabled:hover:text-foreground-muted', isMobile ? 'h-10 w-10' : 'h-[26px] w-[26px]')}
        >
          <ChevronLeft className="h-4 w-4" />
        </button>
        <span className="shrink-0 font-mono-code text-[11px] text-foreground-muted">
          {page + 1}<span className="text-foreground-subtle"> / {pageCount}</span>
        </span>
        <button
          onClick={() => setPage((p) => Math.min(pageCount - 1, p + 1))}
          disabled={page >= pageCount - 1}
          title="下一页"
          className={cn('flex shrink-0 items-center justify-center rounded-md text-foreground-muted transition-colors hover:bg-white/[0.06] hover:text-foreground disabled:opacity-30 disabled:hover:bg-transparent disabled:hover:text-foreground-muted', isMobile ? 'h-10 w-10' : 'h-[26px] w-[26px]')}
        >
          <ChevronRight className="h-4 w-4" />
        </button>
        <div className="ml-auto" />
        <button
          onClick={() => setZoom((z) => Math.max(0.6, +(z - 0.15).toFixed(2)))}
          title="缩小"
          className={cn('flex shrink-0 items-center justify-center rounded-md text-foreground-muted transition-colors hover:bg-white/[0.06] hover:text-foreground', isMobile ? 'h-10 w-10' : 'h-[26px] w-[26px]')}
        >
          <ZoomOut className="h-4 w-4" />
        </button>
        <span className="w-10 shrink-0 text-center font-mono-code text-[10.5px] text-foreground-muted">{Math.round(zoom * 100)}%</span>
        <button
          onClick={() => setZoom((z) => Math.min(3, +(z + 0.15).toFixed(2)))}
          title="放大"
          className={cn('flex shrink-0 items-center justify-center rounded-md text-foreground-muted transition-colors hover:bg-white/[0.06] hover:text-foreground', isMobile ? 'h-10 w-10' : 'h-[26px] w-[26px]')}
        >
          <ZoomIn className="h-4 w-4" />
        </button>
      </div>

      <div className="min-h-0 flex-1 overflow-auto bg-[#0D0E10] p-2 sm:p-4">
        <div ref={pageRef} className="relative mx-auto bg-white shadow-[0_14px_34px_rgba(0,0,0,0.4)]" style={{ width: displayWidth }}>
          {img ? (
            <img src={img} alt={`page ${page + 1}`} className="block w-full" />
          ) : (
            <div className="flex aspect-[1/1.3] items-center justify-center text-[12px] text-foreground-subtle">{imgLoading ? '渲染中…' : '无法渲染该页'}</div>
          )}
          {pageInfo?.blocks.map((b) => (
            <PdfBlockOverlay
              key={b.id}
              tab={tab}
              page={page}
              block={b}
              width={pageInfo.width}
              height={pageInfo.height}
              active={b.id === revealedId}
            />
          ))}
        </div>
      </div>

      <div className="flex h-[30px] shrink-0 items-center gap-2.5 border-t border-border bg-surface px-3.5 font-mono-code text-[9.5px] tracking-wide text-foreground-subtle">
        <span>悬停或点击文本块以回复 / 引用</span>
        <div className="ml-auto" />
        {tab.size !== undefined && <span>PDF</span>}
      </div>
    </div>
  );
}
