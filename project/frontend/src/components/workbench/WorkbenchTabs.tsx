import { Circle, FileCode, FileText, FileType2, FolderTree, Globe2, Image as ImageIcon, MessagesSquare, Settings, TerminalSquare, X } from 'lucide-react';
import { cn } from '@/lib/utils';
import { isTabDirty, useWorkbenchStore, type WorkbenchTab } from '@/stores/workbenchStore';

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
  const tabs = useWorkbenchStore((s) => s.tabs);
  const activeTabId = useWorkbenchStore((s) => s.activeTabId);
  const setActiveTab = useWorkbenchStore((s) => s.setActiveTab);

  return (
    <div className="flex min-w-0 flex-1 items-stretch overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
      {tabs.map((tab) => {
        const Icon = tabIcon(tab);
        const active = tab.id === activeTabId;
        const dirty = isTabDirty(tab);
        return (
          <div
            key={tab.id}
            onClick={() => setActiveTab(tab.id)}
            className={cn(
              'group relative flex shrink-0 cursor-pointer select-none items-center gap-1.5 whitespace-nowrap border-r border-white/[0.07] px-3 text-[11.5px] transition-colors max-w-[190px]',
              active
                ? 'bg-background text-foreground after:absolute after:inset-x-0 after:bottom-[-1px] after:h-[2px] after:bg-primary'
                : 'text-foreground-subtle hover:bg-white/[0.02] hover:text-foreground-muted',
            )}
            title={tab.path ?? tab.title}
          >
            <Icon className="h-3.5 w-3.5 shrink-0 opacity-85" />
            <span className="max-w-[130px] truncate font-mono-code text-[10.5px]">{tab.title}</span>
            {/* Every tab is closable now — the Workspace tab re-opens from the launcher. */}
            <button
              type="button"
              onClick={(event) => { event.stopPropagation(); onRequestClose(tab); }}
              className="ml-0.5 grid h-3.5 w-3.5 shrink-0 place-items-center rounded text-foreground-subtle transition-colors hover:bg-white/[0.12] hover:text-foreground"
              title="关闭标签页"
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
