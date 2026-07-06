// Account auth service.
//
// Talks to the app's /api/account/* proxy, which bridges to the standalone
// account-service (the single identity authority). The desktop client is
// LOGIN-ONLY — registration happens on the account website. Access + refresh
// tokens live in localStorage. The global fetch wrapper attaches the access
// token to every /api/ call, transparently refreshes it on a 401, and reacts to
// a 403 "account_disabled" (ban) by notifying the auth store.

export interface AccountUser {
  id: string;
  username: string;
  email: string;
  role?: string;
}

export interface AccountConfig {
  account_required: boolean;
  login_enabled: boolean;
  website_url: string;
}

export interface LoginResult {
  access_token: string;
  refresh_token: string;
  expires_in: number;
  user: AccountUser;
}

export class AuthApiError extends Error {
  code: string;
  status: number;
  constructor(code: string, message: string, status: number) {
    super(message || code);
    this.code = code;
    this.status = status;
  }
}

const ACCESS_KEY = 'vonish.account.access';
const REFRESH_KEY = 'vonish.account.refresh';

export function getAccessToken(): string {
  return localStorage.getItem(ACCESS_KEY) || '';
}
export function getRefreshToken(): string {
  return localStorage.getItem(REFRESH_KEY) || '';
}
export function setTokens(access: string, refresh: string): void {
  if (access) localStorage.setItem(ACCESS_KEY, access);
  else localStorage.removeItem(ACCESS_KEY);
  if (refresh) localStorage.setItem(REFRESH_KEY, refresh);
  else localStorage.removeItem(REFRESH_KEY);
}
export function clearTokens(): void {
  localStorage.removeItem(ACCESS_KEY);
  localStorage.removeItem(REFRESH_KEY);
}

// ── Event bridge to the auth store (avoids a circular import) ──────────────────
export interface AuthEventHandlers {
  onUnauthorized: () => void;
  onBanned: () => void;
}
let handlers: AuthEventHandlers = { onUnauthorized: () => {}, onBanned: () => {} };
export function setAuthHandlers(next: AuthEventHandlers): void {
  handlers = next;
}

function urlValue(input: RequestInfo | URL): string {
  return typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
}

function isApiRequest(input: RequestInfo | URL): boolean {
  const value = urlValue(input);
  if (value.startsWith('/api/')) return true;
  try {
    const url = new URL(value, window.location.origin);
    return url.origin === window.location.origin && url.pathname.startsWith('/api/');
  } catch {
    return false;
  }
}

// These auth endpoints must never trigger the refresh-retry loop (a 401 from
// /refresh is terminal, not something to refresh again).
const AUTH_ENDPOINTS = [
  '/api/account/login',
  '/api/account/refresh',
  '/api/account/config',
  '/api/account/logout',
];
function isAuthEndpoint(input: RequestInfo | URL): boolean {
  const value = urlValue(input);
  let path = value;
  try {
    path = new URL(value, window.location.origin).pathname;
  } catch {
    /* keep raw value */
  }
  return AUTH_ENDPOINTS.some((e) => path.startsWith(e));
}

let originalFetch: typeof window.fetch | null = null;
let installed = false;
let refreshInFlight: Promise<boolean> | null = null;

function withBearer(init?: RequestInit): RequestInit | undefined {
  const token = getAccessToken();
  if (!token) return init;
  const headers = new Headers(init?.headers || {});
  headers.set('Authorization', `Bearer ${token}`);
  return { ...init, headers };
}

async function refreshTokens(): Promise<boolean> {
  const refresh = getRefreshToken();
  if (!refresh || !originalFetch) return false;
  if (refreshInFlight) return refreshInFlight;
  const run = (async () => {
    try {
      const res = await originalFetch!('/api/account/refresh', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: refresh }),
      });
      if (!res.ok) return false;
      const data = await res.json();
      if (!data?.access_token) return false;
      setTokens(data.access_token, data.refresh_token || refresh);
      return true;
    } catch {
      return false;
    }
  })();
  refreshInFlight = run;
  const ok = await run;
  refreshInFlight = null;
  return ok;
}

async function isBan(res: Response): Promise<boolean> {
  if (res.status !== 403) return false;
  try {
    const data = await res.clone().json();
    const code = data?.detail?.code ?? data?.code;
    return code === 'account_disabled';
  } catch {
    return false;
  }
}

export function installAuthenticatedFetch(): void {
  if (installed || typeof window === 'undefined') return;
  installed = true;
  originalFetch = window.fetch.bind(window);
  window.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    if (!isApiRequest(input)) return originalFetch!(input, init);
    const authEndpoint = isAuthEndpoint(input);
    let res = await originalFetch!(input, authEndpoint ? init : withBearer(init));

    if (!authEndpoint && (await isBan(res))) {
      clearTokens();
      handlers.onBanned();
      return res;
    }

    // Transparent refresh + single retry on an expired access token.
    if (res.status === 401 && !authEndpoint && getRefreshToken()) {
      const ok = await refreshTokens();
      if (ok) {
        res = await originalFetch!(input, withBearer(init));
        if (await isBan(res)) {
          clearTokens();
          handlers.onBanned();
        }
      } else {
        clearTokens();
        handlers.onUnauthorized();
      }
    }
    return res;
  }) as typeof window.fetch;
}

async function readError(res: Response): Promise<AuthApiError> {
  let code = 'account_error';
  let message = `HTTP ${res.status}`;
  try {
    const data = await res.json();
    const detail = data?.detail ?? data;
    if (detail && typeof detail === 'object') {
      code = detail.code || code;
      message = detail.message || message;
    } else if (typeof detail === 'string') {
      message = detail;
    }
  } catch {
    /* keep defaults */
  }
  return new AuthApiError(code, message, res.status);
}

export async function getAccountConfig(): Promise<AccountConfig> {
  const res = await fetch('/api/account/config');
  if (!res.ok) throw await readError(res);
  return res.json();
}

export async function login(identifier: string, password: string): Promise<LoginResult> {
  const res = await fetch('/api/account/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ identifier, password }),
  });
  if (!res.ok) throw await readError(res);
  const data: LoginResult = await res.json();
  setTokens(data.access_token, data.refresh_token);
  return data;
}

export async function getAccountMe(): Promise<AccountUser> {
  const res = await fetch('/api/account/me');
  if (!res.ok) throw await readError(res);
  return res.json();
}

export async function logout(): Promise<void> {
  const refresh = getRefreshToken();
  try {
    await fetch('/api/account/logout', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh_token: refresh }),
    });
  } catch {
    /* best effort — always clear locally */
  }
  clearTokens();
}
