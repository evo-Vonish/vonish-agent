import { Check, X } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useModeStore } from '@/stores/modeStore';
import { COMPOSER_MODES, COMPOSER_MODE_GROUPS, COMPOSER_MODE_MAP } from '@/lib/composerModes';

/**
 * The mode drawer — a small popover that opens upward from the composer and lets
 * the user pick one or more tool modes (research / AI PPT). Selections become
 * chips above the input (see ModeChips) and are sent with the next message so the
 * backend loads those packs + forces the model to follow their workflow.
 */
export function ModeDrawer() {
  const open = useModeStore((s) => s.drawerOpen);
  const setOpen = useModeStore((s) => s.setDrawerOpen);
  const active = useModeStore((s) => s.activeModes);
  const toggleMode = useModeStore((s) => s.toggleMode);
  const clearModes = useModeStore((s) => s.clearModes);

  if (!open) return null;

  return (
    <>
      {/* click-away backdrop */}
      <div className="fixed inset-0 z-30" onClick={() => setOpen(false)} />

      <div className="absolute bottom-full left-0 z-40 mb-2 w-[360px] overflow-hidden rounded-[13px] border border-border bg-surface shadow-[0_22px_50px_rgba(0,0,0,0.6)] duration-200 animate-in fade-in slide-in-from-bottom-2">
        {/* header */}
        <div className="flex items-center gap-2.5 border-b border-border px-3.5 py-3">
          <span className="font-mono text-[10.5px] tracking-[0.08em] text-foreground-muted">工具包 · TOOL PACKS</span>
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
            className="rounded-md p-0.5 text-foreground-muted transition-colors hover:bg-white/10 hover:text-foreground"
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
        <div className="max-h-[280px] overflow-y-auto p-1.5">
          {COMPOSER_MODE_GROUPS.map((group) => {
            const modes = COMPOSER_MODES.filter((m) => m.group === group);
            if (modes.length === 0) return null;
            return (
              <div key={group}>
                <div className="px-2 pb-0.5 pt-2.5 font-mono text-[9px] tracking-[0.15em] text-foreground-muted">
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
                      className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-[12.5px] text-foreground-muted transition-colors hover:bg-white/[0.04]"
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
          <span className="text-[10.5px] text-foreground-subtle">加载工具会占用少量上下文</span>
          <button
            type="button"
            onClick={() => setOpen(false)}
            className="rounded-md border border-border px-2.5 py-1 font-mono text-[11px] text-foreground-muted transition-colors hover:border-primary/40 hover:text-primary"
          >
            完成
          </button>
        </div>
      </div>
    </>
  );
}

/** Active-mode chips shown above the input box. Removable. */
export function ModeChips() {
  const active = useModeStore((s) => s.activeModes);
  const removeMode = useModeStore((s) => s.removeMode);

  if (active.length === 0) return null;

  return (
    <div className="mb-1.5 flex flex-wrap gap-1.5">
      {active.map((id) => {
        const mode = COMPOSER_MODE_MAP[id];
        if (!mode) return null;
        const Icon = mode.icon;
        return (
          <span
            key={id}
            className="flex items-center gap-1.5 rounded-full border border-primary/35 bg-primary/[0.07] py-1 pl-2.5 pr-1 font-mono text-[10px] text-primary"
            title={mode.description}
          >
            <Icon className="h-3 w-3 shrink-0" />
            <span>{mode.name}</span>
            <button
              type="button"
              onClick={() => removeMode(id)}
              className="rounded-full p-0.5 opacity-70 transition-opacity hover:bg-white/10 hover:opacity-100"
              title="移除板块"
            >
              <X className="h-3 w-3" />
            </button>
          </span>
        );
      })}
    </div>
  );
}
