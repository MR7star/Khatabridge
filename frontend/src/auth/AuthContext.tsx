import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { ApiError, apiRequest, type LoginResult } from '../api/client';
type AuthValue = { token: string | null; expiresAt: number | null; authenticated: boolean; loginWith: (result: LoginResult) => void; logout: () => void; handleUnauthorized: () => void };
const Context = createContext<AuthValue | null>(null);
export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<{ token: string; expiresAt: number } | null>(null);
  const logout = useCallback(() => setSession(null), []);
  const loginWith = useCallback((result: LoginResult) => {
    if (result.token_type.toLowerCase() !== 'bearer' || !Number.isFinite(result.expires_in) || result.expires_in <= 0) throw new ApiError(500, 'The server returned an invalid login response.');
    setSession({ token: result.access_token, expiresAt: Date.now() + result.expires_in * 1000 });
  }, []);
  useEffect(() => {
    if (!session) return;
    const timeout = window.setTimeout(logout, Math.max(0, session.expiresAt - Date.now()));
    return () => window.clearTimeout(timeout);
  }, [session, logout]);
  const value = useMemo(() => ({ token: session?.token ?? null, expiresAt: session?.expiresAt ?? null, authenticated: Boolean(session && session.expiresAt > Date.now()), loginWith, logout, handleUnauthorized: logout }), [session, loginWith, logout]);
  return <Context.Provider value={value}>{children}</Context.Provider>;
}
export function useAuth() { const value = useContext(Context); if (!value) throw new Error('useAuth must be used inside AuthProvider'); return value; }
/** Protected calls clear the in-memory session on 401. Public auth calls bypass this hook. */
export function useProtectedApi() {
  const { token, handleUnauthorized } = useAuth();
  return async function protectedRequest<T>(path: string, options: { method?: string; body?: unknown } = {}) {
    if (!token) throw new ApiError(401, 'Sign in to continue.');
    return apiRequest<T>(path, { ...options, token, onUnauthorized: handleUnauthorized });
  };
}
