import { useCallback, useEffect, useRef, useState } from 'react';
import { cn } from '@/lib/utils';
import type { DocBlock } from '@/services/api';
import type { NewReference } from '@/stores/referenceStore';
import { useWorkbenchStore, type WorkbenchTab } from '@/stores/workbenchStore';
import { useDocumentPreview } from './useDocumentPreview';
import { useSelectable } from './useSelectable';
import { CenteredMessage, ErrorView, LimitationBanner } from './RendererChrome';
import { DocxLayoutView } from './DocxLayoutView';

type DocxViewMode = 'layout' | 'structure';

function blockText(block: DocBlock): string {
  if (block.type === 'table' && block.rows) return block.rows.map((row) => row.join(' | ')).join('\n');
  return block.text ?? '';
}

function docDraft(tab: WorkbenchTab, block: DocBlock): NewReference {
  return {
    sourceType: 'doc-block',
    title: `${tab.title} · ${block.type}${block.level ? ` ${block.level}` : ''}`,
    preview: blockText(block).slice(0, 600),
    location: { filePath: tab.path, workspaceId: tab.workspaceId ?? undefined, blockId: block.id, blockType: block.type },
  };
}

/** One DOCX block. Hover pops the floating 回复/引用/复制 toolbar; click pins it. */
function DocBlockView({ tab, block, active }: { tab: WorkbenchTab; block: DocBlock; active: boolean }) {
  const sel = useSelectable(() => docDraft(tab, block), `docx:${tab.id}:${block.id}`);
  const base = cn(
    'cursor-pointer rounded-md px-2 py-1 transition-colors',
    active ? 'bg-primary/12 ring-1 ring-primary/40' : 'hover:bg-white/[0.045]',
  );

  if (block.type === 'heading') {
    const size = block.level === 1 ? 'text-[20px]' : block.level === 2 ? 'text-[17px]' : 'text-[15px]';
    return (
      <div data-block-id={block.id} {...sel} className={cn(base, 'text-foreground')}>
        <span className={cn(size, 'font-semibold')}>{block.text}</span>
      </div>
    );
  }
  if (block.type === 'list_item') {
    return (
      <div data-block-id={block.id} {...sel} className={cn(base, 'flex gap-2 text-[14px] text-foreground-muted')}>
        <span className="text-foreground-subtle">•</span>
        <span>{block.text}</span>
      </div>
    );
  }
  if (block.type === 'table' && block.rows) {
    return (
      <div data-block-id={block.id} {...sel} className={base}>
        <table className="w-full border-collapse text-[12.5px]">
          <tbody>
            {block.rows.map((row, ri) => (
              <tr key={ri}>
                {row.map((cell, ci) => (
                  <td key={ci} className="border border-border px-2 py-1 text-foreground-muted">{cell}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }
  return (
    <div data-block-id={block.id} {...sel} className={cn(base, 'text-[14px] leading-6 text-foreground-muted')}>
      {block.text}
    </div>
  );
}

export function DocxRenderer({ tab }: { tab: WorkbenchTab }) {
  const { data, loading } = useDocumentPreview(tab.workspaceId, tab.path);
  const [mode, setMode] = useState<DocxViewMode>('layout');
  const [layoutError, setLayoutError] = useState<string | null>(null);
  const [revealedId, setRevealedId] = useState<string | null>(null);
  const reveal = useWorkbenchStore((s) => (s.reveal && s.reveal.tabId === tab.id ? s.reveal : null));
  const containerRef = useRef<HTMLDivElement>(null);

  /** Layout render failed → fall back to Structure with a small notice. */
  const handleLayoutError = useCallback((message: string) => {
    setLayoutError(message);
    setMode('structure');
  }, []);

  useEffect(() => {
    if (!reveal?.blockId) return;
    // reveal/jump only lands on the Structure block list — auto-switch first,
    // then this effect re-runs (mode in deps) with the list in the DOM.
    if (mode === 'layout') {
      setMode('structure');
      return;
    }
    if (!containerRef.current) return;
    const el = containerRef.current.querySelector(`[data-block-id="${reveal.blockId}"]`);
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'center' });
      el.classList.add('ref-flash');
      window.setTimeout(() => el.classList.remove('ref-flash'), 1600);
      setRevealedId(reveal.blockId);
    }
  }, [reveal, mode, data]);

  const banner = layoutError
    ? `版式渲染失败（${layoutError}），已切换到结构视图。悬停或点击段落即可回复 / 引用。`
    : 'DOCX 预览与引用已支持；悬停或点击段落即可回复 / 引用。直接写入由后续 artifact 工具处理，不会静默修改原文件。';

  return (
    <div className="flex h-full min-h-0 flex-col bg-surface">
      <div className="relative flex h-[42px] shrink-0 items-center gap-2.5 border-b border-border px-3.5">
        <span className="truncate text-[12px] font-medium text-foreground">{tab.title}</span>
        <div className="h-4 w-px shrink-0 bg-border" />
        <div className="flex gap-0.5 rounded-[7px] bg-white/[0.05] p-0.5">
          <button
            type="button"
            onClick={() => setMode('layout')}
            className={cn(
              'rounded-[5px] px-2.5 py-1 text-[11px] transition-colors',
              mode === 'layout' ? 'bg-white/[0.11] font-semibold text-foreground' : 'text-foreground-muted hover:text-foreground',
            )}
          >
            版式
          </button>
          <button
            type="button"
            onClick={() => {
              setLayoutError(null);
              setMode('structure');
            }}
            className={cn(
              'rounded-[5px] px-2.5 py-1 text-[11px] transition-colors',
              mode === 'structure' ? 'bg-white/[0.11] font-semibold text-foreground' : 'text-foreground-muted hover:text-foreground',
            )}
          >
            结构
          </button>
        </div>
        {mode === 'structure' && !loading && data?.blocks && (
          <span className="ml-auto shrink-0 font-mono-code text-[9.5px] tracking-wide text-foreground-subtle">{data.blocks.length} 节点</span>
        )}
      </div>

      {mode === 'layout' ? (
        <DocxLayoutView workspaceId={tab.workspaceId} path={tab.path} onError={handleLayoutError} />
      ) : loading ? (
        <CenteredMessage spinning>解析 DOCX…</CenteredMessage>
      ) : !data?.success || !data.blocks ? (
        <ErrorView message={data?.error?.message || '无法解析 DOCX 文档'} />
      ) : (
        <>
          <LimitationBanner text={banner} />
          <div
            ref={containerRef}
            data-quote-source="doc-block"
            data-quote-file={tab.path}
            data-quote-ws={tab.workspaceId ?? undefined}
            className="min-h-0 flex-1 overflow-auto bg-[#0D0E10] px-6 py-5"
          >
            <div className="mx-auto max-w-[720px] space-y-2.5">
              {data.blocks.length === 0 && <div className="text-[12px] text-foreground-subtle">空文档或无可提取内容。</div>}
              {data.blocks.map((block) => (
                <DocBlockView key={block.id} tab={tab} block={block} active={block.id === revealedId} />
              ))}
            </div>
          </div>
          <div className="flex h-[30px] shrink-0 items-center border-t border-border bg-surface px-3.5 font-mono-code text-[9.5px] tracking-wide text-foreground-subtle">
            <span>悬停任意段落可直接引用到对话</span>
          </div>
        </>
      )}
    </div>
  );
}
