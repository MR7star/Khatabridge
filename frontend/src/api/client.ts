export const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000').replace(/\/$/, '');
export class ApiError extends Error {
  constructor(public status: number, message: string, public retryAfter?: number) { super(message); this.name = 'ApiError'; }
}
export async function apiRequest<T>(path: string, options: { method?: string; body?: unknown; token?: string; onUnauthorized?: () => void } = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      method: options.method ?? 'GET',
      headers: { ...(options.body === undefined ? {} : { 'Content-Type': 'application/json' }), ...(options.token ? { Authorization: `Bearer ${options.token}` } : {}) },
      ...(options.body === undefined ? {} : { body: JSON.stringify(options.body) }),
    });
  } catch { throw new ApiError(0, 'Cannot reach the server. Check your connection and try again.'); }
  if (response.ok) return response.status === 204 ? undefined as T : await response.json() as T;
  if (response.status === 401) options.onUnauthorized?.();
  let payload: unknown;
  try { payload = await response.json(); } catch { payload = null; }
  const detail = (payload as { detail?: unknown } | null)?.detail;
  const message = Array.isArray(detail) ? detail.map((e) => typeof e === 'object' && e && 'msg' in e ? String((e as {msg:unknown}).msg) : '').filter(Boolean).join(' ') : typeof detail === 'string' ? detail : response.status >= 500 ? 'Something went wrong on the server. Please try again.' : `Request failed (${response.status}).`;
  const retry = Number(response.headers.get('Retry-After'));
  throw new ApiError(response.status, message, Number.isFinite(retry) && retry > 0 ? retry : undefined);
}
export type Credentials = { login_identifier: string; password: string };
export type LoginResult = { access_token: string; token_type: 'bearer'; expires_in: number };
export type RegistrationResult = { id: number; login_identifier: string };
export const register = (credentials: Credentials) => apiRequest<RegistrationResult>('/auth/register', { method: 'POST', body: credentials });
export const login = (credentials: Credentials) => apiRequest<LoginResult>('/auth/login', { method: 'POST', body: credentials });
