/**
 * Ambient app-shell background: a faint drifting amber grid plus a soft
 * breathing glow in the upper-left, matching the design reference's
 * `.bgGrid` / `.bgGlow` treatment. Purely decorative — `aria-hidden`.
 */
export function DissonanceField() {
  return (
    <div className="dissonance-field" aria-hidden="true">
      <style>{`
        @keyframes vnDrift { 0% { background-position: 0 0; } 100% { background-position: 120px -120px; } }
        @keyframes vnBreathe { 0%, 100% { transform: scale(1); opacity: .65; } 50% { transform: scale(1.05); opacity: .95; } }
        @media (prefers-reduced-motion: reduce) {
          .dissonance-field * { animation: none !important; }
        }
      `}</style>
      <div
        className="pointer-events-none fixed z-0"
        style={{
          inset: '-140px',
          backgroundImage:
            'repeating-linear-gradient(0deg, rgba(235,230,220,0.032) 0 1px, transparent 1px 24px),' +
            'repeating-linear-gradient(90deg, rgba(235,230,220,0.032) 0 1px, transparent 1px 24px),' +
            'repeating-linear-gradient(0deg, rgba(235,230,220,0.05) 0 1px, transparent 1px 120px),' +
            'repeating-linear-gradient(90deg, rgba(235,230,220,0.05) 0 1px, transparent 1px 120px)',
          animation: 'vnDrift 18s linear infinite',
        }}
      />
      <div
        className="pointer-events-none fixed z-0 rounded-full"
        style={{
          left: '-300px',
          top: '-420px',
          width: 1200,
          height: 940,
          background: 'radial-gradient(closest-side, var(--v-accent-08), transparent 72%)',
          animation: 'vnBreathe 6s ease-in-out infinite',
        }}
      />
      <div className="dissonance-scan" />
    </div>
  );
}
