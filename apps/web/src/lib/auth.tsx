import { createContext, useCallback, useContext, useMemo, useRef, useState, type ReactNode } from "react";
import { ApiError, apiFetch } from "./api";

export type User = { user_id: string; email: string; display_name: string; role: string; seller_id: string | null };
type TokenResponse = { access_token: string; expires_in: number };

type AuthState = {
  user: User | null;
  token: string | null;
  /** False until the one attempt to restore a session from the refresh cookie has finished. */
  settled: boolean;
  /** Tries once to restore a session. Only the login and workspace pages call it, so public pages never ask. */
  restore: () => void;
  login: (email: string, password: string) => Promise<User>;
  logout: () => Promise<void>;
};

const AuthContext = createContext<AuthState | null>(null);
const CSRF = { "X-CSRF-Protection": "1" };

/**
 * The access token lives in memory only (never in storage). The refresh token is an httpOnly
 * cookie set by the API, which is how a reload restores the session.
 */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(null);
  const [user, setUser] = useState<User | null>(null);
  const [settled, setSettled] = useState(false);
  const attempted = useRef(false);

  const loadUser = useCallback(async (access: string) => {
    const me = await apiFetch<User>("/api/v1/auth/me", {}, access);
    setToken(access);
    setUser(me);
    return me;
  }, []);

  const restore = useCallback(() => {
    if (attempted.current) return;
    attempted.current = true;
    (async () => {
      try {
        const refreshed = await apiFetch<TokenResponse>("/api/v1/auth/refresh", { method: "POST", headers: CSRF });
        await loadUser(refreshed.access_token);
      } catch {
        /* no session to restore */
      } finally {
        setSettled(true);
      }
    })();
  }, [loadUser]);

  const login = useCallback(
    async (email: string, password: string) => {
      const result = await apiFetch<TokenResponse>("/api/v1/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      const me = await loadUser(result.access_token);
      attempted.current = true;
      setSettled(true);
      return me;
    },
    [loadUser],
  );

  const logout = useCallback(async () => {
    try {
      await apiFetch<void>("/api/v1/auth/logout", { method: "POST", headers: CSRF }, token);
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
    } finally {
      setToken(null);
      setUser(null);
    }
  }, [token]);

  const value = useMemo(() => ({ user, token, settled, restore, login, logout }), [user, token, settled, restore, login, logout]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
