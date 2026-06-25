import { create } from 'zustand';
import {
  clearAuthToken,
  getAuthMe,
  getAuthToken,
  login as apiLogin,
  type AuthUser,
} from '@/services/auth';

type AuthStatus = 'loading' | 'authenticated' | 'anonymous' | 'error';

interface AuthState {
  status: AuthStatus;
  authRequired: boolean;
  user: AuthUser | null;
  error: string;
  initialize: () => Promise<void>;
  login: (username: string, password: string) => Promise<boolean>;
  logout: () => void;
}

export const useAuthStore = create<AuthState>((set) => ({
  status: 'loading',
  authRequired: false,
  user: null,
  error: '',

  initialize: async () => {
    set({ status: 'loading', error: '' });
    try {
      const user = await getAuthMe();
      set({
        status: 'authenticated',
        authRequired: user.auth_required,
        user,
        error: '',
      });
    } catch (error) {
      const hasToken = Boolean(getAuthToken());
      if (hasToken) clearAuthToken();
      set({
        status: 'anonymous',
        authRequired: true,
        user: null,
        error: error instanceof Error ? error.message : 'Authentication required',
      });
    }
  },

  login: async (username, password) => {
    set({ status: 'loading', error: '' });
    try {
      const result = await apiLogin(username, password);
      set({
        status: 'authenticated',
        authRequired: true,
        user: result.user,
        error: '',
      });
      return true;
    } catch (error) {
      set({
        status: 'anonymous',
        authRequired: true,
        user: null,
        error: error instanceof Error ? error.message : 'Login failed',
      });
      return false;
    }
  },

  logout: () => {
    clearAuthToken();
    set({ status: 'anonymous', authRequired: true, user: null, error: '' });
  },
}));
