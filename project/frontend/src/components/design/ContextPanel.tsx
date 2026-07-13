import { useDesignStore } from '@/stores/designStore';
import { CommentPanel } from './panels/CommentPanel';
import { TweaksPanel } from './panels/TweaksPanel';
import { EditPanel } from './panels/EditPanel';

/**
 * Renders the mode-dependent right-hand panel — the ONLY per-mode switch in
 * the workspace (the canvas itself never changes). Present mode has no panel
 * (returns null so the canvas goes full-bleed).
 */
export function ContextPanel() {
  const mode = useDesignStore((s) => s.activeDesignMode);
  if (mode === 'present') return null;
  if (mode === 'comment') return <CommentPanel />;
  if (mode === 'tweaks') return <TweaksPanel />;
  return <EditPanel />;
}
