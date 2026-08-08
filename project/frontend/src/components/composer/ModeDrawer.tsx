import { Check, X } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useModeStore } from '@/stores/modeStore';
import { COMPOSER_MODES, COMPOSER_MODE_GROUPS, COMPOSER_MODE_MAP } from '@/lib/composerModes';

/**
 * The mode drawer — a small popover that opens upward from the composer and lets
 * the user pick one or more one-shot capability cards. The cards travel with
 * the next message and tell the Agent which mode it should load on demand.
 */
export function ModeDrawer() {
  const open = useModeStore((s) => s.drawerOpen);
  const setOpen = useModeStore((s) => s.setDrawerOpen);
  const active = useModeStore((s) => s.pendingModes);
  const toggleMode = useModeStore((s) => s.toggleMode);
  const clearModes = useModeStore((s) => s.clearModes);

  if (!open) return null;

  return (
    <>
      {/* click-away backdrop */}
      <div className="fixed inset-0 z-30" onClick={() => setOpen(false)} />

      <div className="absolute bottom-full left-0 z-40 mb-2 w-[calc(100vw-24px)] max-w-[360px] overflow-hidden rounded-2xl border border-border bg-surface shadow-[0_22px_50px_rgba(0,0,0,0.6)] duration-200 animate-in fade-in slide-in-from-bottom-2">
        {/* header */}
        <div className="flex items-center gap-2.5 border-b border-border px-3.5 py-3">
          <span className="font-mono text-[10.5px] tracking-[0.08em] text-foreground-muted">能力卡片 · CAPABILITIES</span>
          <div className="flex-1" />
          {active.length > 0 && (
            <button
              type="button"
              onClick={clearModes}
              className="font-mono text-[10px] text-primary transition-colors hover:text-primary-hover"
            >
              已选 {active.length} · 清空
            </button>
          )}
          <button
            type="button"
            onClick={() => setOpen(false)}
            className="grid h-10 w-10 place-items-center rounded-md text-foreground-muted transition-colors hover:bg-white/10 hover:text-foreground sm:h-auto sm:w-auto sm:p-0.5"
            aria-label="关闭能力卡片"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>

        {/* active-selection chip row */}
        {active.length > 0 && (
          <div className="mx-1.5 mt-1 flex flex-wrap gap-1.5 border-b border-dashed border-border px-1 pb-2.5 pt-1.5">
            {active.map((id) => {
              const mode = COMPOSER_MODE_MAP[id];
              if (!mode) return null;
              return (
                <span
                  key={id}
                  onClick={() => toggleMode(id)}
                  className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-primary/35 bg-primary/[0.07] px-2.5 py-1 font-mono text-[10px] text-primary"
                >
                  {mode.name}
                  <X className="h-3 w-3 opacity-70" />
                </span>
              );
            })}
          </div>
        )}

        {/* grouped tree list */}
        <div className="va-mobile-scroll max-h-[min(42dvh,280px)] overflow-y-auto p-1.5 sm:max-h-[280px]">
          {COMPOSER_MODE_GROUPS.map((group) => {
            const modes = COMPOSER_MODES.filter((m) => m.group === group);
            if (modes.length === 0) return null;
            return (
              <div key={group}>
                <div className="px-2 pb-0.5 pt-2.5 font-mono text-[10px] tracking-[0.14em] text-foreground-muted">
                  {group}
                </div>
                {modes.map((mode) => {
                  const on = active.includes(mode.id);
                  return (
                    <button
                      key={mode.id}
                      type="button"
                      onClick={() => toggleMode(mode.id)}
                      title={mode.description}
                      className="flex min-h-11 w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-[12.5px] text-foreground-muted transition-colors hover:bg-white/[0.04] sm:min-h-0"
                    >
                      <span
                        className={cn(
                          'grid h-3.5 w-3.5 flex-shrink-0 place-items-center rounded',
                          on ? 'bg-primary/85 text-[#241708]' : 'border border-white/25',
                        )}
                      >
                        {on && <Check className="h-2.5 w-2.5" strokeWidth={3.5} />}
                      </span>
                      <span className={cn(on && 'text-foreground')}>{mode.name}</span>
                      <span className="ml-auto flex-shrink-0 text-[10.5px] text-foreground-subtle">{mode.en}</span>
                    </button>
                  );
                })}
              </div>
            );
          })}
        </div>

        {/* footer */}
        <div className="flex items-center justify-between border-t border-border px-3.5 py-2.5">
          <span className="min-w-0 truncate text-[10.5px] text-foreground-subtle">随下一条消息发送 · 发送后自动移除</span>
          <button
            type="button"
            onClick={() => setOpen(false)}
            className="min-h-10 rounded-md border border-border px-3 py-1 font-mono text-[11px] text-foreground-muted transition-colors hover:border-primary/40 hover:text-primary sm:min-h-0 sm:px-2.5"
          >
            完成
          </button>
        </div>
      </div>
    </>
  );
}

/** One-shot capability cards shown above the input box. Removable. */
export function ModeChips({ stacked = false }: { stacked?: boolean }) {
  const active = useModeStore((s) => s.pendingModes);
  const removeMode = useModeStore((s) => s.removeMode);

  if (active.length === 0) return null;

  return (
    <div
      className={cn(
        'mb-0 flex flex-wrap gap-2 border border-b-0 border-border bg-surface px-3 py-2',
        stacked ? 'rounded-none border-t-0' : 'rounded-t-[13px]',
      )}
    >
      {active.map((id) => {
        const mode = COMPOSER_MODE_MAP[id];
        if (!mode) return null;
        const Icon = mode.icon;
        return (
          <div
            key={id}
            className="group flex min-w-[150px] max-w-[260px] items-center gap-2 rounded-md border border-primary/30 bg-primary/[0.06] py-2 pl-2.5 pr-1.5 text-left text-primary"
            title={mode.description}
          >
            <span className="grid h-7 w-7 shrink-0 place-items-center rounded-md border border-primary/20 bg-primary/[0.08]">
              <Icon className="h-3.5 w-3.5" />
            </span>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-[11.5px] font-medium text-foreground">{mode.name}</span>
              <span className="block truncate font-mono text-[9.5px] text-foreground-subtle">调用 load_mode · 仅本次</span>
            </span>
            <button
              type="button"
              onClick={() => removeMode(id)}
              className="rounded-md p-1 opacity-60 transition-opacity hover:bg-white/10 hover:opacity-100"
              title="移除能力卡片"
            >
              <X className="h-3 w-3" />
            </button>
          </div>
        );
      })}
    </div>
  );
}
