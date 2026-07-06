// AI service mode (Official gateway vs Custom API) — client API.
// Auth is injected globally by installAuthenticatedFetch (Bearer on /api/*).

export type AiServiceMode = 'official' | 'custom';

export interface AiSettings {
  mode: AiServiceMode;
  has_custom_config: boolean;
  official_available: boolean;
  official_gateway_base: string;
}

export interface OfficialStatus {
  service: string;
  status: string;
  daily_limit_tokens: number;
  daily_used_tokens: number;
  rate_limit_per_minute: number;
  daily_cost_limit_cents: number;
  daily_cost_used_cents: number;
  limits_mocked: boolean;
  source?: 'gateway' | 'mock';
  meter_backend?: string | null;
}

export interface OfficialToken {
  gateway_token: string;
  token_type: string;
  expires_in: number;
  gateway_base: string;
}

async function apiJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    const detail = await res.text().catch(() => '');
    throw new Error(detail || `HTTP ${res.status}`);
  }
  return (await res.json()) as T;
}

export function getAiSettings(): Promise<AiSettings> {
  return apiJson<AiSettings>('/api/ai-settings');
}

export function setAiMode(mode: AiServiceMode): Promise<{ mode: AiServiceMode }> {
  return apiJson<{ mode: AiServiceMode }>('/api/ai-settings/mode', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ mode }),
  });
}

export function getOfficialStatus(): Promise<OfficialStatus> {
  return apiJson<OfficialStatus>('/api/ai-official/status');
}

export function requestOfficialToken(): Promise<OfficialToken> {
  return apiJson<OfficialToken>('/api/ai-official/token', { method: 'POST' });
}
