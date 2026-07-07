import { create } from 'zustand';
import {
  AuthApiError,
  clearTokens,
  getAccessToken,
  getAccountConfig,
  getAccountMe,
  login as apiLogin,
  logout as apiLogout,
  setAuthHandlers,
  type AccountUser,
} from '@/services/auth';
import { useChatStore } from './chatStore';
import { useWorkspaceStore } from './workspaceStore';

type AuthStatus = 'loading' | 'authenticated' | 'anonymous' | 'banned' | 'error';

/** Wipe all per-user in-memory state when the account changes. The chat store
 *  has no persistence, so switching accounts on the same tab would otherwise
 *  leave the previous user's conversations (and current-conversation id) in
 *  place — clicking one then 404s under owner-scoped loads. Called on logout,
 *  at the start of a login, and on a hard 401. */
function resetUserScopedStores(): void {
  try {
    useChatStore.getState().resetForAccountSwitch();
    void useWorkspaceStore.getState().loadWorkspace(null as unknown as string);
  } catch {
    // best-effort — never block auth transitions on a store reset
  }
}

interface AuthState {
  status: AuthStatus;
  accountRequired: boolean;
  websiteUrl: string;
  user: AccountUser | null;
  error: string;
  initialize: () => Promise<void>;
  login: (identifier: string, password: string) => Promise<boolean>;
  logout: () => Promise<void>;
}

let handlersRegistered = false;

export const useAuthStore = create<AuthState>((set) => ({
  status: 'loading',
  accountRequired: false,
  websiteUrl: '',
  user: null,
  error: '',

  initialize: async () => {
    // Wire the fetch interceptor's events into the store once. A 401 that can't
    // be refreshed drops to the login gate; a 403 ban flips to the banned screen.
    if (!handlersRegistered) {
      handlersRegistered = true;
      setAuthHandlers({
        onUnauthorized: () => {
          clearTokens();
          resetUserScopedStores();
          set({ status: 'anonymous', user: null });
        },
        onBanned: () => {
          clearTokens();
          resetUserScopedStores();
          set({ status: 'banned', user: null, error: '此账号已被封禁' });
        },
      });
    }

    set({ status: 'loading', error: '' });

    let cfg;
    try {
      cfg = await getAccountConfig();
    } catch {
      // Backend unreachable: show the login gate rather than hang forever.
      set({ status: 'anonymous', accountRequired: true, error: '无法连接服务，请确认后端已启动' });
      return;
    }

    set({ accountRequired: cfg.account_required, websiteUrl: cfg.website_url });

    // Login not required (local dev bypass): let the app in.
    if (!cfg.account_required) {
      set({ status: 'authenticated', user: null, error: '' });
      return;
    }

    if (!getAccessToken()) {
      set({ status: 'anonymous', user: null });
      return;
    }

    try {
      const user = await getAccountMe();
      set({ status: 'authenticated', user, error: '' });
    } catch (e) {
      if (e instanceof AuthApiError && e.code === 'account_disabled') {
        clearTokens();
        set({ status: 'banned', user: null, error: '此账号已被封禁' });
      } else {
        clearTokens();
        set({ status: 'anonymous', user: null });
      }
    }
  },

  login: async (identifier, password) => {
    set({ status: 'loading', error: '' });
    // Clear any prior account's in-memory chat/workspace state BEFORE the new
    // user's session lands, so a login-as-different-user never inherits it.
    resetUserScopedStores();
    try {
      const result = await apiLogin(identifier, password);
      set({ status: 'authenticated', user: result.user, error: '' });
      return true;
    } catch (e) {
      if (e instanceof AuthApiError && e.code === 'account_disabled') {
        set({ status: 'banned', user: null, error: '此账号已被封禁' });
        return false;
      }
      let msg = '登录失败';
      if (e instanceof AuthApiError) {
        if (e.code === 'locked') msg = '尝试过于频繁，账号已临时锁定，请稍后再试';
        else if (e.code === 'account_unreachable') msg = '无法连接账号服务，请稍后重试';
        else if (e.code === 'invalid_credentials') msg = '账号或密码错误';
        else msg = e.message || msg;
      }
      set({ status: 'anonymous', user: null, error: msg });
      return false;
    }
  },

  logout: async () => {
    await apiLogout();
    resetUserScopedStores();
    set({ status: 'anonymous', user: null, error: '' });
  },
}));
