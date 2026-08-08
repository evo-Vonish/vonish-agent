import { useState } from 'react';
import { cn } from '@/lib/utils';
import { HelpCircle, ShieldAlert, Send, RefreshCw } from 'lucide-react';

export interface InteractionOption {
  id: string;
  label: string;
  description?: string;
}

export interface InteractionPayload {
  interaction_id: string;
  type: 'ask_user_question' | 'request_approval';
  title: string;
  description?: string;
  options: InteractionOption[];
  allow_custom_response?: boolean;
  risk_level?: 'low' | 'medium' | 'high';
  plan?: { id: string; title: string; description?: string; risk?: string }[];
}

interface InteractionCardProps {
  payload: InteractionPayload;
  conversationId: string;
  onRespond: (choice: string, message?: string) => void;
  resolved?: boolean;
  resolvedChoice?: string;
}

const RISK_COLORS: Record<string, string> = { low: 'bg-success/10 text-success border-success/20', medium: 'bg-primary/10 text-primary border-primary/20', high: 'bg-error/10 text-error border-error/20' };

export function InteractionCard({ payload, conversationId, onRespond, resolved, resolvedChoice }: InteractionCardProps) {
  const [customText, setCustomText] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const isApproval = payload.type === 'request_approval';

  const handleChoice = async (choiceId: string) => {
    if (choiceId === 'custom') {
      if (!customText.trim()) return;
      setSubmitting(true);
      await onRespond(choiceId, customText.trim());
      return;
    }
    setSubmitting(true);
    await onRespond(choiceId);
  };

  return (
    <div
      className={cn(
        'mb-2 overflow-hidden rounded-lg border bg-[#1C1D20]',
        isApproval ? 'border-primary/30' : 'border-white/[0.09]',
      )}
    >
      {/* Header */}
      <div className={cn('flex items-center gap-2.5 border-b border-white/[0.06] px-3.5 py-2.5', isApproval ? 'bg-primary/[0.06]' : 'bg-white/[0.02]')}>
        {isApproval ? <ShieldAlert className="h-4 w-4 shrink-0 text-primary" /> : <HelpCircle className="h-4 w-4 shrink-0 text-foreground-subtle" />}
        <div className="min-w-0 flex-1">
          <p className="truncate text-[13px] font-semibold leading-5 text-foreground">{payload.title}</p>
        </div>
        {payload.risk_level && (
          <span className={cn('inline-block shrink-0 rounded-md border px-1.5 py-0.5 text-[10.5px]', RISK_COLORS[payload.risk_level])}>
            risk:{payload.risk_level}
          </span>
        )}
      </div>

      {/* Description */}
      {payload.description && (
        <p className="border-b border-white/[0.07] px-3.5 py-2 text-[13px] leading-5 text-foreground-muted">{payload.description}</p>
      )}

      {/* Plan (approval only) */}
      {isApproval && payload.plan && payload.plan.length > 0 && (
        <div className="space-y-1 border-b border-white/[0.07] px-3.5 py-2">
          {payload.plan.map((step) => (
            <div key={step.id} className="flex items-start gap-2 text-[13px] leading-5">
              <span className="mt-0.5 text-primary">·</span>
              <div>
                <span className="text-foreground">{step.title}</span>
                {step.description && <span className="ml-1 text-foreground-subtle">{step.description}</span>}
                {step.risk && (
                  <span className={cn('ml-1.5 rounded px-1 py-0 text-[10.5px]', RISK_COLORS[step.risk])}>{step.risk}</span>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Options */}
      <div className="space-y-1.5 p-3">
        {payload.options.filter(o => o.id !== 'custom').map((opt) => (
          <button
            key={opt.id}
            onClick={() => handleChoice(opt.id)}
            disabled={resolved || submitting}
            className={cn(
              'min-h-9 w-full rounded-md border border-transparent px-3 py-2 text-left text-[13px] leading-5 transition-colors',
              resolved && resolvedChoice === opt.id
                ? 'border-primary/25 bg-primary/10 font-medium text-primary'
                : 'text-foreground-muted hover:bg-white/[0.04] hover:text-foreground',
              submitting && 'cursor-not-allowed opacity-50',
            )}
          >
            {opt.label}
            {opt.description && <span className="mt-0.5 block text-[11.5px] leading-[18px] text-foreground-subtle">{opt.description}</span>}
          </button>
        ))}

        {/* Custom response input */}
        {payload.allow_custom_response !== false && !resolved && (
          <div className="flex gap-2 pt-1">
            <input
              type="text"
              value={customText}
              onChange={(e) => setCustomText(e.target.value)}
              placeholder="自定义回复…"
              className="h-9 flex-1 rounded-md border border-white/[0.09] bg-black/20 px-3 text-[13px] text-foreground placeholder:text-foreground-subtle focus:border-primary/50 focus:outline-none"
              onKeyDown={(e) => { if (e.key === 'Enter' && customText.trim()) handleChoice('custom'); }}
            />
            <button
              onClick={() => handleChoice('custom')}
              disabled={!customText.trim() || submitting}
              className={cn(
                'flex h-9 w-9 items-center justify-center rounded-md text-[13px] font-medium transition-colors',
                customText.trim() && !submitting
                  ? 'bg-primary text-[#241708] hover:bg-primary-hover'
                  : 'cursor-not-allowed bg-white/5 text-foreground-subtle',
              )}
            >
              <Send className="h-3.5 w-3.5" />
            </button>
          </div>
        )}
      </div>

      {/* Resolved state */}
      {resolved && (
        <div className="flex min-h-9 items-center gap-2 border-t border-white/[0.07] bg-white/[0.02] px-3.5 py-2 text-[11.5px] text-foreground-subtle">
          <RefreshCw className="h-3 w-3" />
          等待 agent 响应…
        </div>
      )}
    </div>
  );
}
