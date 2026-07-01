import { useEffect, useRef, useState, type ReactNode } from 'react';
import { ExternalLink, Globe2, Loader2, RefreshCw, ShieldAlert, Zap } from 'lucide-react';
import { cn } from '@/lib/utils';
import { MarkdownRenderer } from '@/components/chat';
import { fetchReaderView, type ReaderView } from '@/services/reader';
import { useWorkbenchStore, type WorkbenchTab } from '@/stores/workbenchStore';

const TIER_LABEL: Record<string, string> = {
  http: 'HTTP',
  render: '浏览器渲染',
  render_browser_runtime: '浏览器渲染',
  stealth: '隐身模式',
};

function hostOf(u: string): string {
  try {
    return new URL(u).hostname || u;
  } catch {
    return u;
  }
}

/**
 * Reader / crawler panel — a Workbench tab that scrapes a URL with our vendored
 * Scrapling backend (POST /api/reader) and shows a clean, ad-stripped reading
 * view. Opened by clicking a web-search result card (or a link in chat). The
 * top-right button opens the original site in a real browser.
 */
export function ReaderRenderer({ tab }: { tab: WorkbenchTab }) {
  const url = tab.readerUrl ?? '';
  const [loading, setLoading] = useState(false);
  const [data, setData] = useState<ReaderView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [render, setRender] = useState(false);
  const [stealth, setStealth] = useState(false);
  const openReaderTab = useWorkbenchStore((s) => s.openReaderTab);
  const reqRef = useRef(0);

  const load = (opts?: { render?: boolean; stealth?: boolean }) => {
    if (!url) return;
    const useRender = opts?.render ?? render;
    const useStealth = opts?.stealth ?? stealth;
    setRender(useRender);
    setStealth(useStealth);
    setLoading(true);
    setError(null);
    const token = ++reqRef.current;
    void fetchReaderView(url, { render: useRender, stealth: useStealth }).then((res) => {
      if (token !== reqRef.current) return;
      setData(res);
      setError(res.success ? null : res.error || '无法读取此页面。');
      setLoading(false);
    });
  };

  // (Re)load whenever the tab's URL changes.
  useEffect(() => {
    setData(null);
    setError(null);
    setRender(false);
    setStealth(false);
    reqRef.current += 1;
    if (!url) return;
    const token = reqRef.current;
    setLoading(true);
    void fetchReaderView(url, { render: false, stealth: false }).then((res) => {
      if (token !== reqRef.current) return;
      setData(res);
      setError(res.success ? null : res.error || '无法读取此页面。');
      setLoading(false);
    });
  }, [url]);

  const externalLinks = (data?.links ?? []).filter((l) => l.external);
  const host = hostOf(data?.final_url || url);

  return (
    <div className="flex h-full min-h-0 flex-col bg-[#141210]">
      {/* Toolbar */}
      <div className="flex shrink-0 items-center gap-1.5 border-b border-white/[0.06] px-3 py-2">
        <Globe2 className="h-3.5 w-3.5 shrink-0 text-[#7a756f]" />
        <div className="min-w-0 flex-1 truncate text-[12px] text-[#c9c4be]" title={data?.title || url}>
          {data?.title || host || '阅读器'}
        </div>
        <ToggleBtn
          active={render}
          disabled={loading}
          onClick={() => load({ render: !render, stealth: false })}
          icon={<Zap className="h-3 w-3" />}
          label="渲染"
          hint="用真实浏览器渲染动态页面后再爬取"
        />
        <ToggleBtn
          active={stealth}
          disabled={loading}
          onClick={() => load({ stealth: !stealth, render: false })}
          icon={<ShieldAlert className="h-3 w-3" />}
          label="过盾"
          hint="反爬 / Cloudflare 隐身爬取"
        />
        <button
          type="button"
          onClick={() => load()}
          disabled={loading}
          title="重新爬取"
          className="grid h-6 w-6 shrink-0 place-items-center rounded text-[#7a756f] transition-colors hover:bg-white/[0.06] hover:text-[#e8e6e3] disabled:opacity-50"
        >
          <RefreshCw className={cn('h-3.5 w-3.5', loading && 'animate-spin')} />
        </button>
        {url && (
          <a
            href={url}
            target="_blank"
            rel="noopener noreferrer"
            title="在浏览器打开原网站"
            className="grid h-6 w-6 shrink-0 place-items-center rounded text-[#7a756f] transition-colors hover:bg-white/[0.06] hover:text-[#e8e6e3]"
          >
            <ExternalLink className="h-3.5 w-3.5" />
          </a>
        )}
      </div>

      {/* Meta row */}
      {data?.success && (
        <div className="flex shrink-0 flex-wrap items-center gap-x-2 gap-y-1 border-b border-white/[0.04] px-3 py-1.5 text-[10.5px] text-[#7a756f]">
          <span className="max-w-[220px] truncate">{host}</span>
          {data.tier_used && <span className="rounded bg-white/[0.06] px-1.5 py-0.5">{TIER_LABEL[data.tier_used] ?? data.tier_used}</span>}
          {typeof data.word_count === 'number' && data.word_count > 0 && <span>{data.word_count} 词</span>}
          {typeof data.removed_ads === 'number' && data.removed_ads > 0 && <span>去广告 {data.removed_ads}</span>}
          {data.byline && <span className="max-w-[160px] truncate">· {data.byline}</span>}
        </div>
      )}

      {/* Body */}
      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
        {loading && !data && (
          <div className="flex h-full flex-col items-center justify-center gap-3 text-[#7a756f]">
            <Loader2 className="h-5 w-5 animate-spin" />
            <div className="text-[12px]">正在爬取并整理内容…</div>
          </div>
        )}

        {error && !loading && (
          <div className="mx-auto mt-8 max-w-md rounded-lg border border-red-500/20 bg-red-500/[0.06] p-4 text-[13px] text-[#d9938f]">
            <div className="mb-2 font-medium">无法读取此页面</div>
            <div className="mb-3 break-words text-[12px] text-[#b98a86]">{error}</div>
            <div className="flex flex-wrap gap-2">
              {!render && !stealth && (
                <button type="button" onClick={() => load({ render: true })} className="rounded bg-white/[0.06] px-2.5 py-1 text-[11px] text-[#e8e6e3] hover:bg-white/[0.1]">
                  试试渲染 JS
                </button>
              )}
              {!stealth && (
                <button type="button" onClick={() => load({ stealth: true })} className="rounded bg-white/[0.06] px-2.5 py-1 text-[11px] text-[#e8e6e3] hover:bg-white/[0.1]">
                  试试过盾
                </button>
              )}
            </div>
          </div>
        )}

        {data?.success && data.markdown && (
          <article className={cn(loading && 'opacity-50 transition-opacity')}>
            <MarkdownRenderer content={data.markdown} />

            {externalLinks.length > 0 && (
              <div className="mt-8 border-t border-white/[0.06] pt-4">
                <div className="mb-2 text-[12px] font-medium text-[#9a9590]">页面外链 ({externalLinks.length})</div>
                <div className="flex flex-col gap-1">
                  {externalLinks.slice(0, 40).map((l, i) => (
                    <button
                      key={`${l.href}-${i}`}
                      type="button"
                      onClick={() => openReaderTab(l.href)}
                      className="truncate text-left text-[12px] text-[#8ab4d8] transition-colors hover:text-[#a8c8e8] hover:underline"
                      title={l.href}
                    >
                      {l.text || l.href}
                    </button>
                  ))}
                </div>
              </div>
            )}
          </article>
        )}
      </div>
    </div>
  );
}

function ToggleBtn({
  active,
  disabled,
  onClick,
  icon,
  label,
  hint,
}: {
  active: boolean;
  disabled?: boolean;
  onClick: () => void;
  icon: ReactNode;
  label: string;
  hint: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      title={hint}
      className={cn(
        'flex shrink-0 items-center gap-1 rounded px-1.5 py-1 text-[11px] transition-colors disabled:opacity-50',
        active ? 'bg-[#c96442]/20 text-[#e8a08a]' : 'text-[#7a756f] hover:bg-white/[0.06] hover:text-[#e8e6e3]',
      )}
    >
      {icon} {label}
    </button>
  );
}
