// External account bridge. The browser stores no access or refresh tokens;
// authentication is represented by an opaque HttpOnly same-origin cookie.

export interface AccountUser {
  id: string;
  username: string;
  email: string;
  is_admin: boolean;
  home_path: '/' | '/admin';
}

export interface AccountConfig {
  account_required: boolean;
  login_enabled: boolean;
  website_url: string;
  registration_url: string;
  login_url: string;
  logout_url: string;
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

export interface AuthEventHandlers {
  onUnauthorized: () => void;
  onBanned: () => void;
}

let handlers: AuthEventHandlers = { onUnauthorized: () => {}, onBanned: () => {} };
let installed = false;
let originalFetch: typeof window.fetch | null = null;

export function setAuthHandlers(next: AuthEventHandlers): void {
  handlers = next;
}

function cookie(name: string): string {
  const prefix = `${encodeURIComponent(name)}=`;
  const hit = document.cookie.split(';').map((part) => part.trim()).find((part) => part.startsWith(prefix));
  return hit ? decodeURIComponent(hit.slice(prefix.length)) : '';
}

function isApiRequest(input: RequestInfo | URL): boolean {
  const raw = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
  try {
    const url = new URL(raw, window.location.origin);
    return url.origin === window.location.origin && url.pathname.startsWith('/api/');
  } catch {
    return raw.startsWith('/api/');
  }
}

function withCsrf(init?: RequestInit): RequestInit | undefined {
  const method = (init?.method || 'GET').toUpperCase();
  if (['GET', 'HEAD', 'OPTIONS'].includes(method)) return init;
  const value = cookie('vonish_csrf');
  if (!value) return init;
  const headers = new Headers(init?.headers || {});
  headers.set('X-CSRF-Token', value);
  return { ...init, headers };
}

async function isBan(response: Response): Promise<boolean> {
  if (response.status !== 403) return false;
  try {
    const body = await response.clone().json();
    return (body?.detail?.code ?? body?.code) === 'account_disabled';
  } catch {
    return false;
  }
}

export function installAuthenticatedFetch(): void {
  if (installed || typeof window === 'undefined') return;
  installed = true;
  originalFetch = window.fetch.bind(window);
  window.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const response = await originalFetch!(input, isApiRequest(input) ? withCsrf(init) : init);
    if (isApiRequest(input) && response.status === 401) handlers.onUnauthorized();
    if (isApiRequest(input) && (await isBan(response))) handlers.onBanned();
    return response;
  }) as typeof window.fetch;
}

async function readError(response: Response): Promise<AuthApiError> {
  let code = 'account_error';
  let message = `HTTP ${response.status}`;
  try {
    const body = await response.json();
    const detail = body?.detail ?? body;
    if (detail && typeof detail === 'object') {
      code = detail.code || code;
      message = detail.message || message;
    } else if (typeof detail === 'string') {
      message = detail;
    }
  } catch {
    // Keep the status-based fallback.
  }
  return new AuthApiError(code, message, response.status);
}

export async function getAccountConfig(): Promise<AccountConfig> {
  const response = await fetch('/api/account/config');
  if (!response.ok) throw await readError(response);
  return response.json();
}

export async function getAccountMe(): Promise<AccountUser> {
  const response = await fetch('/api/account/me');
  if (!response.ok) throw await readError(response);
  return response.json();
}

export function beginLogin(loginUrl: string): void {
  if (loginUrl) window.location.assign(loginUrl);
}

export async function logout(): Promise<string> {
  const response = await fetch('/api/account/logout', { method: 'POST' });
  if (!response.ok) return '';
  const body = await response.json();
  return String(body?.logout_url || '');
}
