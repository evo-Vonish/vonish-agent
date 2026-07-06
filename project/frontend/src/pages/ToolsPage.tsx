import { useState } from 'react';
import { Plus, Wrench, Search, SlidersHorizontal } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useToolStore } from '@/stores/useToolStore';
import { useI18n } from '@/i18n';
import { ToolCategorySection } from '@/components/tools/ToolCategorySection';
import { AddToolModal } from '@/components/tools/AddToolModal';
import type { ToolCategoryType } from '@/types/tools';

const CATEGORY_ORDER: ToolCategoryType[] = ['file_ops', 'workspace', 'python_ops', 'research', 'visual_asset', 'web_ops', 'browser', 'shell_ops', 'system'];

export default function ToolsPage() {
  const [showAddModal, setShowAddModal] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [filterMode, setFilterMode] = useState<'all' | 'enabled' | 'failed' | 'high_risk'>('all');
  const { t } = useI18n();

  const tools = useToolStore((s) => s.tools);
  const enabledCount = tools.filter((t) => t.isEnabled).length;
  const totalCount = tools.length;
  const failedCount = tools.filter((t) => t.lastStatus === 'failed').length;
  const highRiskCount = tools.filter((t) => t.riskLevel === 'high' || t.approvalLevel === 'required').length;

  // Filter categories based on search
  const visibleCategories = searchQuery.trim()
    ? CATEGORY_ORDER.filter((cat) => {
        const catTools = tools.filter(
          (t) =>
            t.category === cat &&
            (t.name.toLowerCase().includes(searchQuery.toLowerCase()) ||
              t.description.toLowerCase().includes(searchQuery.toLowerCase())) &&
            (filterMode === 'all' ||
              (filterMode === 'enabled' && t.isEnabled) ||
              (filterMode === 'failed' && t.lastStatus === 'failed') ||
              (filterMode === 'high_risk' && (t.riskLevel === 'high' || t.approvalLevel === 'required')))
        );
        return catTools.length > 0;
      })
    : CATEGORY_ORDER;

  return (
    <div className="h-full flex flex-col bg-background overflow-hidden">
      {/* Header */}
      <div className="flex-shrink-0 border-b border-white/[0.08] bg-[var(--v-bg)]">
        <div className="flex items-center justify-between px-5 py-4">
          <div className="flex items-center gap-3">
            <div className="flex h-8 w-8 items-center justify-center rounded-[9px] border border-primary/30 bg-primary/[0.1]">
              <Wrench className="h-4 w-4 text-primary" />
            </div>
            <div>
              <h1 className="text-[15px] font-semibold text-foreground">{t('tool.title')}</h1>
              <p className="font-mono-code text-[10.5px] tracking-[.5px] text-foreground-subtle">
                {t('tool.enabled', { enabled: String(enabledCount), total: String(totalCount) })}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-3">
            {/* Search */}
            <div className="relative hidden sm:block">
              <Search className="absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-foreground-subtle" />
              <input
                type="text"
                placeholder="搜索工具…"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="h-8 w-56 rounded-[9px] border border-white/10 bg-white/[0.05] pl-8 pr-3 text-[11.5px] text-foreground outline-none transition-colors placeholder:text-foreground-subtle focus:border-primary/65"
              />
            </div>

            {/* Add Tool button */}
            <button
              onClick={() => setShowAddModal(true)}
              className={cn(
                'flex h-9 items-center gap-1.5 rounded-[9px] px-3.5 text-[12px] font-semibold transition-colors',
                'bg-primary text-[#241708] hover:bg-primary-hover'
              )}
            >
              <Plus className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">添加工具</span>
            </button>
          </div>
        </div>

        {/* Stats bar */}
        <div className="flex items-center gap-6 px-5 pb-3">
          <div className="flex items-center gap-2">
            <span className="h-2 w-2 rounded-[2px]" style={{ background: '#4be6a0' }} />
            <span className="text-[11px] text-foreground-muted">
              {tools.filter((t) => t.approvalLevel === 'auto').length} 自动执行
            </span>
          </div>
          <div className="flex items-center gap-2">
            <span className="h-2 w-2 rounded-[2px] bg-primary" />
            <span className="text-[11px] text-foreground-muted">
              {tools.filter((t) => t.approvalLevel === 'suggest').length} 需确认
            </span>
          </div>
          <div className="flex items-center gap-2">
            <span className="h-2 w-2 rounded-[2px] bg-error" />
            <span className="text-[11px] text-foreground-muted">
              {tools.filter((t) => t.approvalLevel === 'required').length} 高风险
            </span>
          </div>
          <div className="ml-auto hidden items-center gap-1 rounded-[9px] border border-white/10 bg-white/[0.02] p-1 sm:flex">
            <SlidersHorizontal className="mx-1 h-3.5 w-3.5 text-foreground-subtle" />
            {[
              ['all', `All ${totalCount}`],
              ['enabled', `Enabled ${enabledCount}`],
              ['failed', `Failed ${failedCount}`],
              ['high_risk', `High Risk ${highRiskCount}`],
            ].map(([value, label]) => (
              <button
                key={value}
                onClick={() => setFilterMode(value as typeof filterMode)}
                className={cn(
                  'rounded-md px-2 py-1 text-[11px] transition-colors',
                  filterMode === value
                    ? 'bg-primary/15 text-primary'
                    : 'text-foreground-subtle hover:bg-white/[0.05] hover:text-foreground',
                )}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        {/* Mobile search */}
        <div className="sm:hidden px-5 pb-3">
          <div className="relative">
            <Search className="absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-foreground-subtle" />
            <input
              type="text"
              placeholder="搜索工具…"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="h-8 w-full rounded-[9px] border border-white/10 bg-white/[0.05] pl-8 pr-3 text-[11.5px] text-foreground outline-none transition-colors placeholder:text-foreground-subtle focus:border-primary/65"
            />
          </div>
        </div>
      </div>

      {/* Content */}
      <div className="flex-1 overflow-y-auto px-5 py-5 space-y-8">
        {visibleCategories.length === 0 ? (
          <div className="flex flex-col items-center justify-center gap-2.5 py-16 text-center">
            <span className="h-[13px] w-[13px] rotate-45 rounded-[2px] bg-primary/50" />
            <p className="text-[12.5px] font-medium text-foreground-muted">没有匹配的工具</p>
            <p className="max-w-[220px] text-[11px] leading-[1.6] text-foreground-subtle">检查拼写，或换个关键词再试试。</p>
          </div>
        ) : (
          visibleCategories.map((category) => (
            <ToolCategorySection key={category} category={category} searchQuery={searchQuery} filterMode={filterMode} />
          ))
        )}
      </div>

      {/* Add Tool Modal */}
      <AddToolModal open={showAddModal} onClose={() => setShowAddModal(false)} />
    </div>
  );
}
