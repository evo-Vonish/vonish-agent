export interface AuthUser {
  id: string;
  username: string;
  email: string;
  auth_required: boolean;
}

export interface LoginResponse {
  access_token: string;
  token_type: 'bearer';
  expires_in_minutes: number;
  user: AuthUser;
}

const AUTH_TOKEN_KEY = 'vonish.auth.token';
let installed = false;
let originalFetch: typeof window.fetch | null = null;

export function getAuthToken(): string {
  return localStorage.getItem(AUTH_TOKEN_KEY) || '';
}

export function setAuthToken(token: string): void {
  if (token) localStorage.setItem(AUTH_TOKEN_KEY, token);
  else localStorage.removeItem(AUTH_TOKEN_KEY);
}

export function clearAuthToken(): void {
  localStorage.removeItem(AUTH_TOKEN_KEY);
}

function isApiRequest(input: RequestInfo | URL): boolean {
  const value = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
  if (value.startsWith('/api/')) return true;
  try {
    const url = new URL(value, window.location.origin);
    return url.origin === window.location.origin && url.pathname.startsWith('/api/');
  } catch {
    return false;
  }
}

function withAuthHeaders(init?: RequestInit): RequestInit | undefined {
  const token = getAuthToken();
  if (!token) return init;
  const headers = new Headers(init?.headers || {});
  if (!headers.has('Authorization')) headers.set('Authorization', `Bearer ${token}`);
  return { ...init, headers };
}

export function installAuthenticatedFetch(): void {
  if (installed || typeof window === 'undefined') return;
  installed = true;
  originalFetch = window.fetch.bind(window);
  window.fetch = ((input: RequestInfo | URL, init?: RequestInit) => {
    const nextInit = isApiRequest(input) ? withAuthHeaders(init) : init;
    return originalFetch!(input, nextInit);
  }) as typeof window.fetch;
}

async function apiJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  if (!response.ok) {
    const detail = await response.text().catch(() => '');
    throw new Error(detail || `HTTP ${response.status}`);
  }
  return (await response.json()) as T;
}

export async function getAuthMe(): Promise<AuthUser> {
  return apiJson<AuthUser>('/api/auth/me');
}

export async function login(username: string, password: string): Promise<LoginResponse> {
  const body = JSON.stringify({ username, password });
  const result = await apiJson<LoginResponse>('/api/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body,
  });
  setAuthToken(result.access_token);
  return result;
}
