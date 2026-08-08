import { Circle, FileCode, FileText, FileType2, FolderTree, Globe2, Image as ImageIcon, MessagesSquare, Settings, TerminalSquare, X } from 'lucide-react';
import { cn } from '@/lib/utils';
import { isTabDirty, useWorkbenchStore, type WorkbenchTab } from '@/stores/workbenchStore';
import { useUIStore } from '@/stores/uiStore';

function tabIcon(tab: WorkbenchTab) {
  if (tab.type === 'workspace') return FolderTree;
  if (tab.type === 'settings') return Settings;
  if (tab.type === 'browser') return Globe2;
  if (tab.type === 'terminal') return TerminalSquare;
  if (tab.type === 'chat') return MessagesSquare;
  switch (tab.kind) {
    case 'image': return ImageIcon;
    case 'pdf':
    case 'office': return FileType2;
    case 'markdown': return FileText;
    default: return FileCode;
  }
}

export function WorkbenchTabs({ onRequestClose }: { onRequestClose: (tab: WorkbenchTab) => void }) {
  const isMobile = useUIStore((s) => s.isMobile);
  const tabs = useWorkbenchStore((s) => s.tabs);
  const activeTabId = useWorkbenchStore((s) => s.activeTabId);
  const setActiveTab = useWorkbenchStore((s) => s.setActiveTab);

  return (
    <div className="flex min-w-0 flex-1 items-center gap-1 overflow-x-auto px-1.5 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
      {tabs.map((tab) => {
        const Icon = tabIcon(tab);
        const active = tab.id === activeTabId;
        const dirty = isTabDirty(tab);
        return (
          <div
            key={tab.id}
            onClick={() => setActiveTab(tab.id)}
            onKeyDown={(event) => {
              if (event.key === 'Enter' || event.key === ' ') {
                event.preventDefault();
                setActiveTab(tab.id);
              }
            }}
            role="tab"
            tabIndex={0}
            aria-selected={active}
            className={cn(
              'group relative flex h-9 max-w-[180px] shrink-0 cursor-pointer select-none items-center gap-1.5 whitespace-nowrap rounded-[10px] px-2.5 text-[12.5px] transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-white/20 sm:max-w-[200px]',
              active
                ? 'bg-white/[0.08] text-foreground'
                : 'text-foreground-subtle hover:bg-white/[0.045] hover:text-foreground-muted',
            )}
            title={tab.path ?? tab.title}
          >
            <Icon className="h-3.5 w-3.5 shrink-0 opacity-80" />
            <span className="max-w-[104px] truncate font-medium sm:max-w-[138px]">{tab.title}</span>
            {/* Every tab is closable now — the Workspace tab re-opens from the launcher. */}
            <button
              type="button"
              onClick={(event) => { event.stopPropagation(); onRequestClose(tab); }}
              className={cn('ml-0.5 grid shrink-0 place-items-center rounded-lg text-foreground-subtle transition-colors hover:bg-white/[0.1] hover:text-foreground', isMobile ? 'h-8 w-8' : 'h-7 w-7')}
              title="关闭标签页"
              aria-label={`关闭 ${tab.title}`}
            >
              {dirty ? (
                <>
                  <Circle className="h-1.5 w-1.5 fill-primary text-primary group-hover:hidden" />
                  <X className="hidden h-3 w-3 group-hover:block" />
                </>
              ) : (
                <X className="h-3 w-3" />
              )}
            </button>
          </div>
        );
      })}
    </div>
  );
}
