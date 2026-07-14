import type { HostMessage, RuntimeMessage } from './designRuntime';

/**
 * Host side of the canvas postMessage protocol. Exactly one design iframe is
 * live at a time (the CanvasViewport invariant), so this is a singleton:
 * CanvasViewport registers the iframe on mount; panels talk only to this
 * bridge (and designStore) — they never touch the iframe or CanvasViewport.
 *
 * The iframe runs in an opaque origin (sandbox="allow-scripts" + srcDoc), so
 * messages are matched by window source, not origin.
 */

type Handler = (msg: RuntimeMessage) => void;

let currentFrame: HTMLIFrameElement | null = null;
const handlers = new Map<RuntimeMessage['type'], Set<Handler>>();

function dispatch(msg: RuntimeMessage) {
  const set = handlers.get(msg.type);
  if (set) set.forEach((h) => h(msg));
}

let listening = false;
function ensureListener() {
  if (listening) return;
  listening = true;
  window.addEventListener('message', (event: MessageEvent) => {
    if (!currentFrame || event.source !== currentFrame.contentWindow) return;
    const msg = event.data as RuntimeMessage;
    if (!msg || typeof msg.type !== 'string' || !msg.type.startsWith('design:')) return;
    dispatch(msg);
  });
}

export const designBridge = {
  /** CanvasViewport calls this whenever the live iframe (re)mounts. */
  register(frame: HTMLIFrameElement | null) {
    currentFrame = frame;
    ensureListener();
  },

  post(msg: HostMessage) {
    try {
      currentFrame?.contentWindow?.postMessage(msg, '*');
    } catch {
      // frame mid-reload — callers treat sends as best-effort
    }
  },

  /** Subscribe to a runtime message type; returns the unsubscribe fn. */
  on<T extends RuntimeMessage['type']>(
    type: T,
    handler: (msg: Extract<RuntimeMessage, { type: T }>) => void,
  ): () => void {
    let set = handlers.get(type);
    if (!set) {
      set = new Set();
      handlers.set(type, set);
    }
    set.add(handler as Handler);
    return () => {
      set?.delete(handler as Handler);
    };
  },

  // typed conveniences ------------------------------------------------------
  applyProps(values: Record<string, unknown>) {
    designBridge.post({ type: 'design:apply-props', values });
  },
  setZoom(zoom: number) {
    designBridge.post({ type: 'design:set-zoom', zoom });
  },
  setMode(mode: 'browse' | 'select') {
    designBridge.post({ type: 'design:set-mode', mode });
  },
  clearSelection() {
    designBridge.post({ type: 'design:clear-selection' });
  },
  applyStyle(designId: string, styles: Record<string, string>) {
    designBridge.post({ type: 'design:apply-style', designId, styles });
  },
  setText(designId: string, text: string) {
    designBridge.post({ type: 'design:set-text', designId, text });
  },
  requestComputed(designId: string) {
    designBridge.post({ type: 'design:request-computed', designId });
  },

  /** One-shot request/response helpers (resolve null on timeout). */
  requestSerialized(timeoutMs = 4000): Promise<string | null> {
    return new Promise((resolve) => {
      const off = designBridge.on('design:serialized', (msg) => {
        off();
        window.clearTimeout(timer);
        resolve(msg.html);
      });
      const timer = window.setTimeout(() => {
        off();
        resolve(null);
      }, timeoutMs);
      designBridge.post({ type: 'design:serialize' });
    });
  },
  requestScan(timeoutMs = 4000): Promise<import('./designRuntime').ScanFindings | null> {
    return new Promise((resolve) => {
      const off = designBridge.on('design:scan-result', (msg) => {
        off();
        window.clearTimeout(timer);
        resolve(msg.findings);
      });
      const timer = window.setTimeout(() => {
        off();
        resolve(null);
      }, timeoutMs);
      designBridge.post({ type: 'design:scan' });
    });
  },
};
