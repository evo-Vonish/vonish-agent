import { useEffect, useRef, useState } from 'react';
import { ChevronDown, ExternalLink, LogOut } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useAuthStore } from '@/stores/authStore';

/**
 * Account row pinned at the sidebar bottom: amber gem avatar + username + chevron.
 * The chevron opens a small popover with the account-website link and logout.
 * Renders nothing when account login is not required (local dev bypass).
 */
export function AccountMenu() {
  const user = useAuthStore((s) => s.user);
  const accountRequired = useAuthStore((s) => s.accountRequired);
  const websiteUrl = useAuthStore((s) => s.websiteUrl);
  const logout = useAuthStore((s) => s.logout);
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', onPointerDown);
    return () => document.removeEventListener('mousedown', onPointerDown);
  }, [open]);

  if (!accountRequired) return null;

  const username = user?.username || '已登录';

  return (
    <div ref={rootRef} className="relative">
      {open && (
        <div className="anim-pop absolute bottom-full left-0 z-40 mb-1.5 w-[236px] origin-bottom-left overflow-hidden rounded-xl border border-white/[0.14] bg-surface py-1.5 shadow-[0_22px_50px_rgba(0,0,0,0.55)]">
          <div className="flex items-center gap-2.5 border-b border-white/[0.08] px-3 pb-3 pt-1">
            <span className="grid h-8 w-8 shrink-0 place-items-center rounded-[9px] border border-primary/35 bg-primary/10">
              <span className="h-2.5 w-2.5 rotate-45 rounded-[2px] bg-primary" />
            </span>
            <div className="min-w-0">
              <div className="truncate text-[12.5px] text-foreground">{username}</div>
              <div className="truncate font-mono text-[9.5px] text-foreground-subtle">账号已登录</div>
            </div>
          </div>
          <div className="py-1">
            {websiteUrl && (
              <a
                href={websiteUrl}
                target="_blank"
                rel="noreferrer"
                onClick={() => setOpen(false)}
                className="flex items-center gap-2.5 px-3 py-2 text-[12.5px] text-foreground-muted transition-colors hover:bg-primary/[0.08] hover:text-foreground"
              >
                <ExternalLink className="h-3.5 w-3.5 shrink-0 text-foreground-subtle" />
                官网 · 账号中心
              </a>
            )}
          </div>
          <div className="border-t border-white/[0.08] py-1">
            <button
              type="button"
              onClick={() => {
                setOpen(false);
                void logout();
              }}
              className="flex w-full items-center gap-2.5 px-3 py-2 text-left text-[12.5px] text-error transition-colors hover:bg-error/[0.08]"
            >
              <LogOut className="h-3.5 w-3.5 shrink-0" />
              退出账号
            </button>
          </div>
        </div>
      )}
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        className={cn(
          'flex h-10 w-full items-center gap-2.5 rounded-lg px-2 text-left transition-colors hover:bg-white/[0.055]',
          open && 'bg-white/[0.055]',
        )}
      >
        <span className="grid h-6 w-6 shrink-0 place-items-center rounded-[7px] border border-primary/35 bg-primary/10">
          <span className="h-2 w-2 rotate-45 rounded-[1px] bg-primary" />
        </span>
        <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-foreground">{username}</span>
        <ChevronDown
          className={cn('h-3.5 w-3.5 shrink-0 text-foreground-subtle transition-transform', open && 'rotate-180')}
        />
      </button>
    </div>
  );
}
