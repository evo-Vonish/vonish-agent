import { useCallback, useEffect, useRef, useState } from 'react';
import { Terminal } from '@xterm/xterm';
import { FitAddon } from '@xterm/addon-fit';
import { RotateCcw, TerminalSquare } from 'lucide-react';

// xterm's base stylesheet. If your bundler is configured to only allow CSS
// imports from a central entrypoint, move this line to `src/main.tsx` (or the
// app's global CSS bundle) instead — but it must be imported exactly once so
// the terminal viewport, cursor, and selection layers render correctly.
import '@xterm/xterm/css/xterm.css';

export interface TerminalRendererProps {
  conversationId: string;
  workspaceId?: string | null;
  className?: string;
}

type ConnectionState = 'connecting' | 'connected' | 'disconnected';

/** Read a CSS custom property off :root, with a fallback. */
function cssVar(name: string, fallback: string): string {
  if (typeof window === 'undefined') return fallback;
  const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return value || fallback;
}

/**
 * Build the ws(s):// URL for the backend terminal route.
 *
 * The rest of the app talks to the backend via relative `/api/...` paths and
 * relies on Vite's dev proxy (and the same-origin reverse proxy in prod) to
 * forward them. We do the same here: derive scheme + host from
 * `window.location`, so a relative `/api/terminal/ws/...` upgrades over ws in
 * dev and wss behind TLS in prod without any extra base configuration.
 * Same-origin HttpOnly session cookies are included in the WebSocket handshake.
 */
function buildTerminalWsUrl(conversationId: string, workspaceId?: string | null): string {
  const scheme = window.location.protocol === 'https:' ? 'wss' : 'ws';
  const host = window.location.host;
  const base = `${scheme}://${host}/api/terminal/ws/${encodeURIComponent(conversationId)}`;
  const params = new URLSearchParams();
  if (workspaceId) {
    params.set('workspace_id', workspaceId);
  }
  const query = params.toString();
  return query ? `${base}?${query}` : base;
}

const STATUS_LABEL: Record<ConnectionState, string> = {
  connecting: '连接中…',
  connected: '已连接',
  disconnected: '连接已断开',
};

export function TerminalRenderer({ conversationId, workspaceId, className }: TerminalRendererProps) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const termRef = useRef<Terminal | null>(null);
  const fitRef = useRef<FitAddon | null>(null);
  const socketRef = useRef<WebSocket | null>(null);
  // Bumping this forces the connect effect to re-run (manual reconnect).
  const [connectNonce, setConnectNonce] = useState(0);
  const [status, setStatus] = useState<ConnectionState>('connecting');

  const sendResize = useCallback(() => {
    const term = termRef.current;
    const socket = socketRef.current;
    if (!term || !socket || socket.readyState !== WebSocket.OPEN) return;
    socket.send(JSON.stringify({ type: 'resize', cols: term.cols, rows: term.rows }));
  }, []);

  const fit = useCallback(() => {
    const addon = fitRef.current;
    if (!addon) return;
    try {
      addon.fit();
    } catch {
      // fit() can throw if the host has zero dimensions (e.g. hidden tab); ignore.
    }
  }, []);

  // ── Terminal lifecycle (mount once) ──────────────────────────────────
  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;

    const term = new Terminal({
      cursorBlink: true,
      convertEol: true,
      fontFamily:
        'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", "Courier New", monospace',
      fontSize: 13,
      lineHeight: 1.25,
      theme: {
        background: 'rgba(0,0,0,0)', // transparent — the panel background shows through
        foreground: cssVar('--v-text', '#EAE5DA'),
        cursor: cssVar('--v-accent', '#E3A455'),
        cursorAccent: cssVar('--v-bg', '#17181B'),
        selectionBackground: cssVar('--v-accent-32', '#E3A45552'),
      },
      allowTransparency: true,
    });
    const fitAddon = new FitAddon();
    term.loadAddon(fitAddon);
    term.open(host);

    termRef.current = term;
    fitRef.current = fitAddon;

    // Initial fit after layout settles.
    const raf = requestAnimationFrame(() => fit());

    // Forward keystrokes to the backend PTY.
    const dataDisposable = term.onData((data) => {
      const socket = socketRef.current;
      if (socket && socket.readyState === WebSocket.OPEN) {
        socket.send(JSON.stringify({ type: 'stdin', data }));
      }
    });

    // Re-fit + notify the PTY whenever the host box changes size.
    const resizeObserver = new ResizeObserver(() => {
      fit();
      sendResize();
    });
    resizeObserver.observe(host);

    return () => {
      cancelAnimationFrame(raf);
      resizeObserver.disconnect();
      dataDisposable.dispose();
      term.dispose();
      termRef.current = null;
      fitRef.current = null;
    };
  }, [fit, sendResize]);

  // ── WebSocket lifecycle (reconnect on id/workspace/nonce change) ──────
  useEffect(() => {
    if (!conversationId) return;

    let closedByCleanup = false;
    setStatus('connecting');

    const url = buildTerminalWsUrl(conversationId, workspaceId);
    let socket: WebSocket;
    try {
      socket = new WebSocket(url);
    } catch {
      setStatus('disconnected');
      return;
    }
    socketRef.current = socket;

    socket.onopen = () => {
      setStatus('connected');
      // Fit once the PTY is live, then tell the backend our dimensions.
      fit();
      sendResize();
      termRef.current?.focus();
    };

    socket.onmessage = (event) => {
      if (typeof event.data !== 'string') return;
      let msg: { type?: string; data?: unknown; code?: unknown };
      try {
        msg = JSON.parse(event.data);
      } catch {
        return;
      }
      const term = termRef.current;
      if (!term) return;
      if (msg.type === 'stdout' && typeof msg.data === 'string') {
        term.write(msg.data);
      } else if (msg.type === 'exit') {
        const code = typeof msg.code === 'number' ? msg.code : 0;
        term.write(`\r\n\x1b[2m[process exited · code ${code}]\x1b[0m\r\n`);
      }
    };

    socket.onerror = () => {
      // onclose fires right after; surface the disconnected affordance there.
    };

    socket.onclose = () => {
      if (closedByCleanup) return;
      socketRef.current = null;
      setStatus('disconnected');
    };

    return () => {
      closedByCleanup = true;
      if (socketRef.current === socket) socketRef.current = null;
      // Only close a socket that isn't already closing/closed.
      if (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING) {
        socket.close();
      }
    };
  }, [conversationId, workspaceId, connectNonce, fit, sendResize]);

  const reconnect = useCallback(() => {
    setConnectNonce((n) => n + 1);
  }, []);

  const statusDotClass =
    status === 'connected'
      ? 'bg-success'
      : status === 'connecting'
        ? 'bg-warning animate-pulse'
        : 'bg-error';

  return (
    <div
      className={`flex h-full min-h-0 flex-col bg-surface text-foreground ${className ?? ''}`}
    >
      <div className="flex shrink-0 items-center gap-2.5 border-b border-border bg-white/[0.02] px-3.5 py-2.5">
        <span className={`inline-block h-[7px] w-[7px] shrink-0 rounded-pill ${statusDotClass}`} />
        <TerminalSquare className="h-3.5 w-3.5 shrink-0 text-foreground-subtle" />
        <span className="truncate font-mono text-[11px] text-foreground-muted">
          {conversationId ? `bash · session-${conversationId.slice(0, 8)}` : 'bash'}
        </span>
        <span className="ml-1 shrink-0 font-mono text-[10.5px] tracking-wide text-foreground-subtle">
          {STATUS_LABEL[status]}
        </span>
        <div className="flex-1" />
        <span className="hidden shrink-0 font-mono text-[9.5px] tracking-wider text-foreground-subtle sm:inline">
          80×24
        </span>
      </div>

      <div className="relative min-h-0 flex-1 overflow-hidden bg-background px-2 py-2">
        {status === 'connecting' && (
          <div className="absolute inset-0 z-10 flex flex-col items-center justify-center gap-3 bg-background px-6 text-center">
            <span className="h-[22px] w-[22px] animate-spin rounded-full border-2 border-primary/25 border-t-primary" />
            <div className="max-w-[280px] text-[12.5px] leading-relaxed text-foreground-muted">
              正在连接终端会话…
              <br />
              <span className="text-foreground-muted/90">PTY</span> 握手中，通常需要 1-2 秒
            </div>
          </div>
        )}
        <div ref={hostRef} className="h-full w-full" />
        {status === 'disconnected' && (
          <div className="pointer-events-none absolute inset-x-0 bottom-0 flex justify-center px-2.5 pb-2.5">
            <div className="pointer-events-auto flex w-full items-center gap-2.5 rounded-md border border-error/30 bg-error/[0.06] px-3 py-2 text-[11.5px] leading-relaxed text-error">
              <span className="shrink-0 text-[13px]">⚠</span>
              <span className="min-w-0 flex-1">连接已断开 · 网络中断或沙盒重启</span>
              <button
                type="button"
                onClick={reconnect}
                className="ml-auto flex shrink-0 items-center gap-1 rounded border border-current px-2 py-1 font-mono text-[10px] tracking-wide text-error transition-colors hover:bg-error/10"
              >
                <RotateCcw className="h-3 w-3" />
                立即重连
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

export default TerminalRenderer;
