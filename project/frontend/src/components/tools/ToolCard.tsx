import { useState, useRef } from 'react';
import {
  FileText,
  Globe,
  Image,
  FolderOpen,
  Terminal,
  Code2,
  ChevronDown,
  ChevronUp,
  Copy,
  Check,
  Zap,
  MousePointerClick,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import type { ToolDefinition, ApprovalLevel } from '@/types/tools';
import { APPROVAL_LEVEL_LABELS } from '@/types/tools';
import { ToolToggle } from './ToolToggle';
import { useToolStore } from '@/stores/useToolStore';
import { useI18n } from '@/i18n';

const CATEGORY_ICON_MAP: Record<string, React.ComponentType<any>> = {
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

function LayoutIcon(props: React.SVGProps<SVGSVGElement>) {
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
      {...props}
    >
      <rect width="18" height="18" x="3" y="3" rx="2" ry="2" />
      <line x1="3" x2="21" y1="9" y2="9" />
      <line x1="9" x2="9" y1="21" y2="9" />
    </svg>
  );
}

interface ToolCardProps {
  tool: ToolDefinition;
}

export function ToolCard({ tool }: ToolCardProps) {
  const [expanded, setExpanded] = useState(false);
  const [copied, setCopied] = useState(false);
  const schemaRef = useRef<HTMLPreElement>(null);
  const toggleTool = useToolStore((s) => s.toggleTool);
  const { t } = useI18n();

  const IconComponent = CATEGORY_ICON_MAP[tool.category] || FileText;

  const handleCopySchema = async () => {
    const schemaText = JSON.stringify(tool.schema, null, 2);
    await navigator.clipboard.writeText(schemaText);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const approvalDotColor =
    tool.approvalLevel === 'auto' ? '#4be6a0' : tool.approvalLevel === 'suggest' ? '#E3A455' : '#FF6B7D';
  const approvalLabel = APPROVAL_LEVEL_LABELS[tool.approvalLevel as ApprovalLevel];

  return (
    <div
      className={cn(
        'rounded-[11px] border transition-colors duration-200',
        tool.isEnabled ? 'border-white/[0.09] bg-white/[0.02]' : 'border-white/[0.06] bg-transparent',
        'hover:bg-white/[0.03]'
      )}
    >
      {/* Main row — use grid instead of flex to prevent squeeze-overlap */}
      <div
        className="grid items-center gap-3 px-3.5 py-2.5 cursor-pointer"
        style={{ gridTemplateColumns: '14px 1fr auto auto auto 18px' }}
        onClick={() => setExpanded(!expanded)}
      >
        {/* Status glyph (diamond = enabled, hollow square = disabled) */}
        <div className="flex items-center justify-center">
          {tool.isEnabled ? (
            <span className="h-[6px] w-[6px] rotate-45 bg-primary" />
          ) : (
            <span className="h-[6px] w-[6px] border border-white/30" />
          )}
        </div>

        {/* Name + Description — truncates to prevent overflow */}
        <div className="min-w-0 flex items-center gap-2">
          <IconComponent className={cn('h-4 w-4 shrink-0', tool.isEnabled ? 'text-foreground-muted' : 'text-foreground-subtle')} />
          <div className="min-w-0">
            <div className="flex items-center gap-1.5">
              <span className={cn('truncate font-mono-code text-[12px]', tool.isEnabled ? 'text-foreground' : 'text-foreground-subtle')}>{tool.name}</span>
              {tool.supportsParallel && (
                <Zap className="w-3 h-3 text-warning flex-shrink-0" />
              )}
            </div>
            <p className="truncate text-[10.5px] text-foreground-subtle">{tool.description}</p>
          </div>
        </div>

        {/* Approval Level Badge */}
        <span className="hidden items-center gap-1.5 whitespace-nowrap text-[11px] text-foreground-muted sm:inline-flex">
          <span className="h-2 w-2 rounded-[2px]" style={{ background: approvalDotColor }} />
          {approvalLabel}
        </span>

        {/* Toggle */}
        <div onClick={(e) => e.stopPropagation()}>
          <ToolToggle enabled={tool.isEnabled} onToggle={() => toggleTool(tool.name)} />
        </div>

        {/* Expand chevron */}
        <div className="text-foreground-subtle flex items-center justify-center">
          {expanded ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
        </div>
      </div>

      {/* Expanded schema section */}
      <div
        className={cn(
          'overflow-hidden transition-all duration-300 ease-in-out',
          expanded ? 'max-h-[500px] opacity-100' : 'max-h-0 opacity-0'
        )}
      >
        <div className="border-t border-white/[0.07] px-4 pb-3">
          <div className="flex items-center justify-between py-2">
            <span className="font-mono-code text-[9.5px] tracking-[1.5px] text-foreground-subtle">{t('tool.schema')}</span>
            <button
              onClick={handleCopySchema}
              className={cn(
                'flex items-center gap-1 rounded-md px-2 py-1 text-[10px] font-medium transition-colors',
                copied
                  ? 'bg-success/20 text-success'
                  : 'bg-white/[0.05] text-foreground-muted hover:bg-white/[0.08] hover:text-foreground'
              )}
            >
              {copied ? (
                <>
                  <Check className="w-3 h-3" />
                  {t('tool.copySchemaDone')}
                </>
              ) : (
                <>
                  <Copy className="w-3 h-3" />
                  {t('tool.copySchema')}
                </>
              )}
            </button>
          </div>
          <pre
            ref={schemaRef}
            className="max-h-64 overflow-x-auto overflow-y-auto rounded-md border border-white/10 bg-[var(--v-panel)] p-3 font-mono-code text-[11px] leading-relaxed text-foreground-muted"
          >
            {JSON.stringify(tool.schema, null, 2)}
          </pre>
          {/* Tool metadata */}
          <div className="mt-2 flex flex-wrap gap-3 text-[10px] text-foreground-subtle">
            <span className="flex items-center gap-1">
              <span className="text-foreground-muted">Risk:</span>
              <span className={cn(tool.riskLevel === 'high' && 'text-error', tool.riskLevel === 'medium' && 'text-warning')}>
                {tool.riskLevel ?? 'low'}
              </span>
            </span>
            <span className="flex items-center gap-1">
              <span className="text-foreground-muted">Workspace:</span>
              <span>{tool.workspaceBound ? t('tool.yes') : t('tool.no')}</span>
            </span>
            <span className="flex items-center gap-1">
              <span className="text-foreground-muted">{t('tool.capabilities')}:</span>
              <span>{tool.capabilities.join(', ') || 'none'}</span>
            </span>
            <span className="flex items-center gap-1">
              <span className="text-foreground-muted">{t('tool.parallel')}:</span>
              <span>{tool.supportsParallel ? t('tool.yes') : t('tool.no')}</span>
            </span>
            <span className="flex items-center gap-1">
              <span className="text-foreground-muted">{t('tool.readonly')}:</span>
              <span>{tool.isReadOnly ? t('tool.yes') : t('tool.no')}</span>
            </span>
            {tool.lastUsed && (
              <span className="flex items-center gap-1">
                <span className="text-foreground-muted">Last used:</span>
                <span>{new Date(tool.lastUsed).toLocaleString()}</span>
              </span>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
