import { useState, useRef, useEffect } from 'react';
import { Settings2, Cpu, Gauge, ListTodo, ChevronRight, Check, RefreshCw } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useI18n } from '@/i18n';
import { useChatStore } from '@/stores/chatStore';
import { latestTodoFromMessages } from '@/lib/todo';

// ── Vonish dark-amber panel tokens (mirrors the g5 menuPop atom) ──
const BG = 'var(--v-panel)';
const BORDER = '1px solid var(--v-border-strong)';
const SHADOW = '0 22px 50px rgba(0,0,0,0.6)';
const T1 = 'var(--v-text)';
const T2 = 'var(--v-text-muted)';
const TM = 'var(--v-text-faint)';
const HOVER = 'var(--v-accent-08)';
const ACTIVE = 'var(--v-accent-08)';
const DIV = 'var(--v-border)';
const IC = 'var(--v-text-faint)';
const BLUE = 'var(--v-accent)';

// ═══════════════════════════════════════════
//  Shared primitives
// ═══════════════════════════════════════════
function usePopover(open: boolean, btnRef: React.RefObject<HTMLElement | null>, panelRef: React.RefObject<HTMLElement | null>, onClose: () => void) {
  useEffect(() => {
    if (!open) return;
    const onMouse = (e: MouseEvent) => {
      if (panelRef.current && !panelRef.current.contains(e.target as Node) &&
          btnRef.current && !btnRef.current.contains(e.target as Node)) onClose();
    };
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    document.addEventListener('mousedown', onMouse);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onMouse);
      document.removeEventListener('keydown', onKey);
    };
  }, [open, onClose, btnRef, panelRef]);
}

function itemStyle(active?: boolean): React.CSSProperties {
  return {
    color: active ? T1 : T2,
    background: active ? ACTIVE : 'transparent',
    display: 'flex', alignItems: 'center', gap: 10,
    width: '100%', padding: '0 12px', height: 36,
    borderRadius: 9, fontSize: 13, cursor: 'pointer',
    transition: 'background 0.15s, color 0.15s',
  };
}

function SectionLabel({ children }: { children: React.ReactNode }) {
  return <p className="px-3 pt-2 pb-0.5 text-[10px] font-semibold uppercase tracking-wide" style={{ color: TM }}>{children}</p>;
}

// ═══════════════════════════════════════════
//  Sub-panels
// ═══════════════════════════════════════════

/** Model sub-panel */
function ModelSub({ onClose }: { onClose: () => void }) {
  const { t } = useI18n();
  const { models, selectedModelId, setSelectedModel } = useChatStore();

  return (
    <div className="w-full sm:w-52" style={{ background: BG, border: BORDER, borderRadius: 14, boxShadow: SHADOW, padding: 6 }}>
      <SectionLabel>{t('model.selector')}</SectionLabel>
      {models.map((m) => {
        const active = m.id === selectedModelId;
        return (
          <button key={m.id} style={itemStyle(active)}
            onClick={() => { setSelectedModel(m.id); onClose(); }}
            onMouseEnter={(e) => { e.currentTarget.style.background = HOVER; e.currentTarget.style.color = T1; }}
            onMouseLeave={(e) => { e.currentTarget.style.background = active ? ACTIVE : 'transparent'; e.currentTarget.style.color = active ? T1 : T2; }}
          >
            <Cpu className="w-4 h-4 flex-shrink-0" style={{ color: IC }} />
            <span className="flex-1 text-left truncate">{m.name}</span>
            {active && <Check className="w-3.5 h-3.5 flex-shrink-0" style={{ color: BLUE }} />}
          </button>
        );
      })}
    </div>
  );
}

/** Ring gauge – from ContextManagerPanel */
function TokenGauge({ used, budget }: { used: number; budget: number }) {
  const pct = Math.min(100, (used / budget) * 100);
  const radius = 34;
  const circumference = 2 * Math.PI * radius;
  const offset = circumference - (pct / 100) * circumference;
  const color = pct < 50 ? '#22c55e' : pct < 80 ? '#f59e0b' : '#ef4444';

  return (
    <div className="flex flex-col items-center py-2">
      <div className="relative w-[88px] h-[88px]">
        <svg className="w-full h-full -rotate-90" viewBox="0 0 100 100">
          <circle cx="50" cy="50" r={radius} fill="none" stroke="rgba(255,255,255,0.08)" strokeWidth="7" />
          <circle cx="50" cy="50" r={radius} fill="none" stroke={color} strokeWidth="7"
            strokeLinecap="round" strokeDasharray={circumference} strokeDashoffset={offset}
            className="transition-all duration-700 ease-out" />
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center">
          <span className="text-[15px] font-bold" style={{ color: T1 }}>{pct.toFixed(0)}%</span>
          <span className="text-[10px]" style={{ color: TM }}>已使用</span>
        </div>
      </div>
      <div className="text-center mt-1">
        <span className="text-[11px]" style={{ color: T2 }}>
          {(used / 1000).toFixed(1)}K / {(budget / 1000).toFixed(0)}K tokens
        </span>
      </div>
    </div>
  );
}

/** Context sub-panel — fixed 256k gauge + stats */
function ContextSub({ onClose }: { onClose: () => void }) {
  const { t } = useI18n();
  const usage = useChatStore((s) => s.contextUsage);
  const fetchContextUsage = useChatStore((s) => s.fetchContextUsage);
  const [loading, setLoading] = useState(false);

  const hasData = usage !== null;
  const used = usage?.totalTokens ?? 0;
  const max = usage?.maxTokens ?? 0;

  const handleRefresh = async () => {
    setLoading(true);
    await fetchContextUsage();
    setLoading(false);
  };

  return (
    <div className="w-full sm:w-60" style={{ background: BG, border: BORDER, borderRadius: 14, boxShadow: SHADOW, padding: 6 }}>
      <div className="flex items-center justify-between px-2 pt-1 pb-0.5">
        <SectionLabel>{t('context.title')}</SectionLabel>
        <button
          onClick={handleRefresh}
          disabled={loading}
          className="p-1 rounded hover:bg-white/5 text-foreground-muted disabled:opacity-40 transition-colors"
        >
          <RefreshCw className={cn('w-3 h-3', loading && 'animate-spin')} style={{ color: IC }} />
        </button>
      </div>

      {hasData ? (
        <>
          <TokenGauge used={used} budget={max} />

          <div className="mx-3 border-t" style={{ borderColor: DIV }} />

          {/* Stats */}
          <div className="px-2 py-2 space-y-0.5">
            {[
              [t('context.rounds'), usage?.userMessageCount ?? 0],
              [t('context.toolCalls'), usage?.toolCallCount ?? 0],
              [t('context.files'), usage?.workspaceFileCount ?? 0],
              [t('context.memory'), usage?.memoryItemCount ?? 0],
            ].map(([label, value]) => (
              <div key={label} className="flex items-center justify-between px-2 h-7 rounded-md text-[12px]" style={{ color: T2 }}>
                <span>{label}</span>
                <span style={{ color: T1 }}>{value}</span>
              </div>
            ))}

            {/* Components breakdown */}
            {usage?.components && (
              <>
                <div className="mx-2 border-t my-1" style={{ borderColor: DIV }} />
                <div className="space-y-1">
                  {Object.entries(usage.components).map(([key, value]) => {
                    const labelMap: Record<string, string> = {
                      system_prompt: 'System',
                      recent_messages: 'Messages',
                      tool_results: 'Tools',
                      current_query: 'Query',
                    };
                    const cp = max > 0 ? (value / max) * 100 : 0;
                    return (
                      <div key={key} className="flex items-center gap-2 text-[10px] px-2">
                        <span className="w-14 truncate" style={{ color: TM }}>{labelMap[key] ?? key}</span>
                        <div className="flex-1 h-1 rounded-full overflow-hidden" style={{ background: 'rgba(255,255,255,0.06)' }}>
                          <div className="h-full rounded-full bg-primary/50" style={{ width: `${Math.min(100, cp)}%` }} />
                        </div>
                        <span className="w-8 text-right tabular-nums" style={{ color: T1 }}>{value >= 1000 ? `${(value / 1000).toFixed(0)}K` : value}</span>
                      </div>
                    );
                  })}
                </div>
              </>
            )}

          </div>
        </>
      ) : (
        <div className="py-8 text-center text-[12px]" style={{ color: TM }}>
          {loading ? '加载中…' : '—'}
        </div>
      )}
    </div>
  );
}

/** Task sub-panel */
function TaskSub({ onClose }: { onClose: () => void }) {
  const { t } = useI18n();
  const messages = useChatStore((s) => s.messages);
  const todo = latestTodoFromMessages(messages);
  const total = todo?.items?.length ?? 0;
  const done = (todo?.items ?? []).filter((it) => it.status === 'done' || it.status === 'cancelled').length;

  return (
    <div className="w-full sm:w-52" style={{ background: BG, border: BORDER, borderRadius: 14, boxShadow: SHADOW, padding: 6 }}>
      <SectionLabel>{t('todo.title')}</SectionLabel>
      <div className="px-3 py-2 space-y-1">
        {total > 0 ? (
          <>
            <div className="flex items-center justify-between text-[12px]" style={{ color: T2 }}>
              <span>{t('todo.title')}</span>
              <span style={{ color: T1 }}>{done}/{total}</span>
            </div>
            <div className="h-1.5 rounded-full overflow-hidden" style={{ background: 'rgba(255,255,255,0.08)' }}>
              <div className="h-full rounded-full bg-success transition-all" style={{ width: `${(done / total) * 100}%` }} />
            </div>
          </>
        ) : (
          <p className="text-[12px]" style={{ color: TM }}>{t('todo.noItems')}</p>
        )}
      </div>
    </div>
  );
}

// ═══════════════════════════════════════════
//  ConfigPanel — main button + popover + sub-panels
// ═══════════════════════════════════════════
type SubPanelKey = 'model' | 'context' | 'task' | null;

export function ConfigPanel({ className }: { className?: string }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const [sub, setSub] = useState<SubPanelKey>(null);
  const btnRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);

  usePopover(open, btnRef, panelRef, () => { setOpen(false); setSub(null); });

  const model = useChatStore((s) => s.models.find((m) => m.id === s.selectedModelId));
  const usage = useChatStore((s) => s.contextUsage);

  const closeAll = () => { setOpen(false); setSub(null); };

  // ── Main panel items ──
  const items: { key: SubPanelKey; icon: React.ElementType; label: string; right: string }[] = [
    { key: 'model', icon: Cpu, label: t('model.selector'), right: model?.name ?? t('model.default') },
    { key: 'context', icon: Gauge, label: t('context.title'), right: usage ? `${(usage.totalTokens / 1000).toFixed(1)}K / ${(usage.maxTokens / 1000).toFixed(0)}K` : '—' },
    { key: 'task', icon: ListTodo, label: t('todo.title'), right: '—' },
  ];

  return (
    <div className={cn('relative', className)}>
      {/* Trigger button */}
      <button
        ref={btnRef}
        onClick={() => setOpen((v) => !v)}
        className={cn(
          'flex h-[30px] w-[30px] flex-shrink-0 items-center justify-center rounded-lg border transition-colors',
          open ? 'border-primary/40 text-primary' : 'border-border text-foreground-muted hover:border-primary/40 hover:text-primary',
        )}
      >
        <Settings2 className="w-4 h-4" />
      </button>

      {open && (
        <div
          ref={panelRef}
          className="va-config-popover fixed inset-x-3 bottom-[calc(104px+env(safe-area-inset-bottom))] z-50 flex max-h-[65dvh] flex-col items-stretch overflow-y-auto sm:absolute sm:inset-x-auto sm:bottom-[calc(100%+8px)] sm:left-0 sm:max-h-none sm:flex-row sm:items-end sm:overflow-visible"
          onClick={(e) => e.stopPropagation()}
        >
          {/* Main panel */}
          <div className="w-full flex-shrink-0 animate-in fade-in slide-in-from-bottom-1 duration-150 sm:w-52"
            style={{ background: BG, border: BORDER, borderRadius: 14, boxShadow: SHADOW, padding: 6 }}>
            {items.map(({ key, icon: Icon, label, right }) => (
              <button key={key} style={itemStyle(sub === key)}
                onClick={() => setSub(sub === key ? null : key)}
                onMouseEnter={(e) => { e.currentTarget.style.background = HOVER; e.currentTarget.style.color = T1; }}
                onMouseLeave={(e) => { e.currentTarget.style.background = sub === key ? ACTIVE : 'transparent'; e.currentTarget.style.color = sub === key ? T1 : T2; }}
              >
                <Icon className="w-4 h-4 flex-shrink-0" style={{ color: IC }} />
                <span className="flex-1 text-left truncate">{label}</span>
                <span className="text-[11px] flex items-center gap-0.5 flex-shrink-0" style={{ color: TM }}>
                  <span className="truncate max-w-[90px]">{right}</span>
                  <ChevronRight className="w-3 h-3 flex-shrink-0" />
                </span>
              </button>
            ))}
          </div>

          {/* Sub-panel to the right */}
          {sub && (
            <div className="mt-1.5 w-full flex-shrink-0 animate-in fade-in slide-in-from-left-1 duration-150 sm:ml-1.5 sm:mt-0 sm:w-auto">
              {sub === 'model' && <ModelSub onClose={closeAll} />}
              {sub === 'context' && <ContextSub onClose={closeAll} />}
              {sub === 'task' && <TaskSub onClose={closeAll} />}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
