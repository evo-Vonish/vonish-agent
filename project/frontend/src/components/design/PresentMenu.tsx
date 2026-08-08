import { useEffect, useRef, useState } from 'react';
import { Play, ChevronDown, Maximize2, Globe } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useDesignStore } from '@/stores/designStore';

/**
 * The 演示 entry in the mode row. Unlike the other three modes it is a
 * dropdown (在此窗口 / 全屏 / 新窗口) and it also owns the present lifecycle:
 * window-present Esc-to-exit, and the two-way bridge between native fullscreen
 * and the store's presentSurface. Always mounted inside the toolbar (the
 * toolbar survives present mode), so these effects live here.
 */
export function PresentMenu() {
  const active = useDesignStore((s) => s.activeDesignMode === 'present');
  const presentSurface = useDesignStore((s) => s.presentSurface);
  const enterPresent = useDesignStore((s) => s.enterPresent);
  const exitPresent = useDesignStore((s) => s.exitPresent);

  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  // Dropdown dismissal: outside click + Esc. Choosing an item also closes it.
  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  // Window-present: Esc ends the presentation (skip while the menu is open so
  // Esc there only closes the menu).
  useEffect(() => {
    if (!(active && presentSurface === 'window')) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !open) exitPresent();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [active, presentSurface, open, exitPresent]);

  // Fullscreen → store: leaving native fullscreen (Esc/F11/browser chrome)
  // while presenting fullscreen ends the presentation. Read presentSurface
  // fresh so the guard reflects the moment the event fires.
  useEffect(() => {
    const onFsChange = () => {
      if (
        !document.fullscreenElement &&
        useDesignStore.getState().presentSurface === 'fullscreen'
      ) {
        exitPresent();
      }
    };
    document.addEventListener('fullscreenchange', onFsChange);
    return () => document.removeEventListener('fullscreenchange', onFsChange);
  }, [exitPresent]);

  // Store → fullscreen: if the user left present some other way (a mode button)
  // while still in native fullscreen, drop out of fullscreen too.
  useEffect(() => {
    if (!active && document.fullscreenElement) {
      void document.exitFullscreen().catch(() => {});
    }
  }, [active]);

  const presentInWindow = () => {
    setOpen(false);
    enterPresent('window');
  };

  const presentFullscreen = () => {
    setOpen(false);
    enterPresent('fullscreen');
    const el = document.getElementById('design-canvas-root');
    if (el?.requestFullscreen) {
      // Called synchronously in the click handler to keep the user activation.
      el.requestFullscreen().catch(() => {
        // Fullscreen denied — degrade to window-present rather than lie about
        // the surface.
        enterPresent('window');
      });
    } else {
      enterPresent('window');
    }
  };

  const presentNewWindow = () => {
    setOpen(false);
    window.open(window.location.pathname + '?designPresent=1', '_blank', 'noopener');
  };

  const items: { label: string; icon: typeof Play; onClick: () => void }[] = [
    { label: '在此窗口', icon: Maximize2, onClick: presentInWindow },
    { label: '全屏', icon: Play, onClick: presentFullscreen },
    { label: '新窗口', icon: Globe, onClick: presentNewWindow },
  ];

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        title="演示"
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className={cn(
          'flex h-10 items-center gap-1.5 rounded-md px-2.5 text-xs font-medium transition-colors md:h-auto md:py-1',
          active
            ? 'bg-primary/15 text-primary ring-1 ring-primary/30'
            : 'text-foreground-muted hover:bg-surface-hover hover:text-foreground',
        )}
      >
        <Play className="h-3.5 w-3.5" />
        <span>演示</span>
        <ChevronDown
          className={cn('h-3 w-3 transition-transform', open && 'rotate-180')}
        />
      </button>

      {open && (
        <div
          role="menu"
          className="absolute right-0 top-full z-50 mt-1.5 min-w-[9rem] rounded-lg border border-border bg-surface p-1 shadow-lg"
        >
          {items.map(({ label, icon: Icon, onClick }) => (
            <button
              key={label}
              type="button"
              role="menuitem"
              onClick={onClick}
              className="flex h-10 w-full items-center gap-2 rounded-md px-2.5 text-xs font-medium text-foreground-muted transition-colors hover:bg-surface-hover hover:text-foreground md:h-auto md:py-1.5"
            >
              <Icon className="h-3.5 w-3.5 flex-shrink-0" />
              <span>{label}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
