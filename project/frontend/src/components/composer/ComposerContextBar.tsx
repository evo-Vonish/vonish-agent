import { Box, FileCode, FileText, Image as ImageIcon, MessageSquareQuote, X } from 'lucide-react';
import { cn, formatBytes } from '@/lib/utils';
import { useReferenceStore } from '@/stores/referenceStore';
import type { ReferenceSourceType } from '@/types';

interface AttachmentItem {
  id: string;
  name: string;
  type: string;
  size: number;
  uploading?: boolean;
}

interface ComposerContextBarProps {
  attachments: AttachmentItem[];
  onRemoveAttachment: (id: string) => void;
  className?: string;
}

function fileIcon(type: string) {
  if (type.startsWith('image/')) return ImageIcon;
  if (type.includes('code') || type.includes('text')) return FileCode;
  return FileText;
}

function refIcon(type: ReferenceSourceType) {
  switch (type) {
    case 'chat':
      return MessageSquareQuote;
    case 'image':
      return ImageIcon;
    case 'file-selection':
    case 'markdown-block':
    case 'artifact-block':
      return FileText;
    default:
      return Box;
  }
}

export function ComposerContextBar({ attachments, onRemoveAttachment, className }: ComposerContextBarProps) {
  const references = useReferenceStore((state) => state.references);
  const removeReference = useReferenceStore((state) => state.removeReference);
  const clearReferences = useReferenceStore((state) => state.clearReferences);
  const focusSource = useReferenceStore((state) => state.focusSource);
  if (attachments.length === 0 && references.length === 0) return null;

  return (
    <div className={cn('flex flex-wrap gap-1.5 overflow-x-auto rounded-t-[13px] px-3.5 py-2.5', className)}>
      {attachments.map((att) => {
        const Icon = fileIcon(att.type);
        return (
          <div
            key={att.id}
            className={cn(
              'group flex max-w-[260px] flex-shrink-0 items-center gap-1.5 rounded-full border py-1 pl-2.5 pr-1 font-mono text-[10px]',
              att.uploading ? 'border-dashed border-border text-foreground-muted' : 'border-border text-foreground-subtle',
            )}
          >
            <Icon className="h-3.5 w-3.5 shrink-0" />
            <span className="min-w-0 truncate text-foreground">{att.name}</span>
            <span className="shrink-0">{att.uploading ? '上传中' : formatBytes(att.size)}</span>
            <button
              type="button"
              onClick={() => onRemoveAttachment(att.id)}
              disabled={att.uploading}
              className="shrink-0 rounded-full p-0.5 opacity-70 transition-opacity hover:bg-white/10 hover:opacity-100 disabled:cursor-not-allowed disabled:opacity-30"
              title="移除文件"
            >
              <X className="h-3 w-3" />
            </button>
          </div>
        );
      })}
      {references.map((ref, index) => {
        const Icon = refIcon(ref.sourceType);
        return (
          <div
            key={ref.id}
            className="group flex max-w-[280px] flex-shrink-0 items-center gap-1.5 rounded-full border border-primary/30 bg-primary/[0.08] py-1 pl-2.5 pr-1 text-[10.5px] text-primary"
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
            {ref.instruction && <span className="shrink-0 rounded-full bg-primary/20 px-1.5 py-px text-[10px] font-medium text-primary-hover">指令</span>}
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
          className="flex-shrink-0 rounded-md px-2 py-1 font-mono text-[10px] text-foreground-subtle transition-colors hover:bg-white/[0.06] hover:text-foreground-muted"
        >
          清除引用
        </button>
      )}
    </div>
  );
}
