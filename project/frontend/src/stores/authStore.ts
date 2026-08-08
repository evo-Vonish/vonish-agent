import { create } from 'zustand';
import {
  AuthApiError,
  beginLogin,
  getAccountConfig,
  getAccountMe,
  logout as apiLogout,
  setAuthHandlers,
  type AccountUser,
} from '@/services/auth';
import { useChatStore } from './chatStore';
import { useWorkspaceStore } from './workspaceStore';

type AuthStatus = 'loading' | 'authenticated' | 'anonymous' | 'banned' | 'error';

function resetUserScopedStores(): void {
  try {
    useChatStore.getState().resetForAccountSwitch();
    void useWorkspaceStore.getState().loadWorkspace(null as unknown as string);
  } catch {
    // Best effort during an account transition.
  }
}

interface AuthState {
  status: AuthStatus;
  accountRequired: boolean;
  loginEnabled: boolean;
  loginUrl: string;
  websiteUrl: string;
  registrationUrl: string;
  user: AccountUser | null;
  error: string;
  initialize: () => Promise<void>;
  login: () => void;
  logout: () => Promise<void>;
}

let handlersRegistered = false;

export const useAuthStore = create<AuthState>((set, get) => ({
  status: 'loading',
  accountRequired: false,
  loginEnabled: false,
  loginUrl: '',
  websiteUrl: '',
  registrationUrl: '',
  user: null,
  error: '',

  initialize: async () => {
    if (!handlersRegistered) {
      handlersRegistered = true;
      setAuthHandlers({
        onUnauthorized: () => {
          resetUserScopedStores();
          set({ status: 'anonymous', user: null });
        },
        onBanned: () => {
          resetUserScopedStores();
          set({ status: 'banned', user: null, error: '此账号已被停用' });
        },
      });
    }
    set({ status: 'loading', error: '' });
    let config;
    try {
      config = await getAccountConfig();
    } catch {
      set({ status: 'error', accountRequired: true, error: '无法连接后端服务' });
      return;
    }
    set({
      accountRequired: config.account_required,
      loginEnabled: config.login_enabled,
      loginUrl: config.login_url,
      websiteUrl: config.website_url,
      registrationUrl: config.registration_url,
    });
    if (!config.account_required) {
      set({ status: 'authenticated', user: null, error: '' });
      return;
    }
    if (!config.login_enabled) {
      set({ status: 'error', user: null, error: '外部身份提供方尚未配置' });
      return;
    }
    try {
      const user = await getAccountMe();
      set({ status: 'authenticated', user, error: '' });
    } catch (error) {
      if (error instanceof AuthApiError && error.code === 'account_disabled') {
        set({ status: 'banned', user: null, error: '此账号已被停用' });
      } else {
        set({ status: 'anonymous', user: null });
      }
    }
  },

  login: () => {
    resetUserScopedStores();
    beginLogin(get().loginUrl);
  },

  logout: async () => {
    const logoutUrl = await apiLogout().catch(() => '');
    resetUserScopedStores();
    set({ status: 'anonymous', user: null, error: '' });
    if (logoutUrl) window.location.assign(logoutUrl);
  },
}));
