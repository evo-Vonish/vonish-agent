import { CheckCircle2, ChevronLeft, ChevronRight, ExternalLink, Globe2, MousePointerClick, RefreshCcw } from 'lucide-react';
import type { WorkbenchTab } from '@/stores/workbenchStore';

function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === 'object' ? (value as Record<string, unknown>) : null;
}

function asString(value: unknown): string {
  return typeof value === 'string' ? value : '';
}

function browserElements(snapshot: unknown): Record<string, unknown>[] {
  const record = asRecord(snapshot);
  const elements = record?.elements;
  return Array.isArray(elements) ? elements.filter((item): item is Record<string, unknown> => !!asRecord(item)) : [];
}

function screenshotRef(tab: WorkbenchTab): string {
  const snapshot = asRecord(tab.browserSnapshot);
  return (
    tab.browserScreenshotRef ||
    asString(snapshot?.somScreenshotRef) ||
    asString(snapshot?.screenshotRef)
  );
}

function prettyJson(value: unknown): string {
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

export function BrowserRenderer({ tab }: { tab: WorkbenchTab }) {
  const snapshot = asRecord(tab.browserSnapshot);
  const action = asRecord(tab.browserActionResult);
  const ref = screenshotRef(tab);
  const url = tab.browserUrl || asString(snapshot?.url);
  const title = tab.browserTitle || asString(snapshot?.title) || tab.title;
  const elements = browserElements(tab.browserSnapshot);
  const viewport = tab.browserViewport || (asRecord(snapshot?.viewport) as { width?: number; height?: number } | null);

  const hasScreenshot = Boolean(ref);
  const pageChipLabel = tab.browserPageId || tab.browserSessionId || null;

  return (
    <div className="flex h-full min-h-0 flex-col bg-surface text-foreground">
      {/* URL bar */}
      <div className="flex shrink-0 items-center gap-2 border-b border-border bg-white/[0.02] px-3 py-2">
        <span className="grid h-7 w-7 shrink-0 place-items-center rounded-md border border-border text-foreground-subtle opacity-40">
          <ChevronLeft className="h-3.5 w-3.5" />
        </span>
        <span className="grid h-7 w-7 shrink-0 place-items-center rounded-md border border-border text-foreground-subtle opacity-40">
          <ChevronRight className="h-3.5 w-3.5" />
        </span>
        <div
          className="flex h-[30px] flex-1 items-center gap-2 overflow-hidden rounded-md border border-border bg-white/[0.05] px-3 font-mono text-[11.5px]"
          title={title || undefined}
        >
          <Globe2 className="h-3.5 w-3.5 shrink-0 text-foreground-subtle" />
          {url ? (
            <a
              href={url}
              target="_blank"
              rel="noreferrer"
              className="min-w-0 flex-1 truncate text-foreground-muted hover:text-primary"
              title={url}
            >
              {url}
            </a>
          ) : (
            <span className="min-w-0 flex-1 truncate text-foreground-subtle">about:blank</span>
          )}
          {url && <ExternalLink className="h-3 w-3 shrink-0 text-foreground-subtle" />}
        </div>
        {viewport?.width && viewport?.height && (
          <span className="hidden shrink-0 rounded-pill border border-border px-2.5 py-1 font-mono text-[9.5px] tracking-wide text-foreground-subtle sm:inline-flex">
            {viewport.width}×{viewport.height}
          </span>
        )}
        {pageChipLabel && (
          <span className="flex shrink-0 items-center gap-1.5 rounded-pill border border-border px-2.5 py-1 font-mono text-[9.5px] tracking-wide text-foreground-subtle">
            <span className="h-[5px] w-[5px] rounded-pill bg-success" />
            {pageChipLabel}
          </span>
        )}
      </div>

      {/* Body: viewport + side panels */}
      <div className="grid min-h-0 flex-1 grid-cols-1 overflow-hidden lg:grid-cols-[1.35fr_1fr]">
        <div className="relative flex min-h-[220px] items-center justify-center overflow-hidden border-b border-border bg-background lg:border-b-0 lg:border-r">
          {hasScreenshot ? (
            <img
              src={`/api/browser-runtime/screenshot/${encodeURIComponent(ref)}`}
              alt="Browser screenshot"
              className="block h-full w-full object-contain"
            />
          ) : (
            <div className="flex flex-col items-center gap-2.5 px-6 text-center">
              <span className="grid h-[34px] w-[34px] place-items-center rounded-md border border-dashed border-border text-foreground-subtle">
                ▢
              </span>
              <div className="font-mono text-[10.5px] tracking-wide text-foreground-subtle">尚未捕获画面</div>
              <div className="font-mono text-[9.5px] text-foreground-subtle">
                {tab.browserSessionId || tab.browserPageId ? '等待 browser_snapshot 返回截图' : '调用 browser_navigate 后将显示截图'}
              </div>
            </div>
          )}
        </div>

        <div className="flex min-h-0 flex-col overflow-hidden">
          <section className="flex min-h-0 flex-1 flex-col overflow-hidden border-b border-border">
            <header className="flex shrink-0 items-center gap-2 border-b border-border bg-white/[0.02] px-3 py-1.5 font-mono text-[10px] tracking-[1.8px] text-foreground-subtle">
              <MousePointerClick className="h-3 w-3 text-primary" />
              动作结果
              {action?.success === true && <CheckCircle2 className="ml-auto h-3.5 w-3.5 text-success" />}
            </header>
            <div className="min-h-0 flex-1 overflow-auto px-3 py-2">
              {action ? (
                <pre className="font-mono text-[10.5px] leading-relaxed text-foreground-muted">{prettyJson(action)}</pre>
              ) : (
                <div className="font-mono text-[10.5px] text-foreground-subtle">— 等待动作返回 —</div>
              )}
            </div>
          </section>

          <section className="flex min-h-0 flex-1 flex-col overflow-hidden">
            <header className="flex shrink-0 items-center gap-2 border-b border-border bg-white/[0.02] px-3 py-1.5 font-mono text-[10px] tracking-[1.8px] text-foreground-subtle">
              <RefreshCcw className="h-3 w-3 text-primary" />
              无障碍元素
              <span className="ml-auto font-mono text-[10px] text-foreground-subtle">{elements.length}</span>
            </header>
            <div className="min-h-0 flex-1 overflow-auto px-3 py-2">
              {elements.length === 0 ? (
                <div className="font-mono text-[10.5px] text-foreground-subtle">— 页面尚未就绪 —</div>
              ) : (
                <div className="flex flex-col">
                  {elements.slice(0, 40).map((item, index) => {
                    const label = asString(item.name) || asString(item.text) || asString(item.label) || '(unnamed)';
                    return (
                      <div
                        key={`${asString(item.id) || index}`}
                        className="flex items-center gap-2 py-1 font-mono text-[10.5px] text-foreground-muted"
                      >
                        <span className="shrink-0 text-primary">{asString(item.role) || 'element'}</span>
                        <span className="min-w-0 truncate text-foreground-muted">{label}</span>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
