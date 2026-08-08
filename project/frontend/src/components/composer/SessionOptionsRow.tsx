import { useState, useRef, useEffect } from 'react';
import { FolderOpen, ChevronDown, Check, Plus, FolderX } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useI18n } from '@/i18n';
import { useSessionDraftStore } from '@/stores/sessionDraftStore';
import { useChatStore } from '@/stores/chatStore';
import { listProjects } from '@/services/api';
import type { ProjectSummary } from '@/types';

const BG = 'var(--v-panel)';
const BORDER = '1px solid var(--v-border-strong)';
const SHADOW = '0 22px 50px rgba(0,0,0,0.6)';
const T1 = 'var(--v-text)';
const T2 = 'var(--v-text-muted)';
const TM = 'var(--v-text-faint)';
const HOVER = 'var(--v-accent-08)';
const ACTIVE = 'var(--v-accent-08)';
const DIV = 'var(--v-border)';
const BLUE = 'var(--v-accent)';

// ═══════════════════════════════════════════
//  Workspace Selector – only shown before conversation starts
// ═══════════════════════════════════════════
export function SessionOptionsRow() {
  const { t } = useI18n();
  const { workspaceId, setWorkspaceId } = useSessionDraftStore();
  const messages = useChatStore((s) => s.messages);
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [open, setOpen] = useState(false);
  const btnRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onMouse = (e: MouseEvent) => {
      if (panelRef.current && !panelRef.current.contains(e.target as Node) &&
          btnRef.current && !btnRef.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false); };
    document.addEventListener('mousedown', onMouse);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onMouse);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  useEffect(() => {
    void listProjects().then(setProjects).catch(() => setProjects([]));
  }, []);

  // Hide when conversation has started
  if (messages.length > 0) return null;

  const selected = projects.find((item) => item.id === workspaceId);
  const label = selected?.name ?? workspaceId ?? t('session.workspace.noProject');

  const addProject = async () => {
    const name = window.prompt(t('session.workspace.addProject'));
    const trimmed = name?.trim();
    if (!trimmed) return;
    const id = trimmed;
    setWorkspaceId(id);
    setProjects((items) => [{ id, name: trimmed, conversationCount: 0 }, ...items]);
    setOpen(false);
  };

  return (
    <div className="relative">
      <button
        ref={btnRef}
        onClick={() => setOpen((v) => !v)}
        className={cn(
          'flex h-10 items-center gap-1.5 rounded-lg border px-2.5 font-mono text-[11px] transition-colors sm:h-[30px]',
          open ? 'border-primary/40 text-foreground' : 'border-border text-foreground-muted hover:border-primary/40 hover:text-foreground',
        )}
      >
        <FolderOpen className="w-3.5 h-3.5 flex-shrink-0" />
        <span className="max-w-[120px] truncate">{label}</span>
        <ChevronDown className={cn('w-3 h-3 text-foreground-subtle transition-transform', open && 'rotate-180')} />
      </button>

      {open && (
        <div ref={panelRef}
          className="fixed inset-x-3 bottom-[calc(104px+env(safe-area-inset-bottom))] z-50 max-h-[55dvh] animate-in overflow-y-auto fade-in slide-in-from-bottom-1 duration-150 sm:absolute sm:inset-x-auto sm:bottom-full sm:left-0 sm:mb-1.5 sm:w-48"
          style={{ background: BG, border: BORDER, borderRadius: 12, boxShadow: SHADOW, padding: 6 }}
          onClick={(e) => e.stopPropagation()}
        >
          {/* search placeholder */}
          <div className="flex items-center gap-1.5 px-2 h-7 rounded-md mb-0.5 text-[11px]"
            style={{ background: 'rgba(255,255,255,0.04)', color: TM }}>
            <SearchSm className="w-3 h-3 flex-shrink-0" />
            {t('session.workspace.searchProjects')}
          </div>

          {projects.map((project) => {
            const active = workspaceId === project.id;
            return (
              <button key={project.id}
                onClick={() => { setWorkspaceId(project.id); setOpen(false); }}
                className="flex h-11 w-full cursor-pointer items-center gap-2.5 rounded-md px-3 text-left text-[13px] transition-colors sm:h-[36px]"
                style={{ color: active ? T1 : T2, background: active ? ACTIVE : 'transparent' }}
                onMouseEnter={(e) => { e.currentTarget.style.background = HOVER; e.currentTarget.style.color = T1; }}
                onMouseLeave={(e) => { e.currentTarget.style.background = active ? ACTIVE : 'transparent'; e.currentTarget.style.color = active ? T1 : T2; }}
              >
                <span className="flex-1 truncate">{project.name || project.id}</span>
                <span className="text-[10px]" style={{ color: TM }}>{project.conversationCount}</span>
                {active && <Check className="w-3.5 h-3.5 flex-shrink-0" style={{ color: BLUE }} />}
              </button>
            );
          })}

          <div className="mx-3 my-1 border-t" style={{ borderColor: DIV }} />

          <button
            onClick={() => { void addProject(); }}
            className="flex h-11 w-full cursor-pointer items-center gap-2.5 rounded-md px-3 text-[13px] transition-colors sm:h-[36px]"
            style={{ color: T2, background: 'transparent' }}
            onMouseEnter={(e) => { e.currentTarget.style.background = HOVER; e.currentTarget.style.color = T1; }}
            onMouseLeave={(e) => { e.currentTarget.style.background = 'transparent'; e.currentTarget.style.color = T2; }}
          >
            <Plus className="h-4 w-4 flex-shrink-0 text-foreground-subtle" />
            <span className="flex-1">{t('session.workspace.addProject')}</span>
          </button>

          <button
            onClick={() => { setWorkspaceId(null); setOpen(false); }}
            className="flex h-11 w-full cursor-pointer items-center gap-2.5 rounded-md px-3 text-[13px] transition-colors sm:h-[36px]"
            style={{ color: workspaceId === null ? T1 : T2, background: workspaceId === null ? ACTIVE : 'transparent' }}
            onMouseEnter={(e) => { e.currentTarget.style.background = HOVER; e.currentTarget.style.color = T1; }}
            onMouseLeave={(e) => { e.currentTarget.style.background = workspaceId === null ? ACTIVE : 'transparent'; e.currentTarget.style.color = workspaceId === null ? T1 : T2; }}
          >
            <FolderX className="h-4 w-4 flex-shrink-0 text-foreground-subtle" />
            <span className="flex-1">{t('session.workspace.noProject')}</span>
            {workspaceId === null && <Check className="w-3.5 h-3.5 flex-shrink-0" style={{ color: BLUE }} />}
          </button>
        </div>
      )}
    </div>
  );
}

function SearchSm({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="11" cy="11" r="8" /><path d="m21 21-4.3-4.3" />
    </svg>
  );
}
