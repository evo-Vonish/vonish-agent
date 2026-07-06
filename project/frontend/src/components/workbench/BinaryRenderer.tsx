import { File, FileText, FileType2 } from 'lucide-react';
import { formatBytes } from '@/lib/utils';
import type { WorkbenchTab } from '@/stores/workbenchStore';

export function BinaryRenderer({ tab }: { tab: WorkbenchTab }) {
  const label = tab.kind === 'pdf' ? 'PDF' : tab.kind === 'office' ? 'Office 文档' : '二进制文件';
  const Icon = tab.kind === 'pdf' ? FileType2 : tab.kind === 'office' ? FileText : File;

  return (
    <div className="flex h-full flex-col items-center justify-center gap-3 p-8 text-center">
      <div className="flex h-16 w-16 items-center justify-center rounded-xl border border-border bg-surface">
        <Icon className="h-7 w-7 text-foreground-subtle" />
      </div>
      <div className="mt-1 text-[14px] font-medium text-foreground">{tab.title}</div>
      <div className="font-mono-code text-[10.5px] tracking-wide text-foreground-subtle">
        {label}
        {tab.size !== undefined ? ` · ${formatBytes(tab.size)}` : ''}
        {tab.mimeType ? ` · ${tab.mimeType}` : ''}
      </div>
      <div className="mt-2 max-w-[320px] text-[12px] leading-5 text-foreground-muted">
        此文件类型的工作台预览将在后续阶段提供。该文件仍可作为引用对象使用。
      </div>
    </div>
  );
}
