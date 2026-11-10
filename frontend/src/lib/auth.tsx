import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, onUnauthorized, tokenStore } from "./api";

interface Auth {
  authed: boolean;
  /** Username + password. */
  login: (username: string, password: string) => Promise<void>;
  /** The shared API token instead of an account. */
  loginWithToken: (token: string) => Promise<void>;
  /** First run: create the first admin (needs the API token), then sign in as it. */
  setup: (username: string, password: string, apiToken: string) => Promise<void>;
  logout: () => void;
  /** Single sign-on: trade a BPM Tagger browser session for one here. At most once per page load;
   *  resolves false (never throws) when it did not sign in. */
  trySso: () => Promise<boolean>;
}

// BPM Tagger issues the token at the origin root, outside this app's base path, so this one call
// is a plain fetch with its cookies, not `api()` (which prefixes the base and sends our bearer).
const SSO_TOKEN_URL = "/api/ecosystem/token?aud=music-grabber";

const Ctx = createContext<Auth | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const [authed, setAuthed] = useState(() => tokenStore.get() !== "");

  const drop = useCallback(() => {
    tokenStore.clear();
    qc.clear();                      // nothing of the last user's data may linger for the next
    setAuthed(false);
  }, [qc]);

  const logout = useCallback(() => {
    // Revoke the session server-side too (best effort: we're leaving either way).
    if (tokenStore.get()) api("POST", "/api/auth/logout", {}).catch(() => undefined);
    drop();
  }, [drop]);

  // A 401 anywhere (session expired or revoked, token rotated) returns to the login.
  useEffect(() => onUnauthorized(drop), [drop]);

  const enter = useCallback((token: string) => { tokenStore.set(token); setAuthed(true); }, []);
  const login = useCallback(async (username: string, password: string) => {
    const r = await api<{ token: string }>("POST", "/api/auth/login", { username: username.trim(), password }, "");
    enter(r.token);
  }, [enter]);
  const loginWithToken = useCallback(async (token: string) => {
    await api("GET", "/api/status", undefined, token.trim()); // throws ApiError on a bad token
    enter(token.trim());
  }, [enter]);
  const setup = useCallback(async (username: string, password: string, apiToken: string) => {
    const r = await api<{ token: string }>("POST", "/api/auth/setup", { username: username.trim(), password, api_token: apiToken.trim() }, "");
    enter(r.token);
  }, [enter]);

  const ssoTried = useRef(false);
  const trySso = useCallback(async () => {
    if (ssoTried.current) return false;      // never loop: a failed or expired SSO leaves the login page up
    ssoTried.current = true;
    try {
      const resp = await fetch(SSO_TOKEN_URL, { credentials: "same-origin" });
      if (!resp.ok) return false;
      const data = (await resp.json()) as { token?: unknown };
      if (typeof data.token !== "string" || !data.token) return false;
      const r = await api<{ token: string }>("POST", "/api/auth/sso", { token: data.token }, "");
      enter(r.token);
      return true;
    } catch {
      return false;                          // not signed in over there, or not allowed: the normal login
    }
  }, [enter]);

  const value = useMemo(() => ({ authed, login, loginWithToken, setup, logout, trySso }), [authed, login, loginWithToken, setup, logout, trySso]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth(): Auth {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth outside AuthProvider");
  return v;
}
