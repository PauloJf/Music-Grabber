import { useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Banner } from "../components/ui";
import { ApiError, api, errorText } from "../lib/api";
import { useAuth } from "../lib/auth";

type Mode = "account" | "token";

export default function Login() {
  const { login, loginWithToken, setup } = useAuth();
  // Unauthenticated: this endpoint is open and only says whether the first admin is still to be made.
  const state = useQuery({ queryKey: ["auth-state"], queryFn: () => api<{ needs_setup: boolean }>("GET", "/api/auth/state", undefined, ""), retry: false });
  const needsSetup = state.data?.needs_setup === true;
  const [mode, setMode] = useState<Mode>("account");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  // The password was right and the account asks for a code as well: both are kept (in memory only) to send with it.
  const [first, setFirst] = useState<{ username: string; password: string } | null>(null);
  const [recovery, setRecovery] = useState(false);

  // The fields are the browser's own (not React state): what a password manager typed in is what is sent, whether or not
  // it told the page. The names, ids and autocomplete words are what Bitwarden and the others look for.
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault(); setError("");
    const { elements } = e.currentTarget, val = (k: string) => (elements.namedItem(k) as HTMLInputElement | null)?.value ?? "";
    const username = val("username").trim(), password = val("password"), token = val("api-token").trim();
    if (needsSetup && password !== val("password-again")) { setError("The two passwords differ."); return; }
    setBusy(true);
    try {
      if (needsSetup) await setup(username, password, token);
      else if (mode === "token") await loginWithToken(token);
      else await login(username, password);
    } catch (err) { if (err instanceof ApiError && err.code === "code_needed") setFirst({ username, password }); else setError(errorText(err)); } finally { setBusy(false); }
  }

  async function submitCode(e: FormEvent<HTMLFormElement>) {
    e.preventDefault(); setError("");
    const code = (e.currentTarget.elements.namedItem("totp") as HTMLInputElement).value.trim();
    if (!first || !code) return;
    setBusy(true);
    try { await login(first.username, first.password, code); }
    catch (err) { setError(errorText(err)); if (err instanceof ApiError && err.code === "bad_credentials") setFirst(null); } finally { setBusy(false); }
  }
  const back = () => { setFirst(null); setRecovery(false); setError(""); };

  if (first) return (
    <main className="login">
      <h1 className="wordmark">Music Grabber</h1>
      <p className="ink2">{recovery ? "Enter one of the recovery codes you saved. It works once." : "Enter the 6-digit code from your authenticator app or Bitwarden."}</p>
      <form key={recovery ? "recovery" : "code"} id="signin-code" method="post" action="/login" onSubmit={submitCode} className="stack">
        {error && <Banner kind="err">{error}</Banner>}
        {recovery
          ? <label className="field" htmlFor="recovery-code"><span>Recovery code</span>
            <input id="recovery-code" name="totp" type="text" autoComplete="off" data-bwignore autoCapitalize="off" autoCorrect="off" spellCheck={false} maxLength={32} autoFocus required /></label>
          : <label className="field" htmlFor="totp"><span>Code</span>
            <input id="totp" name="totp" type="text" inputMode="numeric" autoComplete="one-time-code" autoCorrect="off" spellCheck={false} maxLength={12} autoFocus required /></label>}
        <button type="submit" className="btn have" disabled={busy}>{busy ? "Checking…" : "Sign in"}</button>
        <button type="button" className="btn quiet sm" onClick={() => { setRecovery(!recovery); setError(""); }}>{recovery ? "Use a code from my app" : "Use a recovery code"}</button>
        <button type="button" className="btn quiet sm" onClick={back}>Back</button>
      </form>
    </main>
  );

  const tokenOnly = !needsSetup && mode === "token";
  return (
    <main className="login">
      <h1 className="wordmark">Music Grabber</h1>
      <p className="ink2">{needsSetup ? "Create the first account. It will be the administrator." : tokenOnly ? "Sign in with the server's API token." : "Sign in to find and play your music."}</p>
      <form key={tokenOnly ? "token" : "account"} id="signin" method="post" action="/login" onSubmit={submit} className="stack">
        {error && <Banner kind="err">{error}</Banner>}
        {state.isError && <Banner kind="warn">Can't reach Music Grabber. Check that it is running.</Banner>}
        {!tokenOnly && <>
          <label className="field" htmlFor="username"><span>Username</span>
            <input id="username" name="username" type="text" autoComplete="username" autoCapitalize="off" autoCorrect="off" spellCheck={false} autoFocus required /></label>
          <label className="field" htmlFor="password"><span>Password</span>
            <input id="password" name="password" type="password" autoComplete={needsSetup ? "new-password" : "current-password"} minLength={needsSetup ? 10 : undefined} required />
            {needsSetup && <small className="muted">At least 10 characters.</small>}</label>
        </>}
        {needsSetup && <label className="field" htmlFor="password-again"><span>Repeat password</span>
          <input id="password-again" name="password-again" type="password" autoComplete="new-password" required /></label>}
        {(needsSetup || tokenOnly) && <label className="field" htmlFor="api-token"><span>API token</span>
          <input id="api-token" name="api-token" type="password" autoComplete="off" data-bwignore autoFocus={tokenOnly} required />
          {needsSetup && <small className="muted">The server's <span className="code">API_TOKEN</span>. It proves you own this installation.</small>}</label>}
        <button type="submit" className="btn have" disabled={busy}>{busy ? "Checking…" : needsSetup ? "Create account" : "Sign in"}</button>
        {!needsSetup && (
          <button type="button" className="btn quiet sm" onClick={() => { setMode(tokenOnly ? "account" : "token"); setError(""); }}>
            {tokenOnly ? "Use my username and password" : "Use the API token instead"}
          </button>
        )}
        <p className="muted small" style={{ margin: 0 }}>{tokenOnly ? "Kept for this browser tab only." : "This device stays signed in until you sign out."}</p>
      </form>
    </main>
  );
}
