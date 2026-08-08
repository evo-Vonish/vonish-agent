import { Box, Code2, FileCode, FileText, FileType2, Globe, Image as ImageIcon, MessageSquare, Presentation, Table, X } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useReferenceStore } from '@/stores/referenceStore';
import type { ReferenceSourceType } from '@/types';

function refIcon(type: ReferenceSourceType) {
  switch (type) {
    case 'chat': return MessageSquare;
    case 'file-selection': return FileCode;
    case 'markdown-block': return FileText;
    case 'html-element': return Code2;
    case 'pdf-selection': return FileType2;
    case 'doc-block': return FileText;
    case 'sheet-range': return Table;
    case 'slide':
    case 'slide-element': return Presentation;
    case 'image': return ImageIcon;
    case 'browser-element': return Globe;
    default: return Box;
  }
}

export function ReferenceBar({ className }: { className?: string }) {
  const references = useReferenceStore((s) => s.references);
  const removeReference = useReferenceStore((s) => s.removeReference);
  const clearReferences = useReferenceStore((s) => s.clearReferences);
  const focusSource = useReferenceStore((s) => s.focusSource);

  if (references.length === 0) return null;

  return (
    <div className={cn('mb-2 flex flex-wrap items-center gap-1.5', className)}>
      {references.map((ref, index) => {
        const Icon = refIcon(ref.sourceType);
        return (
          <div
            key={ref.id}
            className="group flex max-w-[280px] flex-shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border border-primary/30 bg-primary/[0.08] py-1 pl-2.5 pr-1 text-[10.5px] text-primary"
          >
            <Icon className="h-3.5 w-3.5 shrink-0" />
            <button
              type="button"
              onClick={() => focusSource(ref.id)}
              title={ref.instruction ? `${ref.instruction}\n\n${ref.preview}` : ref.preview}
              className="min-w-0 flex-1 truncate text-left transition-colors hover:text-white"
            >
              [{index + 1}] {ref.title}
            </button>
            {ref.instruction && (
              <span title={ref.instruction} className="shrink-0 rounded-full bg-primary/20 px-1.5 py-px text-[10px] font-medium text-primary-hover">
                指令
              </span>
            )}
            <button
              type="button"
              onClick={() => removeReference(ref.id)}
              className="shrink-0 rounded-full p-0.5 opacity-70 transition-opacity hover:bg-white/10 hover:opacity-100"
              title="移除引用"
            >
              <X className="h-3 w-3" />
            </button>
          </div>
        );
      })}
      {references.length > 1 && (
        <button
          type="button"
          onClick={clearReferences}
          className="flex-shrink-0 whitespace-nowrap rounded-md px-2 py-1 font-mono text-[10px] text-foreground-subtle transition-colors hover:bg-white/[0.06] hover:text-foreground-muted"
        >
          全部 ▾
        </button>
      )}
    </div>
  );
}
