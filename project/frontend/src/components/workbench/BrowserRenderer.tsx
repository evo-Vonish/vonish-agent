import { CheckCircle2, ExternalLink, Globe2, MousePointerClick, RefreshCcw } from 'lucide-react';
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

  return (
    <div className="flex h-full min-h-0 flex-col bg-[#11110f] text-[#e7e1d0]">
      <div className="border-b border-white/[0.08] px-4 py-3">
        <div className="flex items-start gap-3">
          <div className="mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-md border border-[#8ff6d2]/30 bg-[#8ff6d2]/10 text-[#8ff6d2]">
            <Globe2 className="h-4 w-4" />
          </div>
          <div className="min-w-0 flex-1">
            <div className="truncate text-sm font-semibold">{title || 'Browser'}</div>
            {url ? (
              <a
                href={url}
                target="_blank"
                rel="noreferrer"
                className="mt-1 inline-flex max-w-full items-center gap-1 truncate text-[11px] text-[#a39b8f] hover:text-[#8ff6d2]"
              >
                <span className="truncate">{url}</span>
                <ExternalLink className="h-3 w-3 shrink-0" />
              </a>
            ) : (
              <div className="mt-1 text-[11px] text-[#6b6560]">等待浏览器页面信息</div>
            )}
          </div>
          <div className="rounded border border-white/[0.08] px-2 py-1 font-mono text-[10px] text-[#a39b8f]">
            headless
          </div>
        </div>
        <div className="mt-3 flex flex-wrap gap-2 font-mono text-[10px] text-[#a39b8f]">
          {tab.browserSessionId && <span className="rounded bg-white/[0.04] px-2 py-1">session {tab.browserSessionId}</span>}
          {tab.browserPageId && <span className="rounded bg-white/[0.04] px-2 py-1">page {tab.browserPageId}</span>}
          {viewport?.width && viewport?.height && (
            <span className="rounded bg-white/[0.04] px-2 py-1">{viewport.width}x{viewport.height}</span>
          )}
          {tab.browserUpdatedAt && <span className="rounded bg-white/[0.04] px-2 py-1">{new Date(tab.browserUpdatedAt).toLocaleTimeString()}</span>}
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-auto p-4">
        {ref ? (
          <div className="overflow-hidden rounded-md border border-white/[0.08] bg-black/30">
            <img
              src={`/api/browser-runtime/screenshot/${encodeURIComponent(ref)}`}
              alt="Browser screenshot"
              className="block w-full object-contain"
            />
          </div>
        ) : (
          <div className="rounded-md border border-dashed border-white/[0.12] p-6 text-center text-sm text-[#6b6560]">
            等待 browser_snapshot 返回截图
          </div>
        )}

        {action && (
          <section className="mt-4 rounded-md border border-white/[0.08] bg-[#1a1916]">
            <header className="flex items-center gap-2 border-b border-white/[0.06] px-3 py-2 text-xs font-semibold">
              <MousePointerClick className="h-3.5 w-3.5 text-[#8ff6d2]" />
              最近操作
              {action.success === true && <CheckCircle2 className="ml-auto h-3.5 w-3.5 text-[#56f28c]" />}
            </header>
            <pre className="max-h-48 overflow-auto p-3 font-mono text-[11px] leading-relaxed text-[#a39b8f]">
              {prettyJson(action)}
            </pre>
          </section>
        )}

        <section className="mt-4 rounded-md border border-white/[0.08] bg-[#1a1916]">
          <header className="flex items-center gap-2 border-b border-white/[0.06] px-3 py-2 text-xs font-semibold">
            <RefreshCcw className="h-3.5 w-3.5 text-[#8ff6d2]" />
            页面元素
            <span className="ml-auto font-mono text-[10px] text-[#6b6560]">{elements.length}</span>
          </header>
          {elements.length === 0 ? (
            <div className="p-3 text-xs text-[#6b6560]">暂无可交互元素，等待下一次 snapshot。</div>
          ) : (
            <div className="divide-y divide-white/[0.06]">
              {elements.slice(0, 40).map((item, index) => {
                const label = asString(item.name) || asString(item.text) || asString(item.label) || '(unnamed)';
                return (
                  <div key={`${asString(item.id) || index}`} className="grid grid-cols-[72px_1fr] gap-3 px-3 py-2 text-xs">
                    <span className="font-mono text-[10px] text-[#6b6560]">{asString(item.id) || `#${index + 1}`}</span>
                    <span className="min-w-0 truncate text-[#a39b8f]">
                      <span className="mr-2 text-[#e7e1d0]">{asString(item.role) || 'element'}</span>
                      {label}
                    </span>
                  </div>
                );
              })}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
