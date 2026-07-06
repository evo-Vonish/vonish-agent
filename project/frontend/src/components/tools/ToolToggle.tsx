import { cn } from '@/lib/utils';

interface ToolToggleProps {
  enabled: boolean;
  onToggle: () => void;
  disabled?: boolean;
}

export function ToolToggle({ enabled, onToggle, disabled = false }: ToolToggleProps) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={enabled}
      disabled={disabled}
      onClick={onToggle}
      className={cn(
        'relative inline-flex h-[17px] w-8 shrink-0 items-center rounded-full transition-colors duration-150 ease-in-out focus:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2 focus-visible:ring-offset-background',
        enabled ? 'bg-primary/85' : 'bg-white/[0.12]',
        disabled && 'cursor-not-allowed opacity-40'
      )}
    >
      <span
        className={cn(
          'inline-block h-[13px] w-[13px] rounded-full border-[1.5px] bg-[var(--v-bg)] transition-all duration-150 ease-in-out',
          enabled ? 'translate-x-[16px] border-transparent' : 'translate-x-[2px] border-white/50'
        )}
      />
    </button>
  );
}
