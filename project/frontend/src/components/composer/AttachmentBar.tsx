import { X, FileText, Image, FileCode, Loader2 } from 'lucide-react';
import { cn } from '@/lib/utils';
import { formatBytes } from '@/lib/utils';

interface AttachmentItem {
  id: string;
  name: string;
  type: string;
  size: number;
  uploading?: boolean;
}

interface AttachmentBarProps {
  attachments: AttachmentItem[];
  onRemove: (id: string) => void;
  className?: string;
}

function getFileIcon(type: string) {
  if (type.startsWith('image/')) return Image;
  if (type.includes('code') || type.includes('text')) return FileCode;
  return FileText;
}

export function AttachmentBar({ attachments, onRemove, className }: AttachmentBarProps) {
  if (attachments.length === 0) return null;

  return (
    <div className={cn('flex flex-wrap gap-2 overflow-x-auto px-3.5 pt-2.5', className)}>
      {attachments.map((att) => {
        const Icon = getFileIcon(att.type);
        return (
          <div
            key={att.id}
            className={cn(
              'group relative flex min-w-0 max-w-[240px] flex-shrink-0 items-center gap-1.5 rounded-full border px-2.5 py-1 font-mono text-[10px]',
              att.uploading
                ? 'border-dashed border-border text-foreground-muted'
                : 'border-border text-foreground-subtle',
            )}
          >
            {att.uploading ? (
              <Loader2 className="h-3 w-3 flex-shrink-0 animate-spin text-primary" />
            ) : (
              <Icon className="h-3 w-3 flex-shrink-0" />
            )}
            <span className="min-w-0 max-w-[120px] truncate">{att.name}</span>
            <span className="flex-shrink-0">
              {att.uploading ? '上传中' : formatBytes(att.size)}
            </span>
            <button
              onClick={() => onRemove(att.id)}
              disabled={att.uploading}
              className="flex-shrink-0 rounded-full p-0.5 opacity-70 transition-opacity hover:bg-error/20 hover:text-error group-hover:opacity-100 disabled:cursor-not-allowed disabled:opacity-30"
              aria-label={`移除 ${att.name}`}
            >
              <X className="h-3 w-3" />
            </button>
          </div>
        );
      })}
    </div>
  );
}
