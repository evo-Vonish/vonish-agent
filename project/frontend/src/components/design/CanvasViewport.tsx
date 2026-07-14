import { useEffect, useRef, useState, type CSSProperties } from 'react';
import { Frame, X } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useDesignStore } from '@/stores/designStore';
import { designBridge } from '@/lib/designBridge';
import { instrumentForRender } from '@/lib/designRuntime';

/**
 * The center canvas: ONE live element across all four operational modes —
 * switching modes must never remount it (differences are style-only or flow
 * through the postMessage bridge). Pages with source render in a sandboxed
 * iframe instrumented with the design runtime (props / selection / edit
 * patches / serialize / scan all ride postMessage — see lib/designRuntime).
 *
 * The iframe document is FROZEN per (page, refreshToken): tweak values apply
 * live via the bridge and Edit-save writes the store WITHOUT reloading the
 * frame (the live DOM already shows the draft). Only switching pages, the
 * toolbar refresh, or Discard (which bumps the token) reload it.
 *
 * `standalone` marks the new-window presentation host: it drops the in-app exit
 * pill (that window closes to leave present) but reuses the identical frame.
 */
export function CanvasViewport({ standalone = false }: { standalone?: boolean }) {
  const isPresent = useDesignStore((s) => s.activeDesignMode === 'present');
  const activeDesignMode = useDesignStore((s) => s.activeDesignMode);
  const exitPresent = useDesignStore((s) => s.exitPresent);
  const canvasRefreshToken = useDesignStore((s) => s.canvasRefreshToken);
  const activePage = useDesignStore(
    (s) => s.pages.find((p) => p.id === s.activePageId) ?? s.pages[0],
  );
  const setPropSchema = useDesignStore((s) => s.setPropSchema);
  const setSelectedAnchor = useDesignStore((s) => s.setSelectedAnchor);

  const frameRef = useRef<HTMLIFrameElement | null>(null);

  // Frozen document: recomputed ONLY on page switch / refresh — never on
  // propValues or html changes (those flow live through the bridge).
  const [doc, setDoc] = useState<{ key: string; srcDoc: string } | null>(null);
  useEffect(() => {
    const key = `${activePage?.id ?? 'none'}:${canvasRefreshToken}`;
    const state = useDesignStore.getState();
    const page = state.pages.find((p) => p.id === state.activePageId) ?? state.pages[0];
    if (page?.html) {
      setDoc({
        key,
        srcDoc: instrumentForRender(page.html, page.propValues ?? {}, zoomRef.current),
      });
    } else {
      setDoc(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activePage?.id, canvasRefreshToken]);

  // Empty pages have no runtime — clear any stale schema/selection.
  useEffect(() => {
    if (!doc) {
      setPropSchema([]);
      setSelectedAnchor(null);
    }
  }, [doc, setPropSchema, setSelectedAnchor]);

  // Bridge subscriptions live here because this component owns the iframe.
  useEffect(() => {
    const offReady = designBridge.on('design:ready', (msg) => {
      setPropSchema(msg.props);
      const state = useDesignStore.getState();
      const page = state.pages.find((p) => p.id === state.activePageId);
      if (page?.propValues && Object.keys(page.propValues).length > 0) {
        designBridge.applyProps(page.propValues);
      }
      designBridge.setMode(
        state.activeDesignMode === 'comment' || state.activeDesignMode === 'edit'
          ? 'select'
          : 'browse',
      );
      // The bootstrap zoom was baked at doc-build time; re-sync in case the
      // box was measured (or resized) after the document froze.
      designBridge.setZoom(zoomRef.current);
    });
    const offSelected = designBridge.on('design:selected', (msg) => {
      setSelectedAnchor(msg.anchor);
    });
    return () => {
      offReady();
      offSelected();
    };
  }, [setPropSchema, setSelectedAnchor]);

  // Mode → runtime select/browse switch (comment/edit pick elements).
  useEffect(() => {
    designBridge.setMode(
      activeDesignMode === 'comment' || activeDesignMode === 'edit' ? 'select' : 'browse',
    );
    if (activeDesignMode === 'present' || activeDesignMode === 'tweaks') {
      setSelectedAnchor(null);
      designBridge.clearSelection();
    }
  }, [activeDesignMode, setSelectedAnchor]);

  // Fixed-aspect artboard: the page always lays out at a constant 1280×720
  // (16:9) design viewport, and the WHOLE board scales uniformly to fit the
  // canvas region. Its shape never follows the monitor/window/side-panels —
  // it reads as a stable artboard floating on the checkerboard, not a
  // stretchy panel. Present mode stays full-bleed at natural size. Taller
  // pages scroll inside the board (the runtime scan also sees this same
  // deterministic 1280px viewport).
  const ART_W = 1280;
  const ART_H = 720;
  const ART_PAD = 48; // checkerboard breathing room around the board
  const rootRef = useRef<HTMLDivElement | null>(null);
  const [box, setBox] = useState<{ w: number; h: number } | null>(null);
  useEffect(() => {
    const node = rootRef.current;
    if (!node) return;
    const report = () => setBox({ w: node.clientWidth, h: node.clientHeight });
    report();
    const observer = new ResizeObserver(report);
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  const artScale = box
    ? Math.min(
        Math.max(Math.min((box.w - ART_PAD) / ART_W, (box.h - ART_PAD) / ART_H), 0.1),
        1.5,
      )
    : 1;
  const boardStyle: CSSProperties | undefined =
    doc && !isPresent
      ? { width: Math.round(ART_W * artScale), height: Math.round(ART_H * artScale) }
      : undefined;

  // Scaling rides the standardized CSS `zoom` INSIDE the document (layout
  // viewport stays the constant design width; painting is native-pixel crisp).
  // transform:scale would rasterize the iframe and blur text — never use it.
  const zoom = isPresent ? (box && box.w > 0 ? Math.max(box.w / ART_W, 0.1) : 1) : artScale;
  const zoomRef = useRef(zoom);
  zoomRef.current = zoom;
  useEffect(() => {
    designBridge.setZoom(zoom);
  }, [zoom]);

  // Brief opacity pulse when the toolbar refresh bumps the token — style-only,
  // never a remount.
  const [pulsing, setPulsing] = useState(false);
  useEffect(() => {
    if (canvasRefreshToken === 0) return; // skip the initial render
    setPulsing(true);
    const t = window.setTimeout(() => setPulsing(false), 220);
    return () => window.clearTimeout(t);
  }, [canvasRefreshToken]);

  return (
    <div
      id="design-canvas-root"
      ref={rootRef}
      className={cn(
        'relative flex flex-1 items-center justify-center overflow-auto',
        // subtle checkered surface (dimmer in present)
        isPresent ? 'bg-background' : 'bg-[#0C0D0F]',
      )}
      style={
        isPresent
          ? undefined
          : {
              backgroundImage:
                'linear-gradient(45deg, rgba(255,255,255,0.02) 25%, transparent 25%, transparent 75%, rgba(255,255,255,0.02) 75%), linear-gradient(45deg, rgba(255,255,255,0.02) 25%, transparent 25%, transparent 75%, rgba(255,255,255,0.02) 75%)',
              backgroundSize: '24px 24px',
              backgroundPosition: '0 0, 12px 12px',
            }
      }
    >
      <div
        style={boardStyle}
        className={cn(
          // transition ONLY visual properties — animating width/height makes the
          // board lag window/panel resizes and freezes in throttled background
          // tabs (animation values override the cascade while stuck at t=0).
          'flex flex-col overflow-hidden rounded-lg bg-surface text-center transition-[opacity,box-shadow] duration-200',
          doc
            ? isPresent
              ? 'h-full w-full rounded-none'
              : 'flex-shrink-0 shadow-[0_18px_60px_rgba(0,0,0,0.45)]'
            : 'aspect-video w-[min(72%,860px)] items-center justify-center gap-3',
          isPresent
            ? 'border-0 shadow-[0_0_60px_rgba(0,0,0,0.5)]'
            : 'border border-dashed border-border',
          pulsing && 'opacity-60',
        )}
      >
        {doc ? (
          /* Sandboxed render of the instrumented page. Keyed on page + refresh
             token: switching pages loads the new source and refresh/Discard
             reload it — mode switches and edit-saves change neither. The board
             is sized by boardStyle; INSIDE the document the runtime applies
             CSS zoom so layout stays at the design viewport while painting at
             native pixels. */
          <div className="relative h-full w-full flex-1 overflow-hidden">
            <iframe
              key={doc.key}
              ref={(el) => {
                frameRef.current = el;
                designBridge.register(el);
              }}
              srcDoc={doc.srcDoc}
              sandbox="allow-scripts"
              title={activePage?.title ?? 'design canvas'}
              className="h-full w-full border-0 bg-white"
            />
          </div>
        ) : (
          <>
            <Frame className="h-8 w-8 text-foreground-subtle" />
            <div className="px-6">
              <p className="text-sm font-medium text-foreground-muted">还没有设计产物</p>
              <p className="mt-1 text-xs text-foreground-subtle">
                用 Build 模式生成设计，或从上方页面菜单「导入 HTML」
              </p>
            </div>
          </>
        )}
      </div>

      {isPresent && !standalone && (
        <button
          type="button"
          onClick={exitPresent}
          title="退出演示"
          className="absolute bottom-6 left-1/2 z-40 flex -translate-x-1/2 items-center gap-1.5 rounded-full border border-border bg-surface/90 px-3 py-1.5 text-xs font-medium text-foreground-muted shadow-lg backdrop-blur transition-colors hover:bg-surface-hover hover:text-foreground"
        >
          <X className="h-3.5 w-3.5" />
          <span>退出演示</span>
          <span className="text-foreground-subtle">(Esc)</span>
        </button>
      )}
    </div>
  );
}
