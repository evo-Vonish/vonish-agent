interface EmberMarkProps {
  size?: number;
  className?: string;
}

/**
 * The Lamplit Desk ember — a small flame, the same motif as the thinking
 * ember dot. Original mark; deliberately NOT a starburst/asterisk.
 */
export function EmberMark({ size = 34, className }: EmberMarkProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      className={className}
      aria-hidden="true"
    >
      {/* outer flame — leans slightly right, tip curls */}
      <path
        d="M12.6 2.2c-.5 2.1-1.9 3.7-3.6 5.4C7.2 9.4 5.8 11.2 5.8 13.9c0 4 2.8 6.9 6.2 6.9s6.2-2.9 6.2-6.9c0-2.3-1.2-4-2.5-5.7-1.1-1.4-2.3-2.9-2.8-4.8-.1-.4-.2-.8-.3-1.2Z"
        fill="var(--v-accent)"
      />
      {/* inner core — brighter, off-center toward the lean */}
      <path
        d="M12.3 10.8c-.3 1-1 1.8-1.8 2.6-.7.8-1.3 1.6-1.3 2.8 0 1.9 1.3 3.2 2.9 3.2s2.9-1.3 2.9-3.2c0-1.1-.6-2-1.2-2.8-.6-.8-1.2-1.6-1.5-2.6Z"
        fill="#F0B96B"
      />
    </svg>
  );
}
