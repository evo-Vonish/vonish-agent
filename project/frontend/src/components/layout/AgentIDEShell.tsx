import { useCallback, useEffect, useRef } from 'react';
import { Menu, PanelRight } from 'lucide-react';
import { useUIStore } from '@/stores/uiStore';
import { useWorkbenchStore } from '@/stores/workbenchStore';
import { MessageStream } from '@/components/chat';
import { DesignWorkspace } from '@/components/design';
import { Composer } from '@/components/composer';
import { WorkbenchPanel, SelectionToolbar, InlineAIPrompt } from '@/components/workbench';
import { useActiveWorkbenchFileComposer } from '@/components/workbench/fileComposerState';
import { DissonanceField } from './DissonanceField';
import { Sidebar } from './Sidebar';
import { TopBar } from './TopBar';
import { ContextToastHost } from './ContextToastHost';
import { useChatStore } from '@/stores/chatStore';
import { useI18n } from '@/i18n';
import { Tooltip } from '@/components/ui/Tooltip';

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

  // Matches MessageStream's own state machine: the welcome screen shows only when
  // there are no messages AND nothing is loading — TopBar must be hidden exactly then.
  const conversationOpen = hasMessages || isLoadingConversation;

  useEffect(() => {
    const checkMobile = () => setIsMobile(window.innerWidth < 768);
    checkMobile();
    window.addEventListener('resize', checkMobile);
    return () => window.removeEventListener('resize', checkMobile);
  }, [setIsMobile]);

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
    <div className="h-screen w-screen overflow-hidden bg-background text-foreground">
      <DissonanceField />
      <SelectionToolbar />
      <InlineAIPrompt />
      <ContextToastHost />
      <div className="relative z-10 flex h-full flex-col">
        {/* Global slim top strip, spanning the full window width above sidebar + main. */}
        <header className="flex h-10 flex-shrink-0 select-none items-center gap-0.5 px-2">
          <Tooltip content={isMobile ? t('statusbar.more') : sidebarOpen ? t('nav.sidebar.collapse') : t('nav.sidebar.expand')}>
            <button
              type="button"
              onClick={() => (isMobile ? setMobileSidebarOpen(true) : toggleSidebar())}
              className="rounded-lg p-2 text-foreground-muted transition-colors hover:bg-white/[0.06] hover:text-primary"
            >
              <Menu className="h-4 w-4" />
            </button>
          </Tooltip>
          <Tooltip content="Workbench">
            <button
              type="button"
              onClick={toggleRightPanel}
              className="rounded-lg p-2 text-foreground-muted transition-colors hover:bg-white/[0.06] hover:text-primary"
            >
              <PanelRight className="h-4 w-4" />
            </button>
          </Tooltip>
        </header>

        <div className="flex min-h-0 flex-1">
          {isMobile ? (
            <Sidebar />
          ) : (
            /* Floating rounded sidebar panel, inset from the window edges. */
            <div className="flex flex-shrink-0 pb-3 pl-3">
              <div className="flex min-h-0 rounded-[14px] border border-white/[0.08] bg-surface/[0.92] shadow-[0_18px_44px_rgba(0,0,0,0.35)]">
                <Sidebar />
              </div>
            </div>
          )}

          <main className="flex min-w-0 flex-1 flex-col">
            {conversationOpen && activeMode !== 'design' && <TopBar />}
            <div className="relative flex min-h-0 flex-1 flex-col">
              {activeMode === 'design' ? (
                <DesignWorkspace />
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
              <div onMouseDown={onMouseDown} className="group relative hidden w-1.5 shrink-0 cursor-col-resize bg-transparent md:block">
                <div className="absolute inset-y-0 left-1/2 w-px -translate-x-px bg-white/[0.08] transition-colors group-hover:bg-white/[0.16]" />
              </div>
              <aside
                className="anim-panel-slide hidden h-full shrink-0 flex-col border-l border-white/[0.08] bg-background md:flex"
                style={{ width: panelWidth }}
              >
                <WorkbenchPanel />
              </aside>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
