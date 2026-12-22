import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { API_BASE, ApiError, apiFetch } from "./api";

export type User = {
  user_id: string;
  email: string;
  display_name: string;
  role: string;
  seller_id: string | null;
  permissions?: string[];
};
type TokenResponse = { access_token: string; expires_in: number };

export type AuthedFetch = <T>(path: string, init?: RequestInit) => Promise<T>;

type AuthState = {
  user: User | null;
  token: string | null;
  /** False until the one attempt to restore a session from the refresh cookie has finished. */
  settled: boolean;
  /** True when a signed-in session ended without the user asking (refresh cookie expired or revoked). */
  sessionEnded: boolean;
  /** Tries once to restore a session. Only the login and workspace pages call it, so public pages never ask. */
  restore: () => void;
  login: (email: string, password: string) => Promise<User>;
  logout: () => Promise<void>;
  /** Fetches with the access token. A 401 triggers one silent refresh and one retry. */
  api: AuthedFetch;
  /** Like `api` but returns the raw Response, for streams. A 401 refreshes once and retries. */
  raw: (path: string, init?: RequestInit) => Promise<Response>;
  /** Asks for a new access token now (the idle dialog uses it). Resolves false when the session is gone. */
  refreshNow: () => Promise<boolean>;
  can: (permission: string) => boolean;
  /** Updates the shown profile after the server accepted a change (display name). */
  updateUser: (patch: Partial<User>) => void;
};

const AuthContext = createContext<AuthState | null>(null);
const CSRF = { "X-CSRF-Protection": "1" };
/** The access token is renewed this long before it expires. */
const RENEW_MARGIN_MS = 60_000;

/**
 * The access token lives in memory only (never in storage). The refresh token is an httpOnly
 * cookie set by the API, which is how a reload restores the session. A timer renews the access
 * token before it expires, and a request that still gets a 401 refreshes once and retries.
 */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(null);
  const [user, setUser] = useState<User | null>(null);
  const [settled, setSettled] = useState(false);
  const [sessionEnded, setSessionEnded] = useState(false);
  const attempted = useRef(false);
  const tokenRef = useRef<string | null>(null);
  const inflight = useRef<Promise<boolean> | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const refreshRef = useRef<() => Promise<boolean>>(async () => false);

  const clear = useCallback(() => {
    clearTimeout(timer.current);
    tokenRef.current = null;
    setToken(null);
    setUser(null);
  }, []);

  const schedule = useCallback((expiresInSeconds: number) => {
    clearTimeout(timer.current);
    const delay = Math.max(5_000, expiresInSeconds * 1000 - RENEW_MARGIN_MS);
    timer.current = setTimeout(() => void refreshRef.current(), delay);
  }, []);

  const accept = useCallback(
    (result: TokenResponse) => {
      tokenRef.current = result.access_token;
      setToken(result.access_token);
      schedule(result.expires_in);
    },
    [schedule],
  );

  const loadUser = useCallback(
    async (result: TokenResponse) => {
      const me = await apiFetch<User>("/api/v1/auth/me", {}, result.access_token);
      accept(result);
      setUser(me);
      setSessionEnded(false);
      return me;
    },
    [accept],
  );

  /** One refresh at a time: concurrent callers share the same request. */
  const refreshNow = useCallback((): Promise<boolean> => {
    if (inflight.current) return inflight.current;
    const run = (async () => {
      try {
        const refreshed = await apiFetch<TokenResponse>("/api/v1/auth/refresh", { method: "POST", headers: CSRF });
        accept(refreshed);
        return true;
      } catch (error) {
        // Only a refusal ends the session. A network error leaves it and the timer to try again.
        if (error instanceof ApiError && error.status !== 0) {
          clear();
          setSessionEnded(true);
          return false;
        }
        schedule(120);
        return false;
      } finally {
        inflight.current = null;
      }
    })();
    inflight.current = run;
    return run;
  }, [accept, clear, schedule]);
  refreshRef.current = refreshNow;

  const restore = useCallback(() => {
    if (attempted.current) return;
    attempted.current = true;
    (async () => {
      try {
        const refreshed = await apiFetch<TokenResponse>("/api/v1/auth/refresh", { method: "POST", headers: CSRF });
        await loadUser(refreshed);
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
      const me = await loadUser(result);
      attempted.current = true;
      setSettled(true);
      return me;
    },
    [loadUser],
  );

  const logout = useCallback(async () => {
    try {
      await apiFetch<void>("/api/v1/auth/logout", { method: "POST", headers: CSRF }, tokenRef.current);
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
    } finally {
      setSessionEnded(false);
      clear();
    }
  }, [clear]);

  const api = useCallback<AuthedFetch>(
    async (path, init) => {
      try {
        return await apiFetch(path, init, tokenRef.current);
      } catch (error) {
        if (!(error instanceof ApiError) || error.status !== 401 || !tokenRef.current) throw error;
        if (!(await refreshNow())) throw error;
        return apiFetch(path, init, tokenRef.current);
      }
    },
    [refreshNow],
  );

  const raw = useCallback(
    async (path: string, init: RequestInit = {}) => {
      const send = () => {
        const headers = new Headers(init.headers);
        if (tokenRef.current) headers.set("Authorization", `Bearer ${tokenRef.current}`);
        return fetch(`${API_BASE}${path}`, { ...init, headers, credentials: "include" });
      };
      const first = await send();
      if (first.status !== 401 || !tokenRef.current) return first;
      return (await refreshNow()) ? send() : first;
    },
    [refreshNow],
  );

  useEffect(() => () => clearTimeout(timer.current), []);

  const updateUser = useCallback((patch: Partial<User>) => setUser((u) => (u ? { ...u, ...patch } : u)), []);

  const can = useCallback((permission: string) => !!user?.permissions?.includes(permission), [user]);

  const value = useMemo(
    () => ({ user, token, settled, sessionEnded, restore, login, logout, api, raw, refreshNow, can, updateUser }),
    [user, token, settled, sessionEnded, restore, login, logout, api, raw, refreshNow, can, updateUser],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
