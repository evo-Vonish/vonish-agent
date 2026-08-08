import { FolderTree, Settings } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useWorkbenchStore } from '@/stores/workbenchStore';
import { useChatStore } from '@/stores/chatStore';
import { useI18n } from '@/i18n';
import { Tooltip } from '@/components/ui/Tooltip';
import { useUIStore } from '@/stores/uiStore';

interface TopBarProps {
  className?: string;
}

export function TopBar({ className }: TopBarProps) {
  const isMobile = useUIStore((s) => s.isMobile);
  const { currentConversationId, conversations } = useChatStore();
  const { t } = useI18n();
  const currentConv = conversations.find((c) => c.id === currentConversationId);

  return (
    <header
      className={cn(
        'z-30 flex h-11 flex-shrink-0 select-none items-center justify-between gap-2 border-b border-white/[0.08] bg-background px-3 sm:gap-3 sm:px-4',
        className
      )}
    >
      <div className="flex min-w-0 items-center gap-2">
        <span className="h-2.5 w-2.5 flex-none rotate-45 rounded-[2px] bg-primary" />
        <span className="max-w-[min(48vw,200px)] truncate text-[13px] font-semibold text-foreground sm:max-w-[360px] sm:text-[13.5px]">
          {currentConv?.title ?? t('chat.title')}
        </span>
      </div>

      <div className="flex min-w-0 items-center gap-0.5 sm:gap-2">
        <Tooltip content="Settings">
          <button
            type="button"
            onClick={() => useWorkbenchStore.getState().openSpecialTab('settings')}
            className={cn('grid place-items-center rounded-lg text-foreground-muted transition-colors hover:bg-white/[0.06] hover:text-primary', isMobile ? 'h-10 w-10' : 'p-1.5')}
            aria-label="打开设置"
          >
            <Settings className="h-4 w-4" />
          </button>
        </Tooltip>
        <Tooltip content="Workspace">
          <button
            type="button"
            onClick={() => useWorkbenchStore.getState().openSpecialTab('workspace')}
            className={cn('grid place-items-center rounded-lg text-foreground-muted transition-colors hover:bg-white/[0.06] hover:text-primary', isMobile ? 'h-10 w-10' : 'p-1.5')}
            aria-label="打开 Workspace"
          >
            <FolderTree className="h-4 w-4" />
          </button>
        </Tooltip>
      </div>
    </header>
  );
}
