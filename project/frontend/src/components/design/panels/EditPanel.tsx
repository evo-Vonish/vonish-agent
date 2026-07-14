import { useEffect, useRef, useState } from 'react';
import { AlignCenter, AlignLeft, AlignRight, Check, Layers, PencilLine } from 'lucide-react';
import { useDesignStore } from '@/stores/designStore';
import { designBridge } from '@/lib/designBridge';
import { ensureDesignIds, stripRuntimeArtifacts, type ComputedReport } from '@/lib/designRuntime';
import { cn } from '@/lib/utils';

/**
 * Edit mode panel — a computed-style property inspector over the live canvas
 * selection, wrapped in a draft-session boundary (Save / Discard).
 *
 * FLOW: selecting an element (comment/edit modes emit design:selected → store
 * selectedAnchor) triggers a design:request-computed round-trip; the returned
 * ComputedReport seeds the inspector (getBoundingClientRect geometry + a
 * Simple-tier set of editable properties, seeded from getComputedStyle).
 *
 * Each edit applies LIVE to the iframe DOM via the bridge (applyStyle / setText)
 * and records a patch {designId, tag, prop, before, after} — `before` is the
 * computed value first seen for that element+prop. The draft accumulates across
 * elements until the user Saves (serialize → updatePageHtml + revision bump +
 * event summary) or Discards (refreshCanvas reloads the frozen source).
 *
 * The stored source is untouched until Save; the live DOM is the draft surface,
 * so Save must NOT reload the frame (canvas invariant).
 */

interface Patch {
  designId: string;
  tag: string;
  /** css property name, or the literal 'textContent' for the text control. */
  prop: string;
  before: string;
  after: string;
}

interface Form {
  text: string;
  fontSize: string;
  fontWeight: string;
  color: string;
  backgroundColor: string;
  borderRadius: string;
  padding: string;
  textAlign: string;
}

const EMPTY_FORM: Form = {
  text: '',
  fontSize: '',
  fontWeight: '',
  color: '',
  backgroundColor: '',
  borderRadius: '',
  padding: '',
  textAlign: '',
};

const WEIGHT_OPTIONS = ['400', '500', '600', '700', '900'];
const inputCls =
  'w-full rounded-md border border-border bg-surface px-2 py-1 text-xs text-foreground outline-none focus:ring-1 focus:ring-primary/30';

const sizingLabel = (s: ComputedReport['sizing']) =>
  s === 'hug' ? '自适应' : s === 'fixed' ? '固定' : '填充';

const normEq = (a: string, b: string) => a.trim().toLowerCase() === b.trim().toLowerCase();

const clip = (s: string, n = 24) => (s.length > n ? `${s.slice(0, n)}…` : s);

/** rgb(a)/hex computed color → #rrggbb (empty string for fully transparent). */
function rgbToHex(v?: string): string {
  if (!v) return '';
  const s = v.trim();
  if (s.startsWith('#')) return s.toLowerCase();
  const m = s.match(/rgba?\(([^)]+)\)/i);
  if (!m) return '';
  const parts = m[1].split(',').map((x) => x.trim());
  const a = parts.length >= 4 ? parseFloat(parts[3]) : 1;
  if (a === 0) return '';
  const r = parseFloat(parts[0]);
  const g = parseFloat(parts[1]);
  const b = parseFloat(parts[2]);
  if ([r, g, b].some((n) => Number.isNaN(n))) return '';
  const to2 = (n: number) => Math.max(0, Math.min(255, Math.round(n))).toString(16).padStart(2, '0');
  return `#${to2(r)}${to2(g)}${to2(b)}`;
}

function normalizeWeight(v?: string): string {
  if (!v) return '400';
  if (v === 'normal') return '400';
  if (v === 'bold') return '700';
  const n = parseInt(v, 10);
  return Number.isFinite(n) ? String(n) : '400';
}

function normalizeAlign(v?: string): string {
  if (v === 'start') return 'left';
  if (v === 'end') return 'right';
  return v || 'left';
}

function seedForm(r: ComputedReport): Form {
  const s = r.styles;
  const px = (v?: string) => String(Math.round(parseFloat(v ?? '') || 0));
  return {
    text: r.textContent,
    fontSize: px(s.fontSize),
    fontWeight: normalizeWeight(s.fontWeight),
    color: rgbToHex(s.color),
    backgroundColor: rgbToHex(s.backgroundColor),
    borderRadius: px(s.borderRadius),
    padding: px(s.paddingTop),
    textAlign: normalizeAlign(s.textAlign),
  };
}

/** The [prop, displayValue] pairs used to seed patch baselines from a report. */
function baselinePairs(r: ComputedReport): [string, string][] {
  const f = seedForm(r);
  return [
    ['textContent', r.textContent],
    ['font-size', `${f.fontSize}px`],
    ['font-weight', f.fontWeight],
    ['color', f.color],
    ['background-color', f.backgroundColor || 'transparent'],
    ['border-radius', `${f.borderRadius}px`],
    ['padding', `${f.padding}px`],
    ['text-align', f.textAlign],
  ];
}

export function EditPanel() {
  const anchor = useDesignStore((s) => s.selectedAnchor);
  const editDirty = useDesignStore((s) => s.editDirty);
  const activePageId = useDesignStore((s) => s.activePageId);

  const [report, setReport] = useState<ComputedReport | null>(null);
  const [form, setForm] = useState<Form>(EMPTY_FORM);
  const [patches, setPatches] = useState<Patch[]>([]);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  // Refs the debounced commits + subscriptions read synchronously so they never
  // act on a stale selection or a stale patch list.
  const currentIdRef = useRef<string | null>(null);
  const tagRef = useRef<string>('');
  const baselineRef = useRef<Record<string, string>>({});
  const patchesRef = useRef<Patch[]>([]);
  const timersRef = useRef<Record<string, number>>({});
  const pendingRef = useRef<Record<string, () => void>>({});

  // ── debounce plumbing ────────────────────────────────────────────────────
  const schedule = (prop: string, fn: () => void) => {
    const timers = timersRef.current;
    if (timers[prop]) window.clearTimeout(timers[prop]);
    pendingRef.current[prop] = fn;
    timers[prop] = window.setTimeout(() => {
      delete timers[prop];
      delete pendingRef.current[prop];
      fn();
    }, 300);
  };
  const flushPending = () => {
    const timers = timersRef.current;
    Object.keys(pendingRef.current).forEach((prop) => {
      const fn = pendingRef.current[prop];
      if (timers[prop]) window.clearTimeout(timers[prop]);
      delete timers[prop];
      delete pendingRef.current[prop];
      fn();
    });
  };
  const clearTimers = () => {
    Object.values(timersRef.current).forEach((t) => window.clearTimeout(t));
    timersRef.current = {};
    pendingRef.current = {};
  };

  const resetDraft = () => {
    clearTimers();
    baselineRef.current = {};
    patchesRef.current = [];
    setPatches([]);
    setReport(null);
    setForm(EMPTY_FORM);
    setSaveError(null);
  };

  // ── patch recording ──────────────────────────────────────────────────────
  const recordPatch = (designId: string, tag: string, prop: string, after: string) => {
    const before = baselineRef.current[`${designId}:${prop}`] ?? '';
    const others = patchesRef.current.filter((p) => !(p.designId === designId && p.prop === prop));
    // reverting a prop back to its first-seen value drops the patch entirely
    const next = normEq(after, before) ? others : [...others, { designId, tag, prop, before, after }];
    patchesRef.current = next;
    setPatches(next);
    useDesignStore.getState().setEditDirty(next.length > 0);
  };

  // ── computed report round-trip ───────────────────────────────────────────
  useEffect(() => {
    const off = designBridge.on('design:computed', (msg) => {
      const r = msg.report;
      if (!r || r.designId !== currentIdRef.current) return; // stale / other element
      setReport(r);
      setForm(seedForm(r));
      // seed baselines absent-only: an element's original values must survive
      // re-selection within the same draft session.
      baselinePairs(r).forEach(([prop, val]) => {
        const k = `${r.designId}:${prop}`;
        if (!(k in baselineRef.current)) baselineRef.current[k] = val;
      });
    });
    return off;
  }, []);

  // Selection change → (re)request computed styles for the new element.
  useEffect(() => {
    const id = anchor?.designId ?? null;
    currentIdRef.current = id;
    tagRef.current = anchor?.tag ?? '';
    if (id) {
      designBridge.requestComputed(id);
    } else {
      setReport(null);
      setForm(EMPTY_FORM);
    }
  }, [anchor]);

  // Page switch resets the whole draft session (the store already cleared
  // dirty + selection in selectPage; drop our local draft to match).
  useEffect(() => {
    resetDraft();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activePageId]);

  // Flush timers on unmount so a pending debounce can't fire into a dead panel.
  useEffect(() => () => clearTimers(), []);

  // ── control handlers ─────────────────────────────────────────────────────
  const onText = (raw: string) => {
    setForm((f) => ({ ...f, text: raw }));
    const designId = currentIdRef.current;
    const tag = tagRef.current;
    if (!designId) return;
    schedule('textContent', () => {
      designBridge.setText(designId, raw);
      recordPatch(designId, tag, 'textContent', raw);
    });
  };

  const onNumber = (cssProp: string, field: 'fontSize' | 'borderRadius' | 'padding', raw: string) => {
    setForm((f) => ({ ...f, [field]: raw }));
    const designId = currentIdRef.current;
    const tag = tagRef.current;
    if (!designId) return;
    const n = parseFloat(raw);
    if (raw.trim() === '' || Number.isNaN(n)) return; // don't commit an incomplete entry
    schedule(cssProp, () => {
      const after = `${n}px`;
      designBridge.applyStyle(designId, { [cssProp]: after });
      recordPatch(designId, tag, cssProp, after);
    });
  };

  const onColor = (cssProp: string, field: 'color' | 'backgroundColor', raw: string) => {
    setForm((f) => ({ ...f, [field]: raw }));
    const designId = currentIdRef.current;
    const tag = tagRef.current;
    if (!designId) return;
    const hex = raw.trim();
    if (!/^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/.test(hex)) return; // wait for a valid hex
    schedule(cssProp, () => {
      designBridge.applyStyle(designId, { [cssProp]: hex });
      recordPatch(designId, tag, cssProp, hex.toLowerCase());
    });
  };

  const onSegment = (cssProp: string, field: 'fontWeight' | 'textAlign', value: string) => {
    setForm((f) => ({ ...f, [field]: value }));
    const designId = currentIdRef.current;
    const tag = tagRef.current;
    if (!designId) return;
    designBridge.applyStyle(designId, { [cssProp]: value });
    recordPatch(designId, tag, cssProp, value);
  };

  // ── draft actions ────────────────────────────────────────────────────────
  const onDiscard = () => {
    resetDraft();
    // reloads the frozen source into the iframe and clears store dirty/selection
    useDesignStore.getState().refreshCanvas();
  };

  const onSave = async () => {
    setSaving(true);
    setSaveError(null);
    flushPending(); // land any in-flight debounced edits before serializing
    const html = await designBridge.requestSerialized();
    if (html == null) {
      setSaveError('画布未响应，保存失败');
      setSaving(false);
      return;
    }
    const state = useDesignStore.getState();
    const pageId = state.activePageId;
    const page = state.pages.find((p) => p.id === pageId);
    if (!pageId || !page) {
      setSaveError('画布未响应，保存失败');
      setSaving(false);
      return;
    }
    const list = patchesRef.current;
    const parts = list.map(
      (p) => `${p.tag}[${p.designId}].${p.prop}: ${clip(p.before)} → ${clip(p.after)}`,
    );
    const shown = parts.slice(0, 5).join('；');
    const extra = parts.length > 5 ? `；等${parts.length - 5}处` : '';
    const event = `用户通过 Edit 修改页面「${page.title}」(修订 ${page.revision + 1})，共 ${list.length} 处：${shown}${extra}。`;
    state.updatePageHtml(pageId, ensureDesignIds(stripRuntimeArtifacts(html)), {
      bumpRevision: true,
      event,
    });
    state.setEditDirty(false);
    // clear the local draft but DO NOT refreshCanvas — the live DOM already
    // shows the saved result (canvas invariant).
    clearTimers();
    baselineRef.current = {};
    patchesRef.current = [];
    setPatches([]);
    setSaving(false);
    // 保存完成 → 收起覆盖层(清空选区;再次点选元素即可开启新一轮编辑)
    useDesignStore.getState().setSelectedAnchor(null);
    designBridge.clearSelection();
  };

  const ready = report != null && anchor?.designId === report.designId;

  // Close the overlay (finish editing). Any unsaved live patches stay in the
  // iframe + store dirty flag — reselecting an element reopens the session.
  const onFinish = () => {
    useDesignStore.getState().setSelectedAnchor(null);
    designBridge.clearSelection();
  };

  // Rendered as an OVERLAY covering the chat column while (edit mode +
  // selection); DesignWorkspace gates mounting — no side panel involved.
  return (
    <div className="absolute inset-0 z-30 flex flex-col overflow-hidden border-r border-border bg-surface">
      <div className="flex h-12 flex-shrink-0 items-center justify-between gap-2 border-b border-border px-4">
        <span className="text-sm font-medium text-foreground">编辑</span>
        <button
          type="button"
          onClick={onFinish}
          title="完成编辑并返回对话"
          className="flex items-center gap-1 rounded-md border border-border px-2 py-1 text-[11px] font-medium text-foreground-muted transition-colors hover:bg-surface-hover hover:text-foreground"
        >
          <Check className="h-3 w-3" />
          完成
        </button>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">
      {editDirty && (
        <div className="flex flex-col gap-2 border-b border-border bg-primary/10 px-4 py-3">
          <div className="flex items-center gap-1.5">
            <PencilLine className="h-3.5 w-3.5 flex-shrink-0 text-primary" />
            <span className="text-xs font-medium text-foreground">
              未保存的编辑 ({patches.length} 处)
            </span>
          </div>
          {saveError && <p className="text-[11px] text-error">{saveError}</p>}
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onDiscard}
              disabled={saving}
              className="flex-1 rounded-md border border-border px-2 py-1 text-xs text-foreground-muted transition-colors hover:bg-surface-hover hover:text-foreground disabled:opacity-50"
            >
              放弃
            </button>
            <button
              type="button"
              onClick={onSave}
              disabled={saving}
              className="flex-1 rounded-md bg-primary/15 px-2 py-1 text-xs font-medium text-primary ring-1 ring-primary/25 transition-colors hover:ring-primary/30 disabled:opacity-50"
            >
              {saving ? '保存中…' : '保存'}
            </button>
          </div>
        </div>
      )}

      {anchor?.designId ? (
        <div className="flex flex-col gap-4 p-4">
          {/* header — reverse-engineered readouts, not source values */}
          <div className="flex flex-col gap-1">
            <div className="flex items-baseline gap-1.5 text-xs">
              <span className="font-medium text-foreground">&lt;{anchor.tag}&gt;</span>
              <span className="truncate text-foreground-subtle">[{anchor.designId}]</span>
            </div>
            <div className="text-[11px] text-foreground-muted">
              {ready
                ? `W ${report.rect.width} × H ${report.rect.height} · ${sizingLabel(report.sizing)}`
                : '测量中…'}
            </div>
          </div>

          {ready ? (
            <div className="flex flex-col gap-3">
              <Field label="文本">
                <textarea
                  rows={2}
                  value={form.text}
                  onChange={(e) => onText(e.target.value)}
                  className={cn(inputCls, 'resize-none')}
                />
              </Field>

              <Field label="字号">
                <div className="flex items-center gap-1.5">
                  <input
                    type="number"
                    value={form.fontSize}
                    onChange={(e) => onNumber('font-size', 'fontSize', e.target.value)}
                    className={inputCls}
                  />
                  <span className="text-[11px] text-foreground-subtle">px</span>
                </div>
              </Field>

              <Field label="字重">
                <Segmented
                  value={form.fontWeight}
                  options={WEIGHT_OPTIONS.map((w) => ({ value: w, label: w }))}
                  onChange={(v) => onSegment('font-weight', 'fontWeight', v)}
                />
              </Field>

              <Field label="颜色">
                <div className="flex items-center gap-1.5">
                  <span
                    className="h-6 w-6 flex-shrink-0 rounded border border-border"
                    style={{ background: form.color || 'transparent' }}
                  />
                  <input
                    type="text"
                    value={form.color}
                    placeholder="#000000"
                    onChange={(e) => onColor('color', 'color', e.target.value)}
                    className={inputCls}
                  />
                </div>
              </Field>

              <Field label="背景色">
                <div className="flex items-center gap-1.5">
                  <span
                    className="h-6 w-6 flex-shrink-0 rounded border border-border"
                    style={{ background: form.backgroundColor || 'transparent' }}
                  />
                  <input
                    type="text"
                    value={form.backgroundColor}
                    placeholder="透明"
                    onChange={(e) => onColor('background-color', 'backgroundColor', e.target.value)}
                    className={inputCls}
                  />
                </div>
              </Field>

              <Field label="圆角">
                <div className="flex items-center gap-1.5">
                  <input
                    type="number"
                    value={form.borderRadius}
                    onChange={(e) => onNumber('border-radius', 'borderRadius', e.target.value)}
                    className={inputCls}
                  />
                  <span className="text-[11px] text-foreground-subtle">px</span>
                </div>
              </Field>

              <Field label="内边距">
                <div className="flex items-center gap-1.5">
                  <input
                    type="number"
                    value={form.padding}
                    onChange={(e) => onNumber('padding', 'padding', e.target.value)}
                    className={inputCls}
                  />
                  <span className="text-[11px] text-foreground-subtle">px</span>
                </div>
              </Field>

              <Field label="对齐">
                <Segmented
                  value={form.textAlign}
                  options={[
                    { value: 'left', label: <AlignLeft className="mx-auto h-3.5 w-3.5" /> },
                    { value: 'center', label: <AlignCenter className="mx-auto h-3.5 w-3.5" /> },
                    { value: 'right', label: <AlignRight className="mx-auto h-3.5 w-3.5" /> },
                  ]}
                  onChange={(v) => onSegment('text-align', 'textAlign', v)}
                />
              </Field>
            </div>
          ) : (
            <p className="text-xs text-foreground-subtle">正在读取计算样式…</p>
          )}
        </div>
      ) : (
        <div className="flex flex-col items-center gap-2 p-4 text-center">
          <Layers className="mt-6 h-5 w-5 text-foreground-subtle" />
          <p className="text-xs text-foreground-muted">点击画布中的元素开始编辑</p>
        </div>
      )}
      </div>
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      <label className="text-[11px] font-medium text-foreground-muted">{label}</label>
      {children}
    </div>
  );
}

function Segmented({
  value,
  options,
  onChange,
}: {
  value: string;
  options: { value: string; label: React.ReactNode }[];
  onChange: (value: string) => void;
}) {
  return (
    <div className="flex gap-0.5 rounded-md border border-border bg-surface p-0.5">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          onClick={() => onChange(o.value)}
          className={cn(
            'flex-1 rounded px-1.5 py-1 text-[11px] transition-colors',
            value === o.value
              ? 'bg-primary/15 text-primary'
              : 'text-foreground-muted hover:text-foreground',
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}
