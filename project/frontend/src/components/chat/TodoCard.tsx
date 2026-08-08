import { cn } from '@/lib/utils';
import { CheckCircle2, Circle, MinusCircle, AlertCircle, XCircle, Loader2 } from 'lucide-react';

export interface TodoItem {
  id: string;
  title: string;
  status: 'todo' | 'doing' | 'done' | 'blocked' | 'cancelled';
  note?: string;
  updated_at?: string;
}

interface TodoCardProps {
  items: TodoItem[];
  count?: number;
}

const STATUS_CONFIG = {
  todo:    { icon: Circle,        color: 'text-foreground-subtle', label: 'Todo' },
  doing:   { icon: Loader2,       color: 'text-primary animate-spin', label: 'Doing' },
  done:    { icon: CheckCircle2,  color: 'text-success', label: 'Done' },
  blocked: { icon: AlertCircle,   color: 'text-error',   label: 'Blocked' },
  cancelled:{ icon: XCircle,       color: 'text-foreground-subtle line-through', label: 'Cancelled' },
};

export function TodoCard({ items, count }: TodoCardProps) {
  if (!items?.length) return null;

  const doneCount = items.filter(i => i.status === 'done').length;

  return (
    <div className="mb-2 overflow-hidden rounded-md border border-white/[0.08] bg-[#1C1D20]">
      <div className="flex min-h-9 items-center justify-between border-b border-white/[0.07] px-3.5 py-2">
        <span className="text-[12.5px] font-medium text-foreground-muted">任务清单</span>
        <span className="font-mono-code text-[10.5px] text-foreground-subtle">
          {doneCount}/{items.length} done
        </span>
      </div>
      <div className="space-y-0.5 px-2.5 py-2">
        {items.map((item) => {
          const cfg = STATUS_CONFIG[item.status];
          const Icon = cfg.icon;
          return (
            <div
              key={item.id}
              className={cn(
                'flex min-h-8 items-start gap-2 rounded-md px-2 py-1.5 transition-colors',
                item.status === 'done' && 'opacity-60',
                item.status === 'blocked' && 'bg-error/5',
              )}
            >
              <Icon className={cn('mt-0.5 h-3.5 w-3.5 flex-shrink-0', cfg.color)} />
              <div className="min-w-0">
                <p className={cn('text-[13px] leading-5', item.status === 'cancelled' && 'line-through text-foreground-subtle', item.status !== 'cancelled' && 'text-foreground')}>
                  {item.title}
                </p>
                {item.note && (
                  <p className="mt-0.5 text-[11.5px] leading-[18px] text-foreground-subtle">{item.note}</p>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
