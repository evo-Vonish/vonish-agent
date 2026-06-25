import { useEffect, useState } from 'react';
import { Globe2, Loader2, Square } from 'lucide-react';
import { useChatStore } from '@/stores/chatStore';
import { getBrowserRuntimeStatus, stopBrowserRuntime, type BrowserRuntimeStatus } from '@/services/api';

/**
 * The streaming "thinking" status now lives inline beneath the assistant message
 * (see ThinkingIndicator). This bar only surfaces a running browser runtime and its
 * stop control — no more floating neon "正在思考" bar above the composer.
 */
export function WorkflowStatusBar() {
  const isStreaming = useChatStore((state) => state.isStreaming);
  const stopGeneration = useChatStore((state) => state.stopGeneration);
  const [browserStatus, setBrowserStatus] = useState<BrowserRuntimeStatus | null>(null);
  const [stoppingBrowser, setStoppingBrowser] = useState(false);

  useEffect(() => {
    let cancelled = false;
    const refresh = async () => {
      try {
        const status = await getBrowserRuntimeStatus();
        if (!cancelled) setBrowserStatus(status);
      } catch {
        if (!cancelled) setBrowserStatus(null);
      }
    };
    void refresh();
    const intervalMs = isStreaming ? 2500 : browserStatus?.running ? 5000 : 15000;
    const timer = window.setInterval(refresh, intervalMs);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [browserStatus?.running, isStreaming]);

  const handleStopBrowser = async () => {
    if (stoppingBrowser) return;
    setStoppingBrowser(true);
    stopGeneration();
    try {
      await stopBrowserRuntime();
      setBrowserStatus((current) =>
        current ? { ...current, running: false, sessions: [], total: 0 } : current,
      );
    } finally {
      setStoppingBrowser(false);
    }
  };

  const browserRunning = Boolean(browserStatus?.running);
  const browserCount = browserStatus?.total ?? 0;

  if (!browserRunning) return null;

  return (
    <div className="workflow-status-shell" role="status" aria-live="polite">
      <div className="workflow-status-bar">
        <span className="workflow-status-mark">
          <Globe2 className="h-3.5 w-3.5" />
        </span>
        <span className="workflow-status-copy">
          Browser is running{browserCount > 1 ? ` · ${browserCount}` : ''}
        </span>
        <button
          type="button"
          className="workflow-browser-stop"
          onClick={handleStopBrowser}
          disabled={stoppingBrowser}
          title="Stop browser and workflow"
        >
          {stoppingBrowser ? <Loader2 className="h-3 w-3 animate-spin" /> : <Square className="h-3 w-3" />}
          Stop
        </button>
      </div>
    </div>
  );
}
