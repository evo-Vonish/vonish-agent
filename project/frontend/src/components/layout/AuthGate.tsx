import { FormEvent, type ReactNode, useEffect, useState } from 'react';
import { useAuthStore } from '@/stores/authStore';
import { cn } from '@/lib/utils';

interface AuthGateProps {
  children: ReactNode;
}

export function AuthGate({ children }: AuthGateProps) {
  const { status, authRequired, error, initialize, login } = useAuthStore();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');

  useEffect(() => {
    void initialize();
  }, [initialize]);

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!username.trim() || !password) return;
    await login(username.trim(), password);
  };

  if (status === 'loading') {
    return (
      <div className="flex h-screen w-screen items-center justify-center bg-background text-muted-foreground">
        <div className="h-8 w-8 animate-spin rounded-full border border-border border-t-primary" />
      </div>
    );
  }

  if (authRequired && status !== 'authenticated') {
    return (
      <div className="flex h-screen w-screen items-center justify-center bg-background px-6 text-foreground">
        <form
          onSubmit={onSubmit}
          className="w-full max-w-[360px] rounded-lg border border-border bg-card/92 p-5 shadow-2xl shadow-black/30"
        >
          <div className="mb-5">
            <div className="text-lg font-semibold text-foreground">VonishAgent</div>
            <div className="mt-1 text-sm text-muted-foreground">登录到私有部署实例</div>
          </div>
          <label className="mb-3 block">
            <span className="mb-1 block text-xs text-muted-foreground">账号</span>
            <input
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              className="h-10 w-full rounded-md border border-border bg-background px-3 text-sm outline-none focus:border-primary"
              autoComplete="username"
            />
          </label>
          <label className="mb-4 block">
            <span className="mb-1 block text-xs text-muted-foreground">密码</span>
            <input
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              className="h-10 w-full rounded-md border border-border bg-background px-3 text-sm outline-none focus:border-primary"
              type="password"
              autoComplete="current-password"
            />
          </label>
          {error && <div className="mb-3 rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">{error}</div>}
          <button
            className={cn(
              'h-10 w-full rounded-md bg-primary px-3 text-sm font-medium text-primary-foreground transition-opacity',
              (!username.trim() || !password) && 'opacity-50',
            )}
            disabled={!username.trim() || !password}
            type="submit"
          >
            登录
          </button>
        </form>
      </div>
    );
  }

  return <>{children}</>;
}
