import { useEffect, useRef, useState, type ReactNode } from 'react';
import { ExternalLink, Loader2, Monitor, RefreshCw } from 'lucide-react';
import { cn } from '@/lib/utils';
import { MarkdownRenderer } from '@/components/chat';
import { fetchReaderView, type ReaderView } from '@/services/reader';
import { openInBrowserRuntime } from '@/services/api';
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
  const openBrowserTab = useWorkbenchStore((s) => s.openBrowserTab);
  const [loadingBrowser, setLoadingBrowser] = useState(false);
  const reqRef = useRef(0);

  // Load the current URL into the in-app real browser (browser_runtime) as a Browser tab.
  const loadIntoBrowser = async () => {
    if (!url) return;
    setLoadingBrowser(true);
    try {
      const res = await openInBrowserRuntime(url);
      if (res.success && res.session_id) {
        openBrowserTab({
          sessionId: res.session_id,
          pageId: res.page_id ?? null,
          url: res.url ?? url,
          title: res.title ?? undefined,
          snapshot: res.snapshot,
          sourceTool: 'reader',
        });
      }
    } catch {
      // best-effort
    } finally {
      setLoadingBrowser(false);
    }
  };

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
    <div className="flex h-full min-h-0 flex-col bg-surface">
      {/* Toolbar */}
      <div className="flex shrink-0 items-center gap-2.5 border-b border-border bg-white/[0.02] px-3.5 py-2">
        <span
          className="min-w-0 flex-1 truncate font-mono text-[11px] text-foreground-muted"
          title={data?.title || url}
        >
          {data?.title || host || '阅读器'}
        </span>

        <div className="flex shrink-0 items-center gap-0.5 rounded-lg bg-white/[0.06] p-0.5">
          <SegBtn
            active={render}
            disabled={loading}
            onClick={() => load({ render: !render, stealth: false })}
            hint="用真实浏览器渲染动态页面后再爬取"
          >
            渲染
          </SegBtn>
          <SegBtn
            active={stealth}
            disabled={loading}
            onClick={() => load({ stealth: !stealth, render: false })}
            hint="反爬 / Cloudflare 隐身爬取"
          >
            过盾
          </SegBtn>
        </div>

        {url && (
          <button
            type="button"
            onClick={() => void loadIntoBrowser()}
            disabled={loadingBrowser}
            title="用应用内真实浏览器加载当前网页"
            className="group flex h-6 shrink-0 items-center gap-1 rounded px-1.5 text-[11px] text-foreground-subtle transition-colors hover:bg-white/[0.06] hover:text-foreground disabled:opacity-50"
          >
            {loadingBrowser ? (
              <Loader2 className="h-3 w-3 animate-spin" />
            ) : (
              <Monitor className="h-3 w-3 transition-transform duration-200 group-hover:scale-110" />
            )}
            加载到 Browser
          </button>
        )}
        <button
          type="button"
          onClick={() => load()}
          disabled={loading}
          title="重新爬取"
          className="grid h-6 w-6 shrink-0 place-items-center rounded text-foreground-subtle transition-colors hover:bg-white/[0.06] hover:text-foreground disabled:opacity-50"
        >
          <RefreshCw className={cn('h-3.5 w-3.5', loading && 'animate-spin')} />
        </button>
        {url && (
          <a
            href={url}
            target="_blank"
            rel="noopener noreferrer"
            title="在浏览器打开原网站"
            className="grid h-6 w-6 shrink-0 place-items-center rounded text-foreground-subtle transition-colors hover:bg-white/[0.06] hover:text-foreground"
          >
            <ExternalLink className="h-3.5 w-3.5" />
          </a>
        )}
      </div>

      {/* Meta row */}
      {data?.success && (
        <div className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-1 border-b border-border bg-white/[0.015] px-3.5 py-1.5 font-mono text-[9.5px] tracking-wide text-foreground-subtle">
          {data.tier_used && (
            <span>
              TIER · <b className="font-medium text-foreground-muted">{TIER_LABEL[data.tier_used] ?? data.tier_used}</b>
            </span>
          )}
          {typeof data.word_count === 'number' && data.word_count > 0 && (
            <span>
              WORDS · <b className="font-medium text-foreground-muted">{data.word_count}</b>
            </span>
          )}
          {typeof data.removed_ads === 'number' && data.removed_ads > 0 && (
            <span>
              ADS REMOVED · <b className="font-medium text-success">{data.removed_ads}</b>
            </span>
          )}
          <div className="flex-1" />
          <span className="max-w-[220px] truncate normal-case tracking-normal">{host}</span>
          {data.byline && <span className="max-w-[160px] truncate normal-case tracking-normal">· {data.byline}</span>}
        </div>
      )}

      {/* Body */}
      <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
        {loading && !data && (
          <div className="flex h-full flex-col items-center justify-center gap-3 text-center">
            <span className="h-[22px] w-[22px] animate-spin rounded-full border-2 border-primary/25 border-t-primary" />
            <div className="text-[12.5px] text-foreground-muted">正在抓取页面并剥离广告 / 导航噪音…</div>
          </div>
        )}

        {error && !loading && (
          <div className="mx-auto mt-8 flex max-w-md flex-col items-center gap-3 rounded-lg border border-error/30 bg-error/[0.06] p-5 text-center">
            <span className="grid h-[30px] w-[30px] shrink-0 place-items-center rounded-md border border-error/35 bg-error/10 text-[14px] text-error">
              ✕
            </span>
            <div className="text-[13px] leading-relaxed text-foreground">
              <b className="font-medium">无法读取此页面</b>
              <br />
              <span className="text-[12px] text-foreground-muted">{error}</span>
            </div>
            <div className="flex flex-wrap justify-center gap-2">
              {!render && !stealth && (
                <button
                  type="button"
                  onClick={() => load({ render: true })}
                  className="rounded-lg border border-primary/40 bg-primary/[0.08] px-3.5 py-1.5 text-[11.5px] text-primary transition-colors hover:bg-primary/[0.14]"
                >
                  试试渲染 JS
                </button>
              )}
              {!stealth && (
                <button
                  type="button"
                  onClick={() => load({ stealth: true })}
                  className="rounded-lg border border-primary/40 bg-primary/[0.08] px-3.5 py-1.5 text-[11.5px] text-primary transition-colors hover:bg-primary/[0.14]"
                >
                  试试过盾
                </button>
              )}
            </div>
          </div>
        )}

        {data?.success && data.markdown && (
          <article className={cn('mx-auto max-w-[62ch]', loading && 'opacity-50 transition-opacity')}>
            <MarkdownRenderer content={data.markdown} />

            {externalLinks.length > 0 && (
              <div className="mt-8 border-t border-dashed border-border pt-3">
                <div className="mb-2 font-mono text-[10px] tracking-[1.8px] text-foreground-subtle">
                  外部链接 · {externalLinks.length}
                </div>
                <div className="flex flex-col gap-1">
                  {externalLinks.slice(0, 40).map((l, i) => (
                    <button
                      key={`${l.href}-${i}`}
                      type="button"
                      onClick={() => openReaderTab(l.href)}
                      className="flex items-center gap-2 truncate py-0.5 text-left text-[11.5px] text-foreground-subtle transition-colors hover:text-foreground hover:underline"
                      title={l.href}
                    >
                      <span className="min-w-0 flex-1 truncate">{l.text || l.href}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}
          </article>
        )}
      </div>

      {/* Handoff footer */}
      {url && data?.success && (
        <div className="flex shrink-0 items-center gap-2.5 border-t border-border px-3.5 py-2.5">
          <span className="font-mono text-[9.5px] tracking-wide text-foreground-subtle">来源需要交互操作？</span>
          <div className="flex-1" />
          <button
            type="button"
            onClick={() => void loadIntoBrowser()}
            disabled={loadingBrowser}
            className="flex h-8 shrink-0 items-center gap-1.5 rounded-lg bg-primary px-3.5 text-[11.5px] font-semibold text-accent-foreground transition-colors hover:bg-primary-hover disabled:opacity-50"
          >
            {loadingBrowser ? <Loader2 className="h-3 w-3 animate-spin" /> : <Monitor className="h-3 w-3" />}
            加载到 Browser
          </button>
        </div>
      )}
    </div>
  );
}

function SegBtn({
  active,
  disabled,
  onClick,
  hint,
  children,
}: {
  active: boolean;
  disabled?: boolean;
  onClick: () => void;
  hint: string;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      title={hint}
      className={cn(
        'rounded-md px-2.5 py-1 text-[10.5px] transition-colors disabled:opacity-50',
        active ? 'bg-white/[0.12] font-semibold text-foreground' : 'text-foreground-subtle hover:text-foreground',
      )}
    >
      {children}
    </button>
  );
}
