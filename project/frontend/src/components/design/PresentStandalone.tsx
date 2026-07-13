import { useEffect } from 'react';
import { useDesignStore } from '@/stores/designStore';
import { CanvasViewport } from './CanvasViewport';

/**
 * Presentation-only view booted in a NEW WINDOW via the ?designPresent URL
 * param (App.tsx branches before AuthGate — pure client-local render, pages
 * hydrate from localStorage on store init). A minimal top strip shows the
 * active page title; the rest is the identical CanvasViewport in standalone
 * mode (no in-app exit pill — the window closes to leave).
 */
export function PresentStandalone() {
  const enterPresent = useDesignStore((s) => s.enterPresent);
  const pages = useDesignStore((s) => s.pages);
  const activePageId = useDesignStore((s) => s.activePageId);
  const active = pages.find((p) => p.id === activePageId) ?? pages[0];

  useEffect(() => {
    enterPresent('window');
  }, [enterPresent]);

  return (
    <div className="flex h-screen w-screen flex-col overflow-hidden bg-background text-foreground">
      <div className="flex h-10 flex-shrink-0 items-center justify-center border-b border-border bg-surface px-4">
        <span className="truncate text-xs font-medium text-foreground-muted">
          {active?.title ?? '设计裁决画布'}
        </span>
      </div>
      <CanvasViewport standalone />
    </div>
  );
}
