import { FormEvent, type ReactNode, useEffect, useState } from 'react';
import { useAuthStore } from '@/stores/authStore';
import { cn } from '@/lib/utils';

interface AuthGateProps {
  children: ReactNode;
}

export function AuthGate({ children }: AuthGateProps) {
  const { status, accountRequired, error, websiteUrl, initialize, login, logout } = useAuthStore();
  const [identifier, setIdentifier] = useState('');
  const [password, setPassword] = useState('');
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    void initialize();
  }, [initialize]);

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!identifier.trim() || !password || submitting) return;
    setSubmitting(true);
    await login(identifier.trim(), password);
    setSubmitting(false);
  };

  if (status === 'loading') {
    return (
      <div className="flex h-screen w-screen items-center justify-center bg-background text-foreground-muted">
        <div className="h-8 w-8 animate-spin rounded-full border border-border border-t-primary" />
      </div>
    );
  }

  // Banned: hard stop. The only way out is logging out (back to the gate).
  if (status === 'banned') {
    return (
      <div className="flex h-screen w-screen items-center justify-center bg-background px-6 text-foreground">
        <div className="w-full max-w-[380px] rounded-2xl border border-error/40 bg-surface/95 p-6 text-center shadow-[0_28px_70px_rgba(0,0,0,0.55)]">
          <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-full border border-error/30 bg-error/10 text-2xl text-error">
            ⛔
          </div>
          <div className="text-lg font-semibold text-foreground">账号已被封禁</div>
          <div className="mt-2 text-sm text-foreground-muted">
            此账号已被停用，无法登录使用。如有疑问，请前往官网账号中心处理或申诉。
          </div>
          <div className="mt-5 flex flex-col gap-2">
            {websiteUrl && (
              <a
                href={websiteUrl}
                target="_blank"
                rel="noreferrer"
                className="h-10 w-full rounded-lg border border-border px-3 text-sm font-medium leading-10 text-foreground transition-colors hover:border-primary/40 hover:text-primary"
              >
                前往官网账号中心
              </a>
            )}
            <button
              type="button"
              onClick={() => void logout()}
              className="h-10 w-full rounded-lg bg-primary px-3 text-sm font-semibold text-[#241708] transition-colors hover:bg-primary-hover"
            >
              退出登录
            </button>
          </div>
        </div>
      </div>
    );
  }

  if (accountRequired && status !== 'authenticated') {
    return (
      <div className="flex h-screen w-screen items-center justify-center bg-background px-6 text-foreground">
        <form
          onSubmit={onSubmit}
          className="w-full max-w-[360px] rounded-2xl border border-white/[0.12] bg-surface/95 p-5 shadow-[0_28px_70px_rgba(0,0,0,0.55)]"
        >
          <div className="mb-5 flex items-center gap-2.5">
            <span className="h-2.5 w-2.5 shrink-0 rotate-45 rounded-[2px] bg-primary" />
            <div>
              <div className="text-lg font-semibold text-foreground">VonishAgent</div>
              <div className="mt-0.5 text-sm text-foreground-muted">登录以继续</div>
            </div>
          </div>
          <label className="mb-3 block">
            <span className="mb-1 block text-xs text-foreground-subtle">账号 / 邮箱</span>
            <input
              value={identifier}
              onChange={(event) => setIdentifier(event.target.value)}
              className="h-10 w-full rounded-lg border border-white/[0.12] bg-white/[0.04] px-3 text-sm text-foreground outline-none transition-colors focus:border-primary/50"
              autoComplete="username"
            />
          </label>
          <label className="mb-4 block">
            <span className="mb-1 block text-xs text-foreground-subtle">密码</span>
            <input
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              className="h-10 w-full rounded-lg border border-white/[0.12] bg-white/[0.04] px-3 text-sm text-foreground outline-none transition-colors focus:border-primary/50"
              type="password"
              autoComplete="current-password"
            />
          </label>
          {error && (
            <div className="mb-3 rounded-lg border border-error/40 bg-error/10 px-3 py-2 text-xs text-error">
              {error}
            </div>
          )}
          <button
            className={cn(
              'h-10 w-full rounded-lg bg-primary px-3 text-sm font-semibold text-[#241708] transition-opacity hover:bg-primary-hover',
              (!identifier.trim() || !password || submitting) && 'opacity-50',
            )}
            disabled={!identifier.trim() || !password || submitting}
            type="submit"
          >
            {submitting ? '登录中…' : '登录'}
          </button>
          {websiteUrl && (
            <div className="mt-4 text-center text-xs text-foreground-subtle">
              还没有账号？
              <a
                href={websiteUrl}
                target="_blank"
                rel="noreferrer"
                className="ml-1 text-primary hover:underline"
              >
                前往官网注册
              </a>
            </div>
          )}
        </form>
      </div>
    );
  }

  return <>{children}</>;
}
