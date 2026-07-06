import { FolderTree, Settings } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useWorkbenchStore } from '@/stores/workbenchStore';
import { useChatStore } from '@/stores/chatStore';
import { useI18n } from '@/i18n';
import { Tooltip } from '@/components/ui/Tooltip';

interface TopBarProps {
  className?: string;
}

export function TopBar({ className }: TopBarProps) {
  const { currentConversationId, conversations, selectedModelId, models } = useChatStore();
  const { t } = useI18n();
  const currentConv = conversations.find((c) => c.id === currentConversationId);
  const model = models.find((item) => item.id === selectedModelId);

  return (
    <header
      className={cn(
        'z-30 flex h-11 flex-shrink-0 select-none items-center justify-between gap-3 border-b border-white/[0.09] bg-transparent px-4',
        className
      )}
    >
      <div className="flex min-w-0 items-center gap-2">
        <span className="h-2.5 w-2.5 flex-none rotate-45 rounded-[2px] bg-primary" />
        <span className="max-w-[200px] truncate text-[13px] font-semibold text-foreground sm:max-w-[360px]">
          {currentConv?.title ?? t('chat.title')}
        </span>
      </div>

      <div className="flex min-w-0 items-center gap-2">
        <span className="hidden max-w-[220px] truncate rounded-md border border-white/[0.14] px-2 py-1 font-mono text-[11px] text-foreground-muted sm:block">
          {model?.name ?? selectedModelId}
        </span>
        <Tooltip content="Settings">
          <button
            type="button"
            onClick={() => useWorkbenchStore.getState().openSpecialTab('settings')}
            className="rounded-lg p-1.5 text-foreground-muted transition-colors hover:bg-white/[0.06] hover:text-primary"
          >
            <Settings className="h-4 w-4" />
          </button>
        </Tooltip>
        <Tooltip content="Workspace">
          <button
            type="button"
            onClick={() => useWorkbenchStore.getState().openSpecialTab('workspace')}
            className="rounded-lg p-1.5 text-foreground-muted transition-colors hover:bg-white/[0.06] hover:text-primary"
          >
            <FolderTree className="h-4 w-4" />
          </button>
        </Tooltip>
      </div>
    </header>
  );
}
