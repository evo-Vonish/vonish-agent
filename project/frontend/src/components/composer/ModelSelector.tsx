import { useState } from 'react';
import { ChevronDown, Check, Cpu } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useChatStore } from '@/stores/chatStore';

interface ModelSelectorProps {
  className?: string;
}

export function ModelSelector({ className }: ModelSelectorProps) {
  const [open, setOpen] = useState(false);
  const { models, selectedModelId, setSelectedModel } = useChatStore();
  const selected = models.find((m) => m.id === selectedModelId);

  return (
    <div className={cn('relative', className)}>
      <button
        onClick={() => setOpen(!open)}
        className="flex h-[30px] items-center gap-1.5 rounded-lg border border-border px-3 font-mono text-[11px] text-foreground-muted transition-colors hover:border-primary/40 hover:text-foreground"
      >
        <Cpu className="w-3.5 h-3.5" />
        <span className="max-w-[100px] truncate">{selected?.name ?? '选择模型'}</span>
        <ChevronDown className={cn('w-3 h-3 text-foreground-subtle transition-transform', open && 'rotate-180')} />
      </button>

      {open && (
        <>
          <div className="fixed inset-0 z-40" onClick={() => setOpen(false)} />
          <div className="absolute left-0 bottom-full z-50 mb-2 w-[280px] overflow-hidden rounded-[11px] border border-border bg-surface p-1.5 shadow-[0_22px_50px_rgba(0,0,0,0.6)]">
            {models.map((model) => {
              const active = selectedModelId === model.id;
              return (
                <button
                  key={model.id}
                  onClick={() => {
                    setSelectedModel(model.id);
                    setOpen(false);
                  }}
                  className={cn(
                    'w-full rounded-lg px-3 py-2 text-left transition-colors',
                    active ? 'bg-primary/[0.08]' : 'hover:bg-primary/[0.06]',
                  )}
                >
                  <div className="flex items-center gap-2">
                    <Cpu className="h-3.5 w-3.5 flex-shrink-0 text-foreground-muted" />
                    <span className="min-w-0 flex-1 truncate font-mono text-[11.5px] text-foreground">{model.name}</span>
                    {active && <Check className="h-3.5 w-3.5 flex-shrink-0 text-primary" />}
                  </div>
                  <div className="mt-0.5 truncate pl-5 text-[10.5px] text-foreground-subtle">{model.description}</div>
                </button>
              );
            })}
          </div>
        </>
      )}
    </div>
  );
}
