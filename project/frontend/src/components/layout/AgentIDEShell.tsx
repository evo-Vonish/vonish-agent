import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import { Menu, PanelRight } from 'lucide-react';
import { useUIStore } from '@/stores/uiStore';
import { useWorkbenchStore } from '@/stores/workbenchStore';
import { MessageStream } from '@/components/chat';
import { Composer } from '@/components/composer';
import { SelectionToolbar } from '@/components/workbench/SelectionToolbar';
import { InlineAIPrompt } from '@/components/workbench/InlineAIPrompt';
import { useActiveWorkbenchFileComposer } from '@/components/workbench/fileComposerState';
import { Sidebar } from './Sidebar';
import { TopBar } from './TopBar';
import { ContextToastHost } from './ContextToastHost';
import { useChatStore } from '@/stores/chatStore';
import { useI18n } from '@/i18n';
import { Tooltip } from '@/components/ui/Tooltip';

const DesignWorkspace = lazy(() =>
  import('@/components/design/DesignWorkspace').then((module) => ({ default: module.DesignWorkspace })),
);
const WorkbenchPanel = lazy(() =>
  import('@/components/workbench/WorkbenchPanel').then((module) => ({ default: module.WorkbenchPanel })),
);

export function AgentIDEShell() {
  const {
    rightPanelOpen,
    toggleRightPanel,
    setIsMobile,
    isMobile,
    sidebarOpen,
    toggleSidebar,
    setMobileSidebarOpen,
  } = useUIStore();
  const activeMode = useUIStore((state) => state.activeMode);
  const hasMessages = useChatStore((state) => state.messages.length > 0);
  const isLoadingConversation = useChatStore((state) => state.isLoadingConversation);
  const panelWidth = useWorkbenchStore((state) => state.panelWidth);
  const setPanelWidth = useWorkbenchStore((state) => state.setPanelWidth);
  const workbenchFileComposerActive = useActiveWorkbenchFileComposer();
  const { t } = useI18n();
  const dragging = useRef(false);
  const [shellWidth, setShellWidth] = useState(() =>
    typeof window === 'undefined' ? 1440 : window.innerWidth,
  );
  const compactWorkbench = shellWidth < 1100;

  // Matches MessageStream's own state machine: the welcome screen shows only when
  // there are no messages AND nothing is loading — TopBar must be hidden exactly then.
  const conversationOpen = hasMessages || isLoadingConversation;

  useEffect(() => {
    const checkMobile = () => {
      const width = window.innerWidth;
      const height = window.innerHeight;
      const coarsePointer = window.matchMedia('(pointer: coarse)').matches;
      setShellWidth(width);
      setIsMobile(width < 768 || (coarsePointer && width < 1024 && height < 600));
    };
    checkMobile();
    window.addEventListener('resize', checkMobile);
    window.visualViewport?.addEventListener('resize', checkMobile);
    return () => {
      window.removeEventListener('resize', checkMobile);
      window.visualViewport?.removeEventListener('resize', checkMobile);
    };
  }, [setIsMobile, setPanelWidth]);

  const onMouseDown = useCallback((event: React.MouseEvent) => {
    event.preventDefault();
    dragging.current = true;
    document.body.style.cursor = 'col-resize';
    document.body.style.userSelect = 'none';
  }, []);

  useEffect(() => {
    const onMouseMove = (event: MouseEvent) => {
      if (!dragging.current) return;
      setPanelWidth(window.innerWidth - event.clientX);
    };
    const onMouseUp = () => {
      dragging.current = false;
      document.body.style.cursor = '';
      document.body.style.userSelect = '';
    };
    window.addEventListener('mousemove', onMouseMove);
    window.addEventListener('mouseup', onMouseUp);
    return () => {
      window.removeEventListener('mousemove', onMouseMove);
      window.removeEventListener('mouseup', onMouseUp);
    };
  }, [setPanelWidth]);

  return (
    <div className="va-app-root h-full w-screen overflow-hidden bg-background text-foreground">
      <SelectionToolbar />
      <InlineAIPrompt />
      <ContextToastHost />
      <div className="relative z-10 flex h-full flex-col">
        {/* Global slim top strip, spanning the full window width above sidebar + main. */}
        <header className={isMobile
          ? 'va-mobile-safe-header relative flex flex-shrink-0 select-none items-center justify-between px-3'
          : 'flex h-10 flex-shrink-0 select-none items-center gap-0.5 border-b border-white/[0.06] bg-[#0D0E10] px-2'}>
          <div className="flex items-center gap-0.5">
            <Tooltip content={isMobile ? t('statusbar.more') : sidebarOpen ? t('nav.sidebar.collapse') : t('nav.sidebar.expand')}>
              <button
                type="button"
                onClick={() => (isMobile ? setMobileSidebarOpen(true) : toggleSidebar())}
                className={isMobile
                  ? 'grid h-10 w-10 place-items-center rounded-xl text-foreground-muted transition-colors active:bg-white/[0.08] active:text-primary'
                  : 'rounded-lg p-2 text-foreground-muted transition-colors hover:bg-white/[0.06] hover:text-primary'}
                aria-label={isMobile ? '打开导航' : undefined}
              >
                <Menu className="h-[18px] w-[18px]" />
              </button>
            </Tooltip>
            {!isMobile && (
              <Tooltip content="Workbench">
                <button
                  type="button"
                  onClick={toggleRightPanel}
                  className="rounded-lg p-2 text-foreground-muted transition-colors hover:bg-white/[0.06] hover:text-primary"
                >
                  <PanelRight className="h-4 w-4" />
                </button>
              </Tooltip>
            )}
          </div>

          {isMobile && (
            <div className="pointer-events-none absolute left-1/2 flex -translate-x-1/2 items-center gap-2 text-[13px] font-semibold text-foreground">
              <span className="h-2 w-2 rotate-45 rounded-[1px] bg-primary" />
              <span>Vonish</span>
            </div>
          )}

          {isMobile && (
            <Tooltip content="Workbench">
              <button
                type="button"
                onClick={toggleRightPanel}
                className="grid h-10 w-10 place-items-center rounded-xl text-foreground-muted transition-colors active:bg-white/[0.08] active:text-primary"
                aria-label="打开工作台"
              >
                <PanelRight className="h-[18px] w-[18px]" />
              </button>
            </Tooltip>
          )}
        </header>

        <div className="flex min-h-0 flex-1">
          {isMobile ? (
            <Sidebar />
          ) : (
            <div className="flex flex-shrink-0 border-r border-white/[0.08] bg-[#0D0E10]">
              <Sidebar />
            </div>
          )}

          <main className="flex min-w-0 flex-1 flex-col bg-background">
            {conversationOpen && activeMode !== 'design' && <TopBar />}
            <div className="relative flex min-h-0 flex-1 flex-col">
              {activeMode === 'design' ? (
                <Suspense fallback={<div className="h-full w-full bg-background" aria-hidden="true" />}>
                  <DesignWorkspace />
                </Suspense>
              ) : (
                <>
                  <MessageStream />
                  {hasMessages && !workbenchFileComposerActive && <Composer />}
                </>
              )}
            </div>
          </main>

          {rightPanelOpen && (
            <>
              {compactWorkbench && (
                <button
                  type="button"
                  aria-label="Close workbench overlay"
                  onClick={toggleRightPanel}
                  className={isMobile
                    ? 'fixed bottom-0 left-0 right-0 top-[calc(48px+env(safe-area-inset-top))] z-40 bg-black/55'
                    : 'fixed bottom-0 left-0 right-0 top-10 z-40 bg-black/55'}
                />
              )}
              {!compactWorkbench && (
                <div onMouseDown={onMouseDown} className="group relative w-1.5 shrink-0 cursor-col-resize bg-transparent">
                  <div className="absolute inset-y-0 left-1/2 w-px -translate-x-px bg-white/[0.08] transition-colors group-hover:bg-white/[0.16]" />
                </div>
              )}
              <aside
                className={
                  isMobile
                    ? 'anim-panel-slide fixed bottom-0 left-0 right-0 top-[calc(48px+env(safe-area-inset-top))] z-50 flex max-w-none shrink-0 flex-col bg-background shadow-[-24px_0_70px_rgba(0,0,0,0.42)]'
                    : compactWorkbench
                    ? 'anim-panel-slide fixed bottom-0 right-0 top-10 z-50 flex max-w-[calc(100vw-16px)] shrink-0 flex-col border-l border-white/[0.08] bg-background shadow-[-24px_0_70px_rgba(0,0,0,0.42)]'
                    : 'anim-panel-slide flex h-full shrink-0 flex-col border-l border-white/[0.08] bg-background'
                }
                style={{
                  width: compactWorkbench
                    ? isMobile
                      ? shellWidth
                      : Math.max(360, Math.min(760, shellWidth - 16))
                    : panelWidth,
                }}
              >
                <Suspense fallback={<div className="h-full w-full bg-background" aria-hidden="true" />}>
                  <WorkbenchPanel />
                </Suspense>
              </aside>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
