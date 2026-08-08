import { useEffect, useRef, useState } from 'react';

interface SmoothStreamOptions {
  /** Aim to drain the current backlog within ~this many seconds (smaller = snappier). */
  tau?: number;
  /** Velocity easing time-constant in seconds (larger = smoother accel/decel). */
  smooth?: number;
  /** Max reveal speed, chars/sec (cap so a big paragraph dump doesn't flash in). */
  maxV?: number;
  /** Min reveal speed while backlog remains, chars/sec (so it never stalls with a tiny backlog). */
  minV?: number;
}

/**
 * Velocity-smoothed "catch-up" typewriter.
 *
 * The backend streams at an unpredictable rate (char-by-char, or whole paragraphs
 * at once, with variable latency). This hook decouples the *display* speed from
 * the *arrival* speed using a simple physics model:
 *
 *   remaining     = target.length - shown            // backlog waiting to be drawn
 *   targetVel     = clamp(remaining / tau, minV, maxV)   // want to drain backlog in ~tau s
 *   velocity     += (targetVel - velocity) * (1 - e^(-dt/smooth))   // ease toward it
 *   shown        += velocity * dt
 *
 * Behaviour that falls out of the math:
 *  - Source SLOWS  → backlog drains → targetVel → 0 → velocity eases down → gentle stop.
 *  - Source SPEEDS → backlog grows  → targetVel jumps up, but velocity only *eases*
 *    toward it, so the reveal accelerates smoothly to catch up (never snaps).
 *
 * Returns the substring to display plus `done` (reveal has caught up to `text`).
 */
export function useSmoothStream(text: string, active: boolean, opts: SmoothStreamOptions = {}) {
  const tau = opts.tau ?? 0.28;
  const smooth = opts.smooth ?? 0.18;
  const maxV = opts.maxV ?? 1200;
  const minV = opts.minV ?? 20;

  const textRef = useRef(text);
  textRef.current = text;

  const [shownLen, setShownLen] = useState(active ? 0 : text.length);
  const lenRef = useRef(shownLen);
  const velRef = useRef(0);
  const lastRef = useRef(0);

  useEffect(() => {
    if (!active) {
      // Not streaming: reveal everything immediately.
      lenRef.current = textRef.current.length;
      velRef.current = 0;
      setShownLen(textRef.current.length);
      return;
    }
    let raf = 0;
    lastRef.current = 0;
    const step = (now: number) => {
      const last = lastRef.current || now;
      let dt = (now - last) / 1000;
      lastRef.current = now;
      if (dt > 0.05) dt = 0.05; // clamp big gaps (tab was backgrounded) so it doesn't lurch

      const target = textRef.current.length;
      if (lenRef.current > target) lenRef.current = target; // text was replaced/shrank
      const remaining = target - lenRef.current;

      // Stop scheduling frames once the visible text has caught up. A new text
      // value restarts this effect, so idle streams no longer keep a permanent
      // requestAnimationFrame loop alive.
      if (remaining <= 0.5) {
        lenRef.current = target;
        velRef.current = 0;
        setShownLen(target);
        return;
      }

      const targetVel = Math.min(maxV, Math.max(minV, remaining / tau));
      velRef.current += (targetVel - velRef.current) * (1 - Math.exp(-dt / smooth));
      if (remaining > 0) lenRef.current = Math.min(target, lenRef.current + velRef.current * dt);

      const nextLen = Math.floor(lenRef.current);
      setShownLen((prev) => (prev === nextLen ? prev : nextLen));
      raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [active, text, tau, smooth, maxV, minV]);

  const full = textRef.current;
  const done = !active || shownLen >= full.length;
  const shown = done ? full : full.slice(0, shownLen);
  return { shown, done };
}
