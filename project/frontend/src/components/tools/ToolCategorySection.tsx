import { useState } from 'react';
import {
  FolderOpen,
  Globe,
  Image,
  Terminal,
  Code2,
  ChevronDown,
  ChevronUp,
  Power,
  PowerOff,
  MousePointerClick,
} from 'lucide-react';
import { useShallow } from 'zustand/shallow';
import { cn } from '@/lib/utils';
import type { ToolCategoryType } from '@/types/tools';
import { useToolStore } from '@/stores/useToolStore';
import { useI18n } from '@/i18n';
import { ToolCard } from './ToolCard';

const CATEGORY_ICON_MAP: Record<ToolCategoryType, React.ComponentType<{ className?: string }>> = {
  file_ops: FolderOpen,
  workspace: LayoutIcon,
  python_ops: Code2,
  web_search: Globe,
  web_ops: Globe,
  research: Globe,
  visual_asset: Image,
  browser: MousePointerClick,
  shell_ops: Terminal,
  system: Terminal,
};

function LayoutIcon({ className }: { className?: string }) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      width="24"
      height="24"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
    >
      <rect width="18" height="18" x="3" y="3" rx="2" ry="2" />
      <line x1="3" x2="21" y1="9" y2="9" />
      <line x1="9" x2="9" y1="21" y2="9" />
    </svg>
  );
}

interface ToolCategorySectionProps {
  category: ToolCategoryType;
  searchQuery?: string;
  filterMode?: 'all' | 'enabled' | 'failed' | 'high_risk';
}

export function ToolCategorySection({ category, searchQuery = '', filterMode = 'all' }: ToolCategorySectionProps) {
  const [collapsed, setCollapsed] = useState(false);
  const normalizedQuery = searchQuery.trim().toLowerCase();
  const { t } = useI18n();
  const tools = useToolStore(
    useShallow((s) =>
      s.tools.filter(
        (t) =>
          t.category === category &&
          (!normalizedQuery ||
            t.name.toLowerCase().includes(normalizedQuery) ||
            t.description.toLowerCase().includes(normalizedQuery)) &&
          (filterMode === 'all' ||
            (filterMode === 'enabled' && t.isEnabled) ||
            (filterMode === 'failed' && t.lastStatus === 'failed') ||
            (filterMode === 'high_risk' && (t.riskLevel === 'high' || t.approvalLevel === 'required'))),
      ),
    ),
  );
  const enableCategory = useToolStore((s) => s.enableCategory);
  const disableCategory = useToolStore((s) => s.disableCategory);

  const IconComponent = CATEGORY_ICON_MAP[category];
  const label = t(`toolCategory.${category}`);
  const enabledCount = tools.filter((t) => t.isEnabled).length;
  const totalCount = tools.length;
  const allEnabled = enabledCount === totalCount && totalCount > 0;
  const allDisabled = enabledCount === 0;

  const handleToggleAll = () => {
    if (allEnabled) {
      disableCategory(category);
    } else {
      enableCategory(category);
    }
  };

  if (tools.length === 0) return null;

  return (
    <div className="space-y-3">
      {/* Category header */}
      <div className="flex items-center justify-between">
        <button
          onClick={() => setCollapsed(!collapsed)}
          className="group flex items-center gap-2"
        >
          <IconComponent className="h-4 w-4 text-foreground-subtle transition-colors group-hover:text-foreground" />
          <h3 className="font-mono-code text-[11px] tracking-[1px] text-foreground-muted transition-colors group-hover:text-foreground">{label}</h3>
          <span className="text-[11px] text-foreground-subtle">
            ({enabledCount}/{totalCount})
          </span>
          <span className="text-foreground-subtle transition-colors group-hover:text-foreground">
            {collapsed ? (
              <ChevronDown className="w-3.5 h-3.5" />
            ) : (
              <ChevronUp className="w-3.5 h-3.5" />
            )}
          </span>
        </button>

        <div className="flex items-center gap-2">
          {/* Status indicator */}
          {allDisabled ? (
            <span className="text-[10px] text-foreground-subtle">— {t('tool.allDisabled')}</span>
          ) : allEnabled ? (
            <span className="text-[10px] text-primary">— {t('tool.allEnabled')}</span>
          ) : (
            <span className="text-[10px] text-warning">— {t('tool.partial')}</span>
          )}

          {/* Enable/Disable all button */}
          <button
            onClick={handleToggleAll}
            className={cn(
              'flex items-center gap-1 rounded-md border px-2 py-1 text-[10px] font-medium transition-colors',
              allEnabled
                ? 'border-error/35 text-error hover:bg-error/[0.08]'
                : 'border-primary/35 text-primary hover:bg-primary/[0.08]'
            )}
          >
            {allEnabled ? (
              <>
                <PowerOff className="w-3 h-3" />
                {t('tool.disableAll')}
              </>
            ) : (
              <>
                <Power className="w-3 h-3" />
                {t('tool.enableAll')}
              </>
            )}
          </button>
        </div>
      </div>

      {/* Tools list */}
      <div
        className={cn(
          'space-y-2 transition-all duration-300 ease-in-out overflow-hidden',
          collapsed ? 'max-h-0 opacity-0' : 'max-h-[2000px] opacity-100'
        )}
      >
        {tools.map((tool) => (
          <ToolCard key={tool.name} tool={tool} />
        ))}
      </div>
    </div>
  );
}
