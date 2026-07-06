import { useEffect, useRef, useState } from 'react';
import { cn } from '@/lib/utils';
import type { SheetInfo } from '@/services/api';
import type { NewReference } from '@/stores/referenceStore';
import { useSelectionStore } from '@/stores/selectionStore';
import { useWorkbenchStore, type WorkbenchTab } from '@/stores/workbenchStore';
import { useDocumentPreview } from './useDocumentPreview';
import { CenteredMessage, ErrorView, LimitationBanner } from './RendererChrome';

interface CellRange {
  r1: number;
  c1: number;
  r2: number;
  c2: number;
}

function colName(index: number): string {
  let n = index;
  let s = '';
  do {
    s = String.fromCharCode(65 + (n % 26)) + s;
    n = Math.floor(n / 26) - 1;
  } while (n >= 0);
  return s;
}
function a1(r: number, c: number): string {
  return `${colName(c)}${r + 1}`;
}
function norm(r: CellRange): CellRange {
  return { r1: Math.min(r.r1, r.r2), c1: Math.min(r.c1, r.c2), r2: Math.max(r.r1, r.r2), c2: Math.max(r.c1, r.c2) };
}
function rangeStr(r: CellRange): string {
  const n = norm(r);
  return n.r1 === n.r2 && n.c1 === n.c2 ? a1(n.r1, n.c1) : `${a1(n.r1, n.c1)}:${a1(n.r2, n.c2)}`;
}
function parseA1(token: string): { r: number; c: number } | null {
  const m = /^([A-Za-z]+)(\d+)$/.exec(token.trim());
  if (!m) return null;
  let c = 0;
  for (const ch of m[1].toUpperCase()) c = c * 26 + (ch.charCodeAt(0) - 64);
  return { r: parseInt(m[2], 10) - 1, c: c - 1 };
}
function parseRange(s?: string): CellRange | null {
  if (!s) return null;
  const [a, b] = s.split(':');
  const pa = parseA1(a);
  if (!pa) return null;
  const pb = b ? parseA1(b) : pa;
  if (!pb) return null;
  return { r1: pa.r, c1: pa.c, r2: pb.r, c2: pb.c };
}

export function XlsxRenderer({ tab }: { tab: WorkbenchTab }) {
  const { data, loading } = useDocumentPreview(tab.workspaceId, tab.path);
  const [sheetIdx, setSheetIdx] = useState(0);
  const [sel, setSel] = useState<CellRange | null>(null);
  const draggingRef = useRef(false);
  const tableRef = useRef<HTMLTableElement>(null);
  const draftRef = useRef<NewReference | null>(null);
  const origin = `xlsx:${tab.id}`;
  const reveal = useWorkbenchStore((s) => (s.reveal && s.reveal.tabId === tab.id ? s.reveal : null));

  useEffect(() => {
    const up = () => {
      const wasDragging = draggingRef.current;
      draggingRef.current = false;
      if (!wasDragging) return;
      const currentDraft = draftRef.current;
      if (!currentDraft) return;
      const rect = tableRef.current?.getBoundingClientRect() ?? null;
      useSelectionStore.getState().setSelection({ origin, rect, draft: currentDraft, trigger: 'select' });
    };
    window.addEventListener('mouseup', up);
    return () => window.removeEventListener('mouseup', up);
  }, [origin]);

  useEffect(() => {
    if (!data?.success || !data.sheets || !reveal?.sheetName) return;
    const idx = data.sheets.findIndex((s) => s.name === reveal.sheetName);
    if (idx >= 0) setSheetIdx(idx);
    const r = parseRange(reveal.cellRange);
    if (r) setSel(r);
  }, [reveal, data]);

  if (loading) return <CenteredMessage spinning>解析 XLSX…</CenteredMessage>;
  if (!data?.success || !data.sheets || data.sheets.length === 0) return <ErrorView message={data?.error?.message || '无法解析 XLSX'} />;

  const sheet: SheetInfo = data.sheets[Math.min(sheetIdx, data.sheets.length - 1)];
  const colCount = sheet.rows.reduce((m, r) => Math.max(m, r.length), 1);
  const n = sel ? norm(sel) : null;
  const inSel = (r: number, c: number) => (n ? r >= n.r1 && r <= n.r2 && c >= n.c1 && c <= n.c2 : false);

  let draft: NewReference | null = null;
  if (sel) {
    const nn = norm(sel);
    const vals: string[] = [];
    for (let r = nn.r1; r <= nn.r2 && r < sheet.rows.length; r += 1) {
      const row = sheet.rows[r] || [];
      vals.push(row.slice(nn.c1, nn.c2 + 1).join('\t'));
    }
    draft = {
      sourceType: 'sheet-range',
      title: `${tab.title} · ${sheet.name}!${rangeStr(sel)}`,
      preview: vals.join('\n').slice(0, 600),
      location: { filePath: tab.path, workspaceId: tab.workspaceId ?? undefined, sheetName: sheet.name, cellRange: rangeStr(sel) },
    };
  }
  draftRef.current = draft;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <LimitationBanner text="XLSX 预览与引用已支持；AI 编辑将以提议形式呈现（Apply/Reject），不会静默写入。" />
      {/* toolbar: filename-less strip carrying the active A1 range chip */}
      <div className="flex h-[42px] shrink-0 items-center gap-2.5 border-b border-border bg-surface px-3.5">
        <span className="truncate text-[12px] font-medium text-foreground">{sheet.name}</span>
        {sel && (
          <>
            <span className="h-4 w-px shrink-0 bg-border" />
            <span className="shrink-0 rounded-md border border-primary/30 bg-primary/[0.09] px-2.5 py-[3px] font-mono-code text-[11px] text-primary">
              {rangeStr(sel)}
            </span>
          </>
        )}
      </div>
      <div className="min-h-0 flex-1 overflow-auto bg-[#0D0E10]">
        <table ref={tableRef} className="border-collapse select-none text-[11px]">
          <thead>
            <tr>
              <th className="sticky left-0 top-0 z-30 min-w-[70px] border border-border bg-surface-elevated px-1 py-[5px]" />
              {Array.from({ length: colCount }).map((_, c) => (
                <th key={c} className="sticky top-0 z-20 min-w-[70px] border border-border bg-surface px-1 py-[5px] text-center font-mono-code text-[9.5px] font-normal text-foreground-subtle">{colName(c)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {sheet.rows.map((row, r) => (
              <tr key={r}>
                <td className="sticky left-0 z-10 border border-border bg-surface px-1 py-[5px] text-center font-mono-code text-[9.5px] text-foreground-subtle">{r + 1}</td>
                {Array.from({ length: colCount }).map((_, c) => (
                  <td
                    key={c}
                    onMouseDown={(e) => {
                      useSelectionStore.getState().clearOrigin(origin);
                      if (e.shiftKey && sel) setSel({ ...sel, r2: r, c2: c });
                      else { setSel({ r1: r, c1: c, r2: r, c2: c }); draggingRef.current = true; }
                    }}
                    onMouseEnter={() => { if (draggingRef.current) setSel((p) => (p ? { ...p, r2: r, c2: c } : { r1: r, c1: c, r2: r, c2: c })); }}
                    className={cn(
                      'min-w-[70px] max-w-[260px] truncate whitespace-nowrap border border-border px-2.5 py-[5px] text-foreground-muted [font-variant-numeric:tabular-nums]',
                      r === 0 && 'bg-white/[0.03] font-semibold text-foreground',
                      inSel(r, c) && 'bg-primary/[0.14] text-foreground',
                    )}
                  >
                    {row[c] ?? ''}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        {sheet.truncated && <div className="p-2 text-[10.5px] text-border-hover">大表已截断显示（共 {sheet.maxRow} 行 × {sheet.maxCol} 列）。</div>}
      </div>
      {/* bottom sheet tabs, matching the design's tabbed-notebook affordance */}
      <div className="flex h-8 shrink-0 items-center gap-0.5 overflow-x-auto border-t border-border bg-surface px-2.5">
        {data.sheets.map((s, i) => (
          <button
            key={`${s.name}-${i}`}
            onClick={() => { setSheetIdx(i); setSel(null); useSelectionStore.getState().clearOrigin(origin); }}
            className={cn(
              'shrink-0 whitespace-nowrap rounded-t-md px-3.5 py-[5px] text-[11px] transition-colors',
              i === sheetIdx
                ? 'border border-b-0 border-border bg-[#0D0E10] font-semibold text-foreground'
                : 'text-foreground-subtle hover:text-foreground-muted',
            )}
          >
            {s.name}
          </button>
        ))}
      </div>
    </div>
  );
}
