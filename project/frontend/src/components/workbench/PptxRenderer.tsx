import { useEffect, useMemo, useRef, useState } from 'react';
import { History, LayoutGrid, Quote, RotateCcw, ShieldAlert, ShieldCheck } from 'lucide-react';
import { cn } from '@/lib/utils';
import { previewWorkspaceFile, readWorkspaceFile, revertPresentation, type SlideElement, type SlideInfo } from '@/services/api';
import { useReferenceStore, type NewReference } from '@/stores/referenceStore';
import { useUIStore } from '@/stores/uiStore';
import { useWorkbenchStore, type WorkbenchTab } from '@/stores/workbenchStore';
import type { DeckManifest, DeliveryGrade, ElementBox, SlideMeta, ValidatorIssue } from '@/types/ppt';
import { useDocumentPreview } from './useDocumentPreview';
import { useSelectable } from './useSelectable';
import { CenteredMessage, ErrorView, LimitationBanner } from './RendererChrome';

// ── reference drafts (structural element preview) ───────────────────────────
function slideDraft(tab: WorkbenchTab, slide: SlideInfo): NewReference {
  const body = slide.elements.map((e) => e.text).filter(Boolean).join('\n');
  return {
    sourceType: 'slide',
    title: `${tab.title} · Slide ${slide.index + 1}`,
    preview: `${slide.title}\n${body}`.slice(0, 600),
    location: { filePath: tab.path, workspaceId: tab.workspaceId ?? undefined, slideIndex: slide.index },
  };
}
function elementDraft(tab: WorkbenchTab, slideIndex: number, el: SlideElement): NewReference {
  return {
    sourceType: 'slide-element',
    title: `${tab.title} · S${slideIndex + 1} ${el.type}`,
    preview: (el.text || `[${el.type}]`).slice(0, 500),
    location: { filePath: tab.path, workspaceId: tab.workspaceId ?? undefined, slideIndex, elementId: el.id, blockType: el.type },
  };
}

// ── reference drafts (manifest slides_meta) ─────────────────────────────────
function metaSlideDraft(tab: WorkbenchTab, meta: SlideMeta): NewReference {
  const body = meta.elements.map((e) => e.text).filter(Boolean).join('\n');
  return {
    sourceType: 'slide',
    title: `${tab.title} · Slide ${meta.slide_index + 1}`,
    preview: `${meta.title}\n${body}`.slice(0, 600),
    location: { filePath: tab.path, workspaceId: tab.workspaceId ?? undefined, slideIndex: meta.slide_index },
  };
}
function metaElementDraft(tab: WorkbenchTab, slideIndex: number, el: ElementBox): NewReference {
  return {
    sourceType: 'slide-element',
    title: `${tab.title} · S${slideIndex + 1} ${el.type}`,
    preview: (el.text || `[${el.type}]`).slice(0, 500),
    location: { filePath: tab.path, workspaceId: tab.workspaceId ?? undefined, slideIndex, elementId: el.element_id, blockType: el.type },
  };
}
function issueFixDraft(tab: WorkbenchTab, slideIndex: number, issue: ValidatorIssue, el: ElementBox | null): NewReference {
  const fix = issue.suggested_fix?.action ? `（建议动作：${issue.suggested_fix.action}）` : '';
  return {
    sourceType: el ? 'slide-element' : 'slide',
    title: `${tab.title} · S${slideIndex + 1} 修复 ${issue.type}`,
    preview: (el?.text || issue.message).slice(0, 400),
    instruction: `请用 patch_presentation 修复这个问题：${issue.message}${fix}`,
    location: { filePath: tab.path, workspaceId: tab.workspaceId ?? undefined, slideIndex, elementId: el?.element_id, blockType: el?.type },
  };
}

/** Derive `<...>/deck.manifest.json` from a `<...>/deck.pptx` path. */
function manifestPathFor(path: string | undefined): string | null {
  if (!path || !path.toLowerCase().endsWith('.pptx')) return null;
  // Only the engine-produced "deck.pptx" carries a sidecar manifest.
  if (!/deck\.pptx$/i.test(path)) return null;
  return path.replace(/deck\.pptx$/i, 'deck.manifest.json');
}

interface ManifestState {
  status: 'loading' | 'present' | 'absent';
  manifest: DeckManifest | null;
  reload: () => void;
}

/** Loads the sidecar deck manifest, if one exists, for a .pptx tab. */
function useDeckManifest(workspaceId: string | null | undefined, path: string | undefined): ManifestState {
  const [state, setState] = useState<Omit<ManifestState, 'reload'>>({ status: 'loading', manifest: null });
  const [nonce, setNonce] = useState(0);
  const reload = () => setNonce((n) => n + 1);
  // re-fetch when an agent patch/revert signals this artifact changed
  const externalRefresh = useWorkbenchStore((s) => s.artifactRefresh[`${workspaceId ?? ''}:${path ?? ''}`] ?? 0);

  useEffect(() => {
    let alive = true;
    const manifestPath = manifestPathFor(path);
    if (!workspaceId || !manifestPath) {
      setState({ status: 'absent', manifest: null });
      return;
    }
    setState({ status: 'loading', manifest: null });
    readWorkspaceFile(workspaceId, manifestPath)
      .then((res) => {
        if (!alive) return;
        try {
          const parsed = JSON.parse(res.content) as DeckManifest;
          if (parsed && Array.isArray(parsed.previews)) {
            setState({ status: 'present', manifest: parsed });
          } else {
            setState({ status: 'absent', manifest: null });
          }
        } catch {
          setState({ status: 'absent', manifest: null });
        }
      })
      .catch(() => {
        if (alive) setState({ status: 'absent', manifest: null });
      });
    return () => {
      alive = false;
    };
  }, [workspaceId, path, nonce, externalRefresh]);

  return { ...state, reload };
}

/** Loads a workspace PNG as a data URL, caching by path across re-renders. */
function useSlidePng(workspaceId: string | null | undefined, path: string | undefined) {
  const cache = useRef<Map<string, string>>(new Map());
  const [, force] = useState(0);

  useEffect(() => {
    let alive = true;
    if (!workspaceId || !path || cache.current.has(path)) return;
    previewWorkspaceFile(workspaceId, path)
      .then((res) => {
        if (!alive || !res?.content) return;
        const mime = res.mime_type || 'image/png';
        cache.current.set(path, `data:${mime};base64,${res.content}`);
        force((n) => n + 1);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [workspaceId, path]);

  return path ? cache.current.get(path) ?? null : null;
}

// ── validation grade styling ────────────────────────────────────────────────
const GRADE_LABEL: Record<DeliveryGrade, string> = {
  perfect: '完美',
  good: '良好',
  acceptable: '可交付',
  degraded: '降级',
  blocked: '阻断',
};
function gradeIsOk(grade: DeliveryGrade): boolean {
  return grade === 'perfect' || grade === 'good' || grade === 'acceptable';
}
/** Per-grade pill colors (dot + text + bg + border), matching the design's `.badge.<grade>` tokens. */
const GRADE_STYLE: Record<DeliveryGrade, { text: string; bg: string; border: string; dot: string }> = {
  perfect: { text: '#4be6a0', bg: 'rgba(75,230,160,0.12)', border: 'rgba(75,230,160,0.35)', dot: '#4be6a0' },
  good: { text: '#E3A455', bg: 'rgba(227,164,85,0.12)', border: 'rgba(227,164,85,0.35)', dot: '#E3A455' },
  acceptable: { text: '#D8B36A', bg: 'rgba(216,179,106,0.12)', border: 'rgba(216,179,106,0.35)', dot: '#D8B36A' },
  degraded: { text: '#FF965A', bg: 'rgba(255,150,90,0.12)', border: 'rgba(255,150,90,0.35)', dot: '#FF965A' },
  blocked: { text: '#FF6B7D', bg: 'rgba(255,107,125,0.12)', border: 'rgba(255,107,125,0.4)', dot: '#FF6B7D' },
};

function GradeBadge({ grade }: { grade: DeliveryGrade }) {
  const ok = gradeIsOk(grade);
  const s = GRADE_STYLE[grade] ?? GRADE_STYLE.good;
  return (
    <span
      className="inline-flex h-6 shrink-0 items-center gap-1.5 rounded-pill px-2.5 text-[11px] font-semibold"
      style={{ color: s.text, background: s.bg, border: `1px solid ${s.border}` }}
    >
      {ok ? <ShieldCheck className="h-3 w-3" /> : <ShieldAlert className="h-3 w-3" />}
      {(GRADE_LABEL[grade] ?? grade).toUpperCase()}
    </span>
  );
}

/** Thin segmented score bar: ok / warn / remaining, matching the design's `.valBarWrap`. */
function ValidationBar({ okPct, warnPct, errPct }: { okPct: number; warnPct: number; errPct: number }) {
  const rest = Math.max(0, 100 - okPct - warnPct - errPct);
  return (
    <div className="mt-2.5 flex h-1 overflow-hidden rounded-sm bg-white/[0.08]">
      {okPct > 0 && <div style={{ width: `${okPct}%`, background: '#4be6a0' }} />}
      {errPct > 0 && <div style={{ width: `${errPct}%`, background: '#FF6B7D' }} />}
      {warnPct > 0 && <div style={{ width: `${warnPct}%`, background: '#FF965A' }} />}
      {rest > 0 && <div style={{ width: `${rest}%`, background: 'rgba(235,230,220,0.1)' }} />}
    </div>
  );
}

type ViewMode = 'rendered' | 'structure';

/** One element hit-target over the rendered PNG. Hover/click feeds the shared floating toolbar. */
function RenderedElementHit({
  tab,
  slideIndex,
  el,
  active,
  sw,
  sh,
  onToggle,
}: {
  tab: WorkbenchTab;
  slideIndex: number;
  el: ElementBox;
  active: boolean;
  sw: number;
  sh: number;
  onToggle: () => void;
}) {
  const sel = useSelectable(() => metaElementDraft(tab, slideIndex, el), `pptx:${tab.id}:${el.element_id}`);
  return (
    <button
      {...sel}
      title={`${el.role} · ${el.element_id}`}
      onClick={(event) => { sel.onClick(event); onToggle(); }}
      className={cn(
        'absolute rounded-[2px] transition-colors',
        active
          ? 'border-2 border-[#E3A455] bg-[#E3A455]/10'
          : 'border border-transparent hover:border-[#E3A455]/50 hover:bg-[#E3A455]/[0.06]',
      )}
      style={{ left: `${(el.bbox[0] / sw) * 100}%`, top: `${(el.bbox[1] / sh) * 100}%`, width: `${(el.bbox[2] / sw) * 100}%`, height: `${(el.bbox[3] / sh) * 100}%` }}
    />
  );
}

/** One element hit-target in Structure mode (text overlay on white canvas). */
function StructureElementHit({
  tab,
  slideIndex,
  el,
  active,
  sw,
  sh,
  onSelect,
}: {
  tab: WorkbenchTab;
  slideIndex: number;
  el: ElementBox;
  active: boolean;
  sw: number;
  sh: number;
  onSelect: () => void;
}) {
  const sel = useSelectable(() => metaElementDraft(tab, slideIndex, el), `pptx:${tab.id}:${el.element_id}`);
  return (
    <div
      {...sel}
      onClick={(event) => { sel.onClick(event); onSelect(); }}
      className={cn(
        'absolute cursor-pointer overflow-hidden rounded-sm border p-1 text-[11px] leading-tight',
        active ? 'border-[#E3A455] bg-[#E3A455]/10' : 'border-transparent hover:border-[#E3A455]/40',
        el.role === 'title' || el.type === 'title' ? 'font-semibold text-[#1a1a1a]' : 'text-[#333333]',
      )}
      style={{ left: `${(el.bbox[0] / sw) * 100}%`, top: `${(el.bbox[1] / sh) * 100}%`, width: `${(el.bbox[2] / sw) * 100}%`, height: `${(el.bbox[3] / sh) * 100}%` }}
    >
      {el.text || (el.type === 'image' ? '🖼 图片' : `[${el.role}]`)}
    </div>
  );
}

/**
 * High-fidelity manifest-driven preview: rendered-PNG slides with a validation
 * overlay, plus a Structure mode reusing the manifest's `slides_meta` element
 * boxes for selection + 引用.
 */
function ManifestPptxRenderer({ tab, manifest, onReverted }: { tab: WorkbenchTab; manifest: DeckManifest; onReverted: () => void }) {
  const isMobile = useUIStore((s) => s.isMobile);
  const [active, setActive] = useState(0);
  const [mode, setMode] = useState<ViewMode>('rendered');
  const [selEl, setSelEl] = useState<string | null>(null);
  const [reverting, setReverting] = useState<string | null>(null);
  const [revertError, setRevertError] = useState<string | null>(null);
  const [showIssues, setShowIssues] = useState(true);
  const [inspectorTab, setInspectorTab] = useState<'issues' | 'element' | 'versions'>('issues');
  const addReference = useReferenceStore((s) => s.addReference);
  const reveal = useWorkbenchStore((s) => (s.reveal && s.reveal.tabId === tab.id ? s.reveal : null));

  const versions = manifest.versions ?? [];
  const visualFails = (manifest.visual_findings ?? []).filter((f) => !f.ok).length;

  async function handleRevert(versionId: string) {
    if (!tab.workspaceId || !tab.path || reverting) return;
    setReverting(versionId);
    setRevertError(null);
    try {
      await revertPresentation(tab.workspaceId, tab.path, versionId);
      onReverted(); // re-fetch manifest -> parent remounts with fresh previews
    } catch (err) {
      setRevertError(err instanceof Error ? err.message : '回退失败');
      setReverting(null);
    }
  }

  // previews drive the rail; slides_meta (if present) backs Structure mode.
  const previews = manifest.previews ?? [];
  const metaByIndex = useMemo(() => {
    const map = new Map<number, SlideMeta>();
    for (const m of manifest.slides_meta ?? []) map.set(m.slide_index, m);
    return map;
  }, [manifest.slides_meta]);

  const count = previews.length;
  const activeIdx = count > 0 ? Math.min(active, count - 1) : 0;
  const preview = previews[activeIdx];
  const meta = metaByIndex.get(preview?.slide_index ?? activeIdx) ?? null;

  useEffect(() => {
    if (reveal?.slideIndex != null) {
      setActive(reveal.slideIndex);
      setSelEl(reveal.elementId ?? null);
    }
  }, [reveal]);

  const mainPng = useSlidePng(tab.workspaceId, preview?.path);

  const grade = manifest.validation?.delivery_grade ?? 'good';
  const summary = manifest.validation?.summary;
  const errors = summary?.error_count ?? 0;
  const warnings = summary?.warning_count ?? 0;
  const autoFixed = summary?.auto_fixed ?? 0;

  const sw = preview?.width || 1280;
  const sh = preview?.height || 720;
  const selected = meta?.elements.find((e) => e.element_id === selEl) ?? null;

  // issues for the active slide + a quick element->severity lookup for the overlay
  const slideIdx = preview?.slide_index ?? activeIdx;
  const slideIssues = useMemo(
    () => (manifest.validation?.issues ?? []).filter((i) => i.slide_index === slideIdx),
    [manifest.validation, slideIdx],
  );
  const issueSeverityByElement = useMemo(() => {
    const map = new Map<string, 'error' | 'warning'>();
    for (const i of slideIssues) {
      const ids = [i.element_id, ...(i.element_ids ?? [])].filter(Boolean) as string[];
      for (const id of ids) {
        const prev = map.get(id);
        if (i.severity === 'error' || prev !== 'error') map.set(id, i.severity === 'error' ? 'error' : 'warning');
      }
    }
    return map;
  }, [slideIssues]);
  const elementById = (id: string | null | undefined) => meta?.elements.find((e) => e.element_id === id) ?? null;

  // No numeric score on the manifest — approximate the bar split from issue counts per slide.
  const totalIssues = errors + warnings;
  const issueDensity = count > 0 ? Math.min(1, totalIssues / count) : 0;
  const errPct = totalIssues > 0 ? issueDensity * (errors / totalIssues) * 100 : 0;
  const warnPct = totalIssues > 0 ? issueDensity * (warnings / totalIssues) * 100 : 0;

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* toolbar: filename-less strip carrying mode toggle + version history + issues */}
      <div className={cn('flex shrink-0 items-center gap-2.5 overflow-x-auto border-b border-border bg-surface', isMobile ? 'min-h-12 px-2' : 'h-[42px] px-3.5')}>
        <span className="font-mono-code text-[9.5px] tracking-wide text-foreground-subtle">MANIFEST</span>
        <div className="ml-auto flex items-center gap-2">
          <button
            onClick={() => setShowIssues((v) => !v)}
            title="在渲染图上标注问题元素"
            className={cn('flex items-center gap-1.5 rounded-md border px-2.5 text-[11px] transition-colors', isMobile ? 'h-10' : 'h-[26px]',
              showIssues ? 'border-primary/30 bg-primary/10 text-primary' : 'border-transparent text-foreground-subtle hover:bg-white/[0.06] hover:text-foreground')}
          >
            问题{slideIssues.length > 0 ? ` ${slideIssues.length}` : ''}
          </button>
          {/* version history / rollback */}
          {versions.length > 1 && (
            <div className={cn('flex items-center gap-1.5 rounded-md border border-transparent px-2 text-foreground-subtle hover:bg-white/[0.06]', isMobile ? 'h-10' : 'h-[26px]')} title="版本历史 / 回退">
              <History className="h-3 w-3" />
              <select
                value=""
                disabled={!!reverting}
                onChange={(e) => { if (e.target.value) void handleRevert(e.target.value); }}
                className="max-w-[150px] bg-transparent text-[11px] text-foreground-subtle outline-none disabled:opacity-50"
              >
                <option value="">{reverting ? `回退中…` : `版本历史 · v${versions.length}`}</option>
                {[...versions].reverse().map((v) => (
                  <option key={v.version_id} value={v.version_id} className="bg-surface-elevated text-foreground">
                    {v.version_id} · {v.kind}{v.label ? ` · ${v.label.slice(0, 16)}` : ''}
                  </option>
                ))}
              </select>
              {reverting && <RotateCcw className="h-3 w-3 animate-spin text-primary" />}
            </div>
          )}
          <div className="flex shrink-0 rounded-md bg-white/[0.05] p-0.5">
            <button
              onClick={() => setMode('rendered')}
              className={cn('rounded-sm px-2.5 py-1 text-[11px] transition-colors', isMobile && 'min-h-9', mode === 'rendered' ? 'bg-white/[0.11] font-semibold text-foreground' : 'text-foreground-subtle hover:text-foreground-muted')}
            >
              渲染
            </button>
            <button
              onClick={() => setMode('structure')}
              className={cn('flex items-center gap-1 rounded-sm px-2.5 py-1 text-[11px] transition-colors', isMobile && 'min-h-9', mode === 'structure' ? 'bg-white/[0.11] font-semibold text-foreground' : 'text-foreground-subtle hover:text-foreground-muted')}
            >
              <LayoutGrid className="h-3 w-3" /> 结构
            </button>
          </div>
        </div>
      </div>

      {/* validation header: grade badge + summary + auto-fix chip + score bar */}
      <div className={cn('shrink-0 border-b border-border bg-surface', isMobile ? 'px-3 py-2.5' : 'px-4 py-3')}>
        <div className="flex flex-wrap items-center gap-2.5">
          <GradeBadge grade={grade} />
          <span className="text-[11.5px] text-foreground-muted">
            {count} 页 · {errors} 错误 · {warnings} 警告
            {visualFails > 0 && <span title="L2 视觉检查未通过项"> · {visualFails} 视觉</span>}
            {!manifest.validation?.deliverable && <span className="text-[#FF6B7D]"> · 不可交付</span>}
          </span>
          <span className={cn('flex items-center gap-1.5 text-[10.5px] text-foreground-subtle', !isMobile && 'ml-auto')}>
            {autoFixed > 0 ? (<><b className="font-semibold text-primary">{autoFixed}</b>&nbsp;项已自动修复</>) : '无需修复'}
          </span>
        </div>
        <ValidationBar okPct={Math.max(0, 100 - errPct - warnPct)} warnPct={warnPct} errPct={errPct} />
      </div>
      {revertError && (
        <div className="shrink-0 border-b border-[#FF6B7D]/30 bg-[#2a1413] px-3 py-1 text-[11px] text-[#e58c87]">回退失败：{revertError}</div>
      )}

      <div className="flex min-h-0 flex-1">
        {/* thumbnail rail */}
        {!isMobile && <div className="w-[152px] shrink-0 space-y-2 overflow-y-auto border-r border-border bg-surface p-2">
          {previews.map((p, idx) => (
            <Thumbnail
              key={p.slide_id || idx}
              tab={tab}
              preview={p}
              active={idx === activeIdx}
              onClick={() => { setActive(idx); setSelEl(null); }}
            />
          ))}
        </div>}

        {/* main pane */}
        <div className={cn('min-h-0 flex-1 overflow-auto bg-[#0D0E10]', isMobile ? 'p-2' : 'p-4')}>
          <div className="mb-2 flex items-center gap-2">
            <span className="text-[12px] text-foreground-muted">Slide {activeIdx + 1} / {count}{preview?.title ? ` · ${preview.title}` : ''}</span>
            <button
              onClick={() => meta && addReference(metaSlideDraft(tab, meta))}
              disabled={!meta}
              className={cn('flex items-center gap-1 rounded-md border border-border px-2 text-[11px] text-foreground transition-colors hover:bg-white/[0.08] disabled:opacity-40', isMobile ? 'min-h-10' : 'py-0.5')}
            >
              <Quote className="h-3 w-3" /> 引用本页
            </button>
          </div>

          {mode === 'rendered' ? (
            <div className="relative mx-auto overflow-hidden rounded-sm bg-background" style={{ width: '100%', maxWidth: 960, aspectRatio: `${sw} / ${sh}` }}>
              {mainPng ? (
                <img src={mainPng} alt={preview?.title || `Slide ${activeIdx + 1}`} className="block h-full w-full object-contain" />
              ) : (
                <div className="flex h-full items-center justify-center text-[12px] text-foreground-muted">加载渲染图…</div>
              )}
              {/* element hit-targets over the rendered PNG: hover/click feed the shared floating toolbar */}
              {mainPng && (meta?.elements ?? []).map((e) => (
                <RenderedElementHit
                  key={e.element_id}
                  tab={tab}
                  slideIndex={slideIdx}
                  el={e}
                  active={selEl === e.element_id}
                  sw={sw}
                  sh={sh}
                  onToggle={() => setSelEl((cur) => (cur === e.element_id ? null : e.element_id))}
                />
              ))}
              {/* issue overlay: outline elements that have validator issues */}
              {mainPng && showIssues && (meta?.elements ?? [])
                .filter((e) => issueSeverityByElement.has(e.element_id))
                .map((e) => (
                  <div
                    key={`iss-${e.element_id}`}
                    className={cn('pointer-events-none absolute rounded-[2px] border-2',
                      issueSeverityByElement.get(e.element_id) === 'error' ? 'border-[#FF6B7D]' : 'border-[#FF965A]')}
                    style={{ left: `${(e.bbox[0] / sw) * 100}%`, top: `${(e.bbox[1] / sh) * 100}%`, width: `${(e.bbox[2] / sw) * 100}%`, height: `${(e.bbox[3] / sh) * 100}%` }}
                  />
                ))}
              {selected && (
                <div className="pointer-events-none absolute left-2 top-2 max-w-[60%] truncate rounded bg-black/70 px-2 py-0.5 text-[10px] text-foreground">
                  选中：{selected.role || selected.type} · {selected.element_id}
                </div>
              )}
            </div>
          ) : (
            <div className="relative mx-auto bg-white" style={{ width: '100%', maxWidth: 960, aspectRatio: `${sw} / ${sh}` }}>
              {(meta?.elements ?? []).map((e) => (
                <StructureElementHit
                  key={e.element_id}
                  tab={tab}
                  slideIndex={slideIdx}
                  el={e}
                  active={selEl === e.element_id}
                  sw={sw}
                  sh={sh}
                  onSelect={() => setSelEl(e.element_id)}
                />
              ))}
              {(!meta || meta.elements.length === 0) && (
                <div className="flex h-full items-center justify-center text-[12px] text-foreground-muted">本页无结构元数据</div>
              )}
            </div>
          )}
        </div>

        {/* right inspector: issues / element metadata / version history */}
        {!isMobile && <div className="flex w-[232px] shrink-0 flex-col border-l border-border bg-surface">
          <div className="flex shrink-0 border-b border-border text-[11px]">
            {([['issues', `问题 ${slideIssues.length}`], ['element', '元素'], ['versions', `版本 ${versions.length}`]] as const).map(([k, label]) => (
              <button
                key={k}
                onClick={() => setInspectorTab(k)}
                className={cn('flex-1 px-2 py-1.5 transition-colors', inspectorTab === k ? 'bg-background font-semibold text-foreground' : 'text-foreground-subtle hover:bg-white/[0.04]')}
              >
                {label}
              </button>
            ))}
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto text-[11px]">
            {inspectorTab === 'issues' && (
              slideIssues.length === 0 ? (
                <div className="px-3 py-3 text-foreground-subtle">本页无问题 ✓</div>
              ) : (
                <div>
                  {slideIssues.map((iss) => {
                    const el = elementById(iss.element_id);
                    const sevColor = iss.auto_fixed ? '#4be6a0' : iss.severity === 'error' ? '#FF6B7D' : iss.severity === 'warning' ? '#FF965A' : '#D8B36A';
                    return (
                      <div key={iss.id} className="flex items-start gap-2.5 border-b border-white/[0.05] px-3.5 py-2.5">
                        <span className="mt-0.5 w-[3px] shrink-0 self-stretch rounded-sm" style={{ background: sevColor }} />
                        <div className="min-w-0 flex-1">
                          <div className="text-[11.5px] font-medium text-foreground">
                            {iss.type}
                            {iss.auto_fixed && <span className="ml-1 font-semibold text-[#4be6a0]">· 已修复</span>}
                          </div>
                          <div className="mt-0.5 text-[10.5px] leading-snug text-foreground-subtle">{iss.message}</div>
                          <div className="mt-1 flex items-center gap-1.5">
                            {el && (
                              <button onClick={() => { setMode('rendered'); setSelEl(el.element_id); }} className="rounded border border-border px-1.5 py-0.5 text-[10px] text-foreground-muted hover:bg-white/[0.06]">定位</button>
                            )}
                            {!iss.auto_fixed && (
                              <button
                                onClick={() => { if (el) setSelEl(el.element_id); addReference(issueFixDraft(tab, slideIdx, iss, el)); }}
                                className="rounded-md bg-primary px-2 py-0.5 text-[10px] font-semibold text-[#241708] hover:bg-primary-hover"
                              >
                                让 Agent 修复
                              </button>
                            )}
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )
            )}
            {inspectorTab === 'element' && (
              selected ? (
                <div className="space-y-1 p-2.5">
                  <Meta k="id" v={selected.element_id} />
                  <Meta k="role" v={selected.role} />
                  <Meta k="type" v={selected.type} />
                  <Meta k="bbox" v={selected.bbox.map((n) => Math.round(n)).join(', ')} />
                  {selected.text && (
                    <div>
                      <div className="text-foreground-subtle">text</div>
                      <div className="max-h-40 overflow-y-auto rounded bg-background p-1 text-foreground-muted">{selected.text.slice(0, 400)}</div>
                    </div>
                  )}
                  <button onClick={() => meta && addReference(metaElementDraft(tab, meta.slide_index, selected))} className="mt-1 flex items-center gap-1 rounded-md border border-border px-2 py-0.5 text-[11px] text-foreground hover:bg-white/[0.08]">
                    <Quote className="h-3 w-3" /> 引用本元素
                  </button>
                </div>
              ) : (
                <div className="px-3 py-3 text-foreground-subtle">点击幻灯片中的元素查看详情</div>
              )
            )}
            {inspectorTab === 'versions' && (
              <div>
                {[...versions].reverse().map((v, i) => (
                  <div key={v.version_id} className="flex items-center gap-2.5 border-b border-white/[0.05] px-3.5 py-2.5 last:border-b-0">
                    <span className="w-[34px] shrink-0 font-mono-code text-[10.5px]" style={{ color: i === 0 ? '#E3A455' : '#817B70' }}>{v.version_id}</span>
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-[11px] text-foreground-muted">{v.kind}{v.label ? ` · ${v.label}` : ''}</div>
                    </div>
                    {i === 0 ? (
                      <span className="shrink-0 text-[10px] text-[#4be6a0]">当前</span>
                    ) : (
                      <button disabled={!!reverting} onClick={() => void handleRevert(v.version_id)} className="shrink-0 rounded border border-border px-1.5 py-0.5 text-[10px] text-foreground-muted hover:bg-white/[0.06] disabled:opacity-40">
                        {reverting === v.version_id ? '回退中…' : '回退'}
                      </button>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>}
      </div>
    </div>
  );
}

function Meta({ k, v }: { k: string; v: string }) {
  return (
    <div className="flex gap-2">
      <span className="w-10 shrink-0 text-foreground-subtle">{k}</span>
      <span className="min-w-0 break-all text-foreground-muted">{v}</span>
    </div>
  );
}

function Thumbnail({ tab, preview, active, onClick }: { tab: WorkbenchTab; preview: DeckManifest['previews'][number]; active: boolean; onClick: () => void }) {
  const png = useSlidePng(tab.workspaceId, preview.path);
  const sw = preview.width || 1280;
  const sh = preview.height || 720;
  return (
    <button
      onClick={onClick}
      className={cn('block w-full overflow-hidden rounded-md border text-left transition-colors', active ? 'border-primary/60' : 'border-border hover:border-border-hover')}
    >
      <div className="relative bg-background" style={{ width: '100%', aspectRatio: `${sw} / ${sh}` }}>
        {png ? (
          <img src={png} alt={preview.title || `Slide ${preview.slide_index + 1}`} className="block h-full w-full object-cover" />
        ) : (
          <div className="absolute inset-0 animate-pulse bg-surface-hover" />
        )}
      </div>
      <div className="truncate px-1.5 py-1 text-[10px] text-foreground-muted">{preview.slide_index + 1}. {preview.title || '—'}</div>
    </button>
  );
}

/**
 * Existing structural element preview via useDocumentPreview -> backend
 * preview_pptx. Renders bbox divs, slide thumbnails, element selection, 引用.
 * Used as the fallback when no sidecar manifest is present.
 */

/** One element hit-target in the fallback structural preview (no manifest). */
function StructuralElementHit({
  tab,
  slideIndex,
  el,
  active,
  sw,
  sh,
}: {
  tab: WorkbenchTab;
  slideIndex: number;
  el: SlideElement;
  active: boolean;
  sw: number;
  sh: number;
}) {
  const sel = useSelectable(() => elementDraft(tab, slideIndex, el), `pptx:${tab.id}:${el.id}`);
  return (
    <div
      {...sel}
      className={cn(
        'absolute cursor-pointer overflow-hidden rounded-sm border p-1 text-[11px] leading-tight',
        active ? 'border-[#E3A455] bg-[#E3A455]/10' : 'border-transparent hover:border-[#E3A455]/40',
        el.type === 'title' ? 'font-semibold text-[#1a1a1a]' : 'text-[#333333]',
      )}
      style={{ left: `${(el.bbox[0] / sw) * 100}%`, top: `${(el.bbox[1] / sh) * 100}%`, width: `${(el.bbox[2] / sw) * 100}%`, height: `${(el.bbox[3] / sh) * 100}%` }}
    >
      {el.text || (el.type === 'image' ? '🖼 图片' : '')}
    </div>
  );
}

function StructuralPptxRenderer({ tab }: { tab: WorkbenchTab }) {
  const isMobile = useUIStore((s) => s.isMobile);
  const { data, loading } = useDocumentPreview(tab.workspaceId, tab.path);
  const [active, setActive] = useState(0);
  const [revealedEl, setRevealedEl] = useState<string | null>(null);
  const addReference = useReferenceStore((s) => s.addReference);
  const reveal = useWorkbenchStore((s) => (s.reveal && s.reveal.tabId === tab.id ? s.reveal : null));

  useEffect(() => {
    if (reveal?.slideIndex != null) {
      setActive(reveal.slideIndex);
      setRevealedEl(reveal.elementId ?? null);
    }
  }, [reveal]);

  if (loading) return <CenteredMessage spinning>解析 PPTX…</CenteredMessage>;
  if (!data?.success || !data.slides || data.slides.length === 0) return <ErrorView message={data?.error?.message || '无法解析 PPTX'} />;

  const slides = data.slides;
  const slide = slides[Math.min(active, slides.length - 1)];
  const sw = slide.width || data.slideWidth || 960;
  const sh = slide.height || data.slideHeight || 540;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <LimitationBanner text="PPTX 文本与结构预览、引用已支持；悬停或点击元素即可回复 / 引用。完整视觉渲染与直接写入由后续 artifact 工具处理。" />
      <div className="flex min-h-0 flex-1">
        {!isMobile && <div className="w-[152px] shrink-0 space-y-2 overflow-y-auto border-r border-border bg-surface p-2">
          {slides.map((s) => (
            <button
              key={s.index}
              onClick={() => { setActive(s.index); setRevealedEl(null); }}
              className={cn('block w-full overflow-hidden rounded-md border text-left transition-colors', s.index === active ? 'border-primary/60' : 'border-border hover:border-border-hover')}
            >
              <div className="relative bg-background" style={{ width: '100%', aspectRatio: `${sw} / ${sh}` }}>
                {s.elements.slice(0, 14).map((e) => (
                  <div
                    key={e.id}
                    className="absolute overflow-hidden text-[3px] leading-[1.1] text-foreground-muted"
                    style={{ left: `${(e.bbox[0] / sw) * 100}%`, top: `${(e.bbox[1] / sh) * 100}%`, width: `${(e.bbox[2] / sw) * 100}%`, height: `${(e.bbox[3] / sh) * 100}%` }}
                  >
                    {e.text}
                  </div>
                ))}
              </div>
              <div className="truncate px-1.5 py-1 text-[10px] text-foreground-muted">{s.index + 1}. {s.title}</div>
            </button>
          ))}
        </div>}

        <div className={cn('min-h-0 flex-1 overflow-auto bg-[#0D0E10]', isMobile ? 'p-2' : 'p-4')}>
          <div className="mb-2 flex items-center gap-2">
            <span className="text-[12px] text-foreground-muted">Slide {active + 1} / {slides.length}</span>
            <button
              onClick={() => addReference(slideDraft(tab, slide))}
              className={cn('flex items-center gap-1 rounded-md border border-border px-2 text-[11px] text-foreground transition-colors hover:bg-white/[0.08]', isMobile ? 'min-h-10' : 'py-0.5')}
            >
              <Quote className="h-3 w-3" /> 引用本页
            </button>
          </div>
          <div className="relative mx-auto bg-white" style={{ width: '100%', maxWidth: 960, aspectRatio: `${sw} / ${sh}` }}>
            {slide.elements.map((e) => (
              <StructuralElementHit
                key={e.id}
                tab={tab}
                slideIndex={active}
                el={e}
                active={revealedEl === e.id}
                sw={sw}
                sh={sh}
              />
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

export function PptxRenderer({ tab }: { tab: WorkbenchTab }) {
  const { status, manifest, reload } = useDeckManifest(tab.workspaceId, tab.path);

  // While probing for a sidecar manifest, hold off so we don't flash the
  // structural view first. (Probe is a single readWorkspaceFile call.)
  if (status === 'loading') return <CenteredMessage spinning>加载演示文稿…</CenteredMessage>;
  if (status === 'present' && manifest) {
    // Key on created_at so a revert / re-render remounts with fresh PNG caches.
    return <ManifestPptxRenderer key={manifest.created_at || 'manifest'} tab={tab} manifest={manifest} onReverted={reload} />;
  }
  return <StructuralPptxRenderer tab={tab} />;
}
