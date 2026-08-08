import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AlertTriangle, RotateCcw, Save, SlidersHorizontal, X } from 'lucide-react';
import { ToolToggle } from '@/components/tools/ToolToggle';
import { useDesignStore } from '@/stores/designStore';
import { designBridge } from '@/lib/designBridge';
import { validatePropValue, updatePropDefaults, type PropDefinition } from '@/lib/designRuntime';
import { cn } from '@/lib/utils';

/**
 * Tweaks mode panel — the deterministic local parameter system (P0, no LLM
 * round-trip). Renders typed controls from the page's declared prop schema
 * (designStore.propSchema, reported by the canvas runtime's design:ready) and
 * pushes every change straight to the iframe via designBridge.applyProps.
 *
 * The validation contract is DOUBLE-enforced: every edit passes through
 * validatePropValue (host twin of the runtime's clamp) BEFORE it is persisted
 * or applied — the reverse-engineering found the reference panel skipped this;
 * we do not. The runtime posting design:prop-warning is the second layer.
 *
 * State model: the store's page.propValues is the single source of truth.
 * Controls merge {declared defaults, ...propValues}. Text-like inputs keep a
 * short-lived local draft buffer (debounced ~300ms) purely so keystrokes read
 * back smoothly; nothing else is cached locally, so a mid-edit page switch just
 * re-derives from the store.
 */

/** Stringify a value for the save-as-defaults event line handed to the agent. */
function fmtValue(v: unknown): string {
  if (typeof v === 'boolean') return v ? 'true' : 'false';
  return String(v);
}

export function TweaksPanel() {
  const schema = useDesignStore((s) => s.propSchema);
  const pages = useDesignStore((s) => s.pages);
  const activePageId = useDesignStore((s) => s.activePageId);
  const page = useMemo(
    () => pages.find((p) => p.id === activePageId) ?? null,
    [pages, activePageId],
  );

  // declared defaults from the live schema; merged with the page's tweak overrides
  const defaults = useMemo(() => {
    const m: Record<string, unknown> = {};
    for (const d of schema) m[d.name] = d.default;
    return m;
  }, [schema]);
  const values = useMemo(
    () => ({ ...defaults, ...(page?.propValues ?? {}) }),
    [defaults, page?.propValues],
  );

  // Per-control host-validation warnings (text-error line under the control).
  const [warnings, setWarnings] = useState<Record<string, string | undefined>>({});
  // Latest runtime (second-layer) warning — dismissible banner at the top.
  const [runtimeWarning, setRuntimeWarning] = useState<{ name: string; message: string } | null>(
    null,
  );
  // Debounce buffers for text-like inputs (string / number / free color).
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const draftsRef = useRef<Record<string, string>>({});
  const timers = useRef<Record<string, number>>({});

  // A page switch invalidates every local buffer — the store is authoritative.
  useEffect(() => {
    Object.values(timers.current).forEach((t) => window.clearTimeout(t));
    timers.current = {};
    draftsRef.current = {};
    setDrafts({});
    setWarnings({});
    setRuntimeWarning(null);
  }, [activePageId]);

  // Clear pending debounces on unmount.
  useEffect(() => {
    const pending = timers.current;
    return () => Object.values(pending).forEach((t) => window.clearTimeout(t));
  }, []);

  // Second enforcement layer: surface runtime clamp warnings.
  useEffect(() => {
    const off = designBridge.on('design:prop-warning', (msg) => {
      setRuntimeWarning({ name: msg.name, message: msg.message });
    });
    return off;
  }, []);

  /** Validate → persist → apply. Reads the store fresh so it is safe against
   * stale closures (e.g. a debounced commit) and always targets the live page. */
  const applyChange = useCallback((def: PropDefinition, raw: unknown) => {
    const { value, warning } = validatePropValue(def, raw);
    setWarnings((w) => ({ ...w, [def.name]: warning }));
    const state = useDesignStore.getState();
    const pid = state.activePageId;
    if (!pid) return;
    const pg = state.pages.find((p) => p.id === pid);
    const defMap: Record<string, unknown> = {};
    for (const d of state.propSchema) defMap[d.name] = d.default;
    // FULL map — the runtime resets any missing key to its declared default.
    const nextValues = { ...defMap, ...(pg?.propValues ?? {}), [def.name]: value };
    state.setPropValue(pid, def.name, value);
    designBridge.applyProps(nextValues);
  }, []);

  // ── text-like debounce helpers ───────────────────────────────────────────
  const setDraft = useCallback((name: string, raw: string) => {
    const next = { ...draftsRef.current, [name]: raw };
    draftsRef.current = next;
    setDrafts(next);
  }, []);

  const dropDraft = useCallback((name: string) => {
    if (!(name in draftsRef.current)) return;
    const next = { ...draftsRef.current };
    delete next[name];
    draftsRef.current = next;
    setDrafts(next);
  }, []);

  const scheduleCommit = useCallback(
    (def: PropDefinition, raw: string) => {
      setDraft(def.name, raw);
      window.clearTimeout(timers.current[def.name]);
      timers.current[def.name] = window.setTimeout(() => {
        delete timers.current[def.name];
        // wait for more input (or a blur) before committing an empty number
        if (def.type === 'number' && raw.trim() === '') return;
        applyChange(def, raw);
      }, 300);
    },
    [applyChange, setDraft],
  );

  /** Flush immediately (blur / Enter) and reconcile the input to the stored,
   * validated value by dropping the draft. */
  const flushDraft = useCallback(
    (def: PropDefinition) => {
      window.clearTimeout(timers.current[def.name]);
      delete timers.current[def.name];
      const raw = draftsRef.current[def.name];
      dropDraft(def.name);
      if (raw === undefined) return;
      if (def.type === 'number' && raw.trim() === '') return; // empty → revert
      applyChange(def, raw);
    },
    [applyChange, dropDraft],
  );

  const displayText = useCallback(
    (def: PropDefinition): string => {
      if (def.name in drafts) return drafts[def.name];
      const v = values[def.name];
      return v == null ? '' : String(v);
    },
    [drafts, values],
  );

  // ── grouping ─────────────────────────────────────────────────────────────
  const groups = useMemo(() => {
    const named = new Map<string, PropDefinition[]>();
    const ungrouped: PropDefinition[] = [];
    for (const def of schema) {
      const sec = typeof def.section === 'string' ? def.section.trim() : '';
      if (sec) {
        const arr = named.get(sec) ?? [];
        arr.push(def);
        named.set(sec, arr);
      } else {
        ungrouped.push(def);
      }
    }
    const result: { key: string; label: string; defs: PropDefinition[] }[] = [];
    for (const [label, defs] of named) result.push({ key: label, label, defs });
    if (ungrouped.length) result.push({ key: '__ungrouped__', label: '其他', defs: ungrouped });
    return result;
  }, [schema]);

  const dirty = !!page?.propValues && Object.keys(page.propValues).length > 0;

  // ── footer actions ───────────────────────────────────────────────────────
  const handleReset = useCallback(() => {
    const state = useDesignStore.getState();
    const pid = state.activePageId;
    if (!pid) return;
    Object.values(timers.current).forEach((t) => window.clearTimeout(t));
    timers.current = {};
    draftsRef.current = {};
    setDrafts({});
    setWarnings({});
    setRuntimeWarning(null);
    state.resetPropValues(pid);
    designBridge.applyProps({}); // runtime falls back to declared defaults
  }, []);

  const handleSaveDefaults = useCallback(() => {
    const state = useDesignStore.getState();
    const pid = state.activePageId;
    const pg = state.pages.find((p) => p.id === pid);
    if (!pid || !pg?.html) return;
    const defMap: Record<string, unknown> = {};
    for (const d of state.propSchema) defMap[d.name] = d.default;
    const merged = { ...defMap, ...(pg.propValues ?? {}) };
    const nextHtml = updatePropDefaults(pg.html, merged);
    const changed = Object.entries(pg.propValues ?? {})
      .map(([k, v]) => `${k}=${fmtValue(v)}`)
      .join('、');
    state.updatePageHtml(pid, nextHtml, {
      bumpRevision: true,
      event: `用户将页面「${pg.title}」的微调参数保存为默认值(修订 ${pg.revision + 1})：${changed}。`,
    });
    state.resetPropValues(pid); // current == defaults now
    Object.values(timers.current).forEach((t) => window.clearTimeout(t));
    timers.current = {};
    draftsRef.current = {};
    setDrafts({});
    setWarnings({});
    setRuntimeWarning(null);
    // Reload the frame so the runtime re-reports the newly-baked defaults as the
    // schema — otherwise the controls would snap back to the stale old defaults
    // while the canvas keeps showing the saved look.
    state.refreshCanvas();
  }, []);

  // ── control renderers ────────────────────────────────────────────────────
  const renderControl = (def: PropDefinition) => {
    if (def.type === 'boolean') {
      return (
        <div key={def.name} className="flex flex-col gap-1">
          <div className="flex items-center justify-between gap-2">
            <label className="min-w-0 flex-1 truncate text-xs font-medium text-foreground">
              {def.label ?? def.name}
            </label>
            <ToolToggle
              enabled={Boolean(values[def.name])}
              onToggle={() => applyChange(def, !values[def.name])}
            />
          </div>
          {warnings[def.name] && <p className="text-[11px] text-error">{warnings[def.name]}</p>}
        </div>
      );
    }

    return (
      <div key={def.name} className="flex flex-col gap-1.5">
        <label className="text-xs font-medium text-foreground">{def.label ?? def.name}</label>
        {renderInput(def)}
        {warnings[def.name] && <p className="text-[11px] text-error">{warnings[def.name]}</p>}
      </div>
    );
  };

  const renderInput = (def: PropDefinition) => {
    const options = Array.isArray(def.options) ? def.options : [];

    if (def.type === 'number') {
      return (
        <div className="flex items-center rounded-md border border-border bg-surface transition-colors focus-within:border-primary/40 focus-within:ring-1 focus-within:ring-primary/25">
          <input
            type="number"
            value={displayText(def)}
            min={def.min}
            max={def.max}
            step={def.step}
            onChange={(e) => scheduleCommit(def, e.target.value)}
            onBlur={() => flushDraft(def)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') (e.target as HTMLInputElement).blur();
            }}
            className="w-full min-w-0 bg-transparent px-2.5 py-1.5 text-xs text-foreground outline-none"
          />
          {def.unit && (
            <span className="flex-shrink-0 select-none pr-2.5 text-[11px] text-foreground-subtle">
              {def.unit}
            </span>
          )}
        </div>
      );
    }

    if (def.type === 'enum') {
      if (options.length > 4) {
        return (
          <select
            value={String(values[def.name])}
            onChange={(e) => {
              const opt = options.find((o) => String(o) === e.target.value);
              applyChange(def, opt);
            }}
            className="w-full rounded-md border border-border bg-surface px-2.5 py-1.5 text-xs text-foreground outline-none transition-colors focus:border-primary/40 focus:ring-1 focus:ring-primary/25"
          >
            {options.map((o) => (
              <option key={String(o)} value={String(o)}>
                {String(o)}
              </option>
            ))}
          </select>
        );
      }
      return (
        <div className="flex gap-1 rounded-md border border-border bg-surface p-0.5">
          {options.map((o) => {
            const active = values[def.name] === o;
            return (
              <button
                key={String(o)}
                type="button"
                onClick={() => applyChange(def, o)}
                className={cn(
                  'flex-1 truncate rounded px-2 py-1 text-[11px] font-medium transition-colors',
                  active
                    ? 'bg-primary/15 text-primary ring-1 ring-primary/30'
                    : 'text-foreground-muted hover:bg-surface-hover hover:text-foreground',
                )}
              >
                {String(o)}
              </button>
            );
          })}
        </div>
      );
    }

    if (def.type === 'color') {
      if (options.length > 0) {
        return (
          <div className="flex flex-wrap gap-1.5">
            {options.map((o) => {
              const active = values[def.name] === o;
              return (
                <button
                  key={String(o)}
                  type="button"
                  title={String(o)}
                  onClick={() => applyChange(def, o)}
                  style={{ backgroundColor: String(o) }}
                  className={cn(
                    'h-6 w-6 rounded-md border border-border transition-transform',
                    active
                      ? 'ring-2 ring-primary/60 ring-offset-1 ring-offset-surface'
                      : 'hover:scale-110',
                  )}
                />
              );
            })}
          </div>
        );
      }
      // free color: swatch preview + text input fallback
      const raw = displayText(def);
      return (
        <div className="flex items-center gap-2">
          <span
            className="h-7 w-7 flex-shrink-0 rounded-md border border-border"
            style={{ backgroundColor: raw || 'transparent' }}
          />
          <input
            type="text"
            value={raw}
            placeholder="#RRGGBB"
            onChange={(e) => scheduleCommit(def, e.target.value)}
            onBlur={() => flushDraft(def)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') (e.target as HTMLInputElement).blur();
            }}
            className="w-full min-w-0 rounded-md border border-border bg-surface px-2.5 py-1.5 text-xs text-foreground outline-none transition-colors focus:border-primary/40 focus:ring-1 focus:ring-primary/25"
          />
        </div>
      );
    }

    // string
    return (
      <input
        type="text"
        value={displayText(def)}
        onChange={(e) => scheduleCommit(def, e.target.value)}
        onBlur={() => flushDraft(def)}
        onKeyDown={(e) => {
          if (e.key === 'Enter') (e.target as HTMLInputElement).blur();
        }}
        className="w-full rounded-md border border-border bg-surface px-2.5 py-1.5 text-xs text-foreground outline-none transition-colors focus:border-primary/40 focus:ring-1 focus:ring-primary/25"
      />
    );
  };

  // Rendered as the BODY of the toolbar 微调 dropdown card (no side panel).
  return (
    <div className="flex max-h-[65dvh] w-[calc(100vw-24px)] max-w-80 flex-col overflow-hidden sm:max-h-[65vh]">
      <div className="flex h-10 flex-shrink-0 items-center justify-between border-b border-border px-3.5">
        <span className="text-xs font-medium text-foreground">微调</span>
        {schema.length > 0 && (
          <span className="rounded-full bg-primary/10 px-1.5 py-0.5 text-[10px] font-medium text-primary">
            {schema.length}
          </span>
        )}
      </div>
      <div className="flex min-h-0 flex-col">
        {runtimeWarning && (
          <div className="flex flex-shrink-0 items-start gap-2 border-b border-border bg-error/10 px-4 py-2">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 flex-shrink-0 text-error" />
            <p className="min-w-0 flex-1 text-[11px] text-error">
              运行时校验 · {runtimeWarning.name}：{runtimeWarning.message}
            </p>
            <button
              type="button"
              onClick={() => setRuntimeWarning(null)}
              title="忽略"
              className="flex-shrink-0 text-error transition-opacity hover:opacity-70"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )}

        <div className="min-h-0 flex-1 overflow-y-auto">
          {schema.length === 0 ? (
            <div className="flex flex-col items-center gap-2 p-4 text-center">
              <SlidersHorizontal className="mt-6 h-5 w-5 text-foreground-subtle" />
              <p className="text-xs text-foreground-muted">
                该设计暂未暴露可调参数，可以让 澈 添加
              </p>
            </div>
          ) : (
            <div className="flex flex-col gap-5 p-4">
              {groups.map((group) => (
                <section key={group.key} className="flex flex-col gap-3">
                  <h3 className="px-0.5 text-[10px] font-semibold uppercase tracking-wide text-foreground-subtle">
                    {group.label}
                  </h3>
                  <div className="flex flex-col gap-3.5">{group.defs.map(renderControl)}</div>
                </section>
              ))}
            </div>
          )}
        </div>

        {schema.length > 0 && dirty && (
          <div className="flex flex-shrink-0 items-center gap-2 border-t border-border bg-surface p-3">
            <button
              type="button"
              onClick={handleReset}
              className="flex flex-1 items-center justify-center gap-1.5 rounded-md border border-border px-2.5 py-1.5 text-xs font-medium text-foreground-muted transition-colors hover:bg-surface-hover hover:text-foreground"
            >
              <RotateCcw className="h-3.5 w-3.5 flex-shrink-0" />
              <span>重置</span>
            </button>
            <button
              type="button"
              onClick={handleSaveDefaults}
              disabled={!page?.html}
              className="flex flex-1 items-center justify-center gap-1.5 rounded-md bg-primary/15 px-2.5 py-1.5 text-xs font-medium text-primary ring-1 ring-primary/25 transition-colors hover:bg-primary/10 hover:ring-primary/30 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Save className="h-3.5 w-3.5 flex-shrink-0" />
              <span>保存为默认值</span>
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
