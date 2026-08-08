import { useState } from 'react';
import { Maximize2, Quote, ZoomIn, ZoomOut } from 'lucide-react';
import { cn, formatBytes } from '@/lib/utils';
import { useReferenceStore } from '@/stores/referenceStore';
import { useUIStore } from '@/stores/uiStore';
import type { WorkbenchTab } from '@/stores/workbenchStore';

export function ImageRenderer({ tab }: { tab: WorkbenchTab }) {
  const isMobile = useUIStore((s) => s.isMobile);
  const [scale, setScale] = useState(1);
  const addReference = useReferenceStore((s) => s.addReference);

  const quote = () =>
    addReference({
      sourceType: 'image',
      title: tab.title,
      preview: `图片 ${tab.title}${tab.mimeType ? ` · ${tab.mimeType}` : ''}${tab.size ? ` · ${formatBytes(tab.size)}` : ''}`,
      location: { filePath: tab.path, workspaceId: tab.workspaceId ?? undefined },
    });

  if (!tab.content) {
    return (
      <div className="flex h-full items-center justify-center p-6 text-center text-[12px] text-foreground-muted">
        无法预览：图片为空或超过预览大小限制{tab.size ? `（${formatBytes(tab.size)}）` : ''}。
      </div>
    );
  }

  const src = `data:${tab.mimeType ?? 'image/png'};base64,${tab.content}`;

  return (
    <div className="flex h-full min-h-0 flex-col bg-surface">
      <div className={`flex shrink-0 items-center gap-1.5 overflow-x-auto border-b border-border ${isMobile ? 'h-12 px-2' : 'h-[42px] px-3.5'}`}>
        <span className="truncate text-[12px] font-medium text-foreground">{tab.title}</span>
        <div className="h-4 w-px shrink-0 bg-border" />
        <span className="shrink-0 font-mono-code text-[9.5px] tracking-wide text-foreground-subtle">
          {tab.mimeType ?? 'image'}{tab.size !== undefined ? ` · ${formatBytes(tab.size)}` : ''}
        </span>
        <div className="ml-auto" />
        <button onClick={() => setScale((s) => Math.max(0.1, +(s - 0.25).toFixed(2)))} className={cn('flex shrink-0 items-center justify-center rounded-md text-foreground-muted transition-colors hover:bg-white/[0.06] hover:text-foreground', isMobile ? 'h-10 w-10' : 'h-[26px] w-[26px]')} title="缩小">
          <ZoomOut className="h-4 w-4" />
        </button>
        <span className="w-12 shrink-0 text-center font-mono-code text-[10.5px] text-foreground-muted">{Math.round(scale * 100)}%</span>
        <button onClick={() => setScale((s) => Math.min(8, +(s + 0.25).toFixed(2)))} className={cn('flex shrink-0 items-center justify-center rounded-md text-foreground-muted transition-colors hover:bg-white/[0.06] hover:text-foreground', isMobile ? 'h-10 w-10' : 'h-[26px] w-[26px]')} title="放大">
          <ZoomIn className="h-4 w-4" />
        </button>
        <button onClick={() => setScale(1)} className={cn('flex shrink-0 items-center justify-center rounded-md text-foreground-muted transition-colors hover:bg-white/[0.06] hover:text-foreground', isMobile ? 'h-10 w-10' : 'h-[26px] w-[26px]')} title="适应窗口">
          <Maximize2 className="h-4 w-4" />
        </button>
      </div>
      <div
        className="min-h-0 flex-1 overflow-auto p-2 sm:p-4"
        style={{
          background:
            'repeating-conic-gradient(#161719 0% 25%, #131417 0% 50%) 0 0 / 22px 22px',
        }}
      >
        <img
          src={src}
          alt={tab.title}
          draggable={false}
          style={{ transform: `scale(${scale})`, transformOrigin: 'top left' }}
          className="max-w-none select-none"
        />
      </div>
      <div className="flex h-[30px] shrink-0 items-center gap-2.5 border-t border-border bg-surface px-3.5 font-mono-code text-[9.5px] tracking-wide text-foreground-subtle">
        <span>拖动缩放 · 引用整张图片</span>
        <div className="ml-auto" />
        <button
          onClick={quote}
          className={cn('flex shrink-0 items-center gap-1.5 rounded-full border border-primary/35 bg-primary/[0.08] px-2.5 font-sans text-[10.5px] tracking-normal text-primary transition-colors hover:bg-primary/[0.14]', isMobile ? 'h-10' : 'h-[22px]')}
          title="引用图片"
        >
          <Quote className="h-3 w-3" /> 引用
        </button>
      </div>
    </div>
  );
}
