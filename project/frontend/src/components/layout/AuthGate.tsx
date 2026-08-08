import { type ReactNode, useEffect } from 'react';
import { useAuthStore } from '@/stores/authStore';

interface AuthGateProps {
  children: ReactNode;
}

export function AuthGate({ children }: AuthGateProps) {
  const {
    status,
    accountRequired,
    loginEnabled,
    error,
    websiteUrl,
    registrationUrl,
    initialize,
    login,
    logout,
  } = useAuthStore();

  useEffect(() => {
    void initialize();
  }, [initialize]);

  if (status === 'loading') {
    return (
      <div className="flex h-screen w-screen items-center justify-center bg-background text-foreground-muted">
        <div className="h-8 w-8 animate-spin rounded-full border border-border border-t-primary" />
      </div>
    );
  }

  if (status === 'banned') {
    return (
      <div className="flex h-screen w-screen items-center justify-center bg-background px-6 text-foreground">
        <div className="w-full max-w-[380px] rounded-2xl border border-error/40 bg-surface/95 p-6 text-center">
          <div className="text-lg font-semibold">账号已被停用</div>
          <div className="mt-2 text-sm text-foreground-muted">请前往账号中心处理或申诉。</div>
          {websiteUrl && <a className="mt-5 block text-sm text-primary" href={websiteUrl}>前往账号中心</a>}
          <button className="mt-3 h-10 w-full rounded-lg bg-primary text-sm font-semibold text-[#241708]" onClick={() => void logout()}>
            退出登录
          </button>
        </div>
      </div>
    );
  }

  if (accountRequired && status !== 'authenticated') {
    return (
      <div className="flex h-screen w-screen items-center justify-center bg-background px-6 text-foreground">
        <div className="w-full max-w-[360px] rounded-2xl border border-white/[0.12] bg-surface/95 p-5 text-center">
          <div className="text-lg font-semibold">VonishAgent</div>
          <div className="mt-1 text-sm text-foreground-muted">使用统一账号登录以继续</div>
          {error && <div className="mt-4 rounded-lg border border-error/40 bg-error/10 px-3 py-2 text-xs text-error">{error}</div>}
          <button
            type="button"
            disabled={!loginEnabled}
            onClick={login}
            className="mt-5 h-10 w-full rounded-lg bg-primary px-3 text-sm font-semibold text-[#241708] disabled:opacity-50"
          >
            前往统一登录
          </button>
          {registrationUrl && <a className="mt-4 block text-xs text-primary" href={registrationUrl}>注册账号</a>}
        </div>
      </div>
    );
  }

  return <>{children}</>;
}
