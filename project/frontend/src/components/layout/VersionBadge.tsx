import { useEffect, useState } from 'react';
import { Sparkles, X } from 'lucide-react';
import { APP_VERSION, CHANGELOG, type ChangelogRelease } from '@/data/changelog';

const TAGS: { key: keyof Pick<ChangelogRelease, 'added' | 'improved' | 'fixed'>; label: string; cls: string }[] = [
  { key: 'added', label: '新增', cls: 'border-[#4be6a0]/30 bg-[#4be6a0]/10 text-[#7ff0bd]' },
  { key: 'improved', label: '改进', cls: 'border-[#E3A455]/30 bg-[#E3A455]/10 text-[#F0B96B]' },
  { key: 'fixed', label: '修复', cls: 'border-[#7db4ff]/30 bg-[#7db4ff]/10 text-[#a9cdff]' },
];

function ReleaseCard({ release, latest }: { release: ChangelogRelease; latest: boolean }) {
  return (
    <div className="border-b border-white/[0.06] px-5 py-4 last:border-b-0">
      <div className="mb-2.5 flex items-baseline gap-2.5">
        <span className="font-mono-code text-[13px] font-semibold text-[#F0B96B]">{release.version}</span>
        {latest && (
          <span className="rounded-full bg-[#E3A455]/15 px-1.5 py-0.5 text-[9.5px] font-semibold uppercase tracking-wide text-[#E3A455]">
            最新
          </span>
        )}
        <span className="font-mono-code text-[10.5px] text-foreground-subtle">{release.date}</span>
      </div>
      <div className="mb-2 text-[13px] font-medium text-[#EAE5DA]">{release.title}</div>
      <div className="space-y-2">
        {TAGS.map(({ key, label, cls }) => {
          const items = release[key];
          if (!items || items.length === 0) return null;
          return (
            <div key={key} className="flex gap-2">
              <span className={`mt-[1px] h-fit shrink-0 rounded-md border px-1.5 py-[1px] text-[10px] font-medium ${cls}`}>
                {label}
              </span>
              <ul className="min-w-0 flex-1 space-y-1">
                {items.map((it, i) => (
                  <li key={i} className="text-[12px] leading-5 text-[#B9B3A6]">
                    {it}
                  </li>
                ))}
              </ul>
            </div>
          );
        })}
      </div>
    </div>
  );
}

/** Sidebar-footer version badge that opens the in-app 更新日志 (changelog) modal. */
export function VersionBadge() {
  const [open, setOpen] = useState(false);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false);
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open]);

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        title="查看更新日志"
        className="group flex min-h-7 w-full items-center gap-1.5 rounded-lg px-2 py-1 text-[11px] text-foreground-subtle transition-colors hover:bg-primary/[0.06] hover:text-primary"
      >
        <Sparkles className="h-3 w-3 opacity-70 transition-opacity group-hover:opacity-100" />
        <span className="font-mono-code">{APP_VERSION}</span>
        <span className="ml-auto opacity-0 transition-opacity group-hover:opacity-100">更新日志</span>
      </button>

      {open && (
        <div
          className="fixed inset-0 z-[70] flex items-end justify-center bg-black/60 sm:items-center sm:p-4"
          onClick={() => setOpen(false)}
          role="dialog"
          aria-modal="true"
          aria-label="更新日志"
        >
          <div
            className="va-mobile-safe-sheet flex max-h-[min(88dvh,760px)] w-full max-w-[560px] flex-col overflow-hidden rounded-t-2xl border border-[#E3A455]/25 bg-[#101113] shadow-[0_24px_64px_-16px_rgba(0,0,0,0.7)] sm:rounded-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex shrink-0 items-center justify-between border-b border-white/[0.07] px-5 py-3.5">
              <div className="flex items-center gap-2">
                <span className="h-[7px] w-[7px] rotate-45 bg-[#E3A455]" />
                <span className="text-[14px] font-semibold text-[#EAE5DA]">更新日志</span>
                <span className="font-mono-code text-[11px] text-foreground-subtle">VonishAgent · {APP_VERSION}</span>
              </div>
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="grid h-10 w-10 place-items-center rounded-lg text-foreground-subtle transition-colors hover:bg-white/[0.06] hover:text-foreground sm:h-7 sm:w-7"
                title="关闭"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="min-h-0 flex-1 overflow-y-auto">
              {CHANGELOG.map((release, i) => (
                <ReleaseCard key={release.version} release={release} latest={i === 0} />
              ))}
            </div>
          </div>
        </div>
      )}
    </>
  );
}
