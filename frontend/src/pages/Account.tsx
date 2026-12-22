import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { Banner, ErrorState, Skeleton } from "../components/ui";
import { del, errorText, get, patch, post, put } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ago, useMe } from "../lib/hooks";
import { useToast } from "../lib/toast";
import type { NavidromeLogin, User } from "../lib/types";
import { ListenBrainzName } from "../components/insights";

function Section({ title, hint, children }: { title: string; hint?: string; children: ReactNode }) {
  return <section style={{ margin: "30px 0", maxWidth: 560 }}><h2>{title}</h2>{hint && <p className="muted" style={{ margin: "2px 0 12px" }}>{hint}</p>}<div className="stack" style={{ marginTop: 12 }}>{children}</div></section>;
}

function Preferences({ user }: { user: User }) {
  const qc = useQueryClient();
  const toast = useToast();
  const save = useMutation({
    mutationFn: (c: Record<string, unknown>) => patch("/api/me/prefs", c),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["me"] }),
    onError: (e) => toast.push({ kind: "err", text: errorText(e) }),
  });
  const vol = Math.round((user.prefs.preview_volume ?? 1) * 100);
  return (
    <Section title="Display and sound" hint="Saved on your account, so they follow you to other devices.">
      <label className="field"><span>Theme</span>
        <select value={user.prefs.theme ?? "system"} onChange={(e) => save.mutate({ theme: e.target.value })}>
          <option value="system">Match my device</option><option value="light">Light</option><option value="dark">Dark</option>
        </select></label>
      <label className="field"><span>Preview volume · {vol}%</span>
        <input type="range" min={0} max={100} step={5} defaultValue={vol} onMouseUp={(e) => save.mutate({ preview_volume: Number(e.currentTarget.value) / 100 })}
          onKeyUp={(e) => save.mutate({ preview_volume: Number(e.currentTarget.value) / 100 })} onTouchEnd={(e) => save.mutate({ preview_volume: Number(e.currentTarget.value) / 100 })} /></label>
    </Section>
  );
}

function NavidromeForm({ login }: { login: NavidromeLogin }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [url, setUrl] = useState(login.url);
  const [username, setUsername] = useState(login.username);
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [tested, setTested] = useState("");
  const done = (text: string) => { setPassword(""); setError(""); setTested(""); qc.invalidateQueries({ queryKey: ["navidrome"] }); qc.invalidateQueries({ queryKey: ["status"] }); toast.push({ kind: "ok", text }); };
  const save = useMutation({
    mutationFn: () => put("/api/me/navidrome", { url: url.trim(), username: username.trim(), password }),
    onSuccess: () => done("Navidrome login saved"),
    onError: (e) => setError(errorText(e)),
  });
  const test = useMutation({
    mutationFn: () => post<{ server: string; type: string; version: string }>("/api/me/navidrome/test", { url: url.trim(), username: username.trim(), password }),
    onSuccess: (d) => { setError(""); setTested(`Signed in to ${d.server}${d.type || d.version ? ` (${[d.type, d.version].filter(Boolean).join(" ")})` : ""}. Not saved yet.`); },
    onError: (e) => { setTested(""); setError(errorText(e)); },
  });
  const remove = useMutation({
    mutationFn: () => del("/api/me/navidrome"),
    onSuccess: () => { setUrl(""); setUsername(""); done("Navidrome login removed"); },
    onError: (e) => setError(errorText(e)),
  });
  const submit = (e: FormEvent) => { e.preventDefault(); setError(""); save.mutate(); };
  return (
    <form className="stack" onSubmit={submit} aria-label="Your Navidrome login">
      {error && <div className="banner err" role="alert">{error}</div>}
      {tested && <div className="banner ok" role="status">{tested}</div>}
      <label className="field"><span>Server address</span>
        <input type="url" autoComplete="off" spellCheck={false} maxLength={500} value={url} onChange={(e) => setUrl(e.target.value)}
          placeholder={login.default_url || "https://navidrome.example"} required={!login.default_url} />
        {login.default_url && <small className="muted">Leave it empty to use this installation's server, {login.default_url}.</small>}</label>
      <label className="field"><span>Navidrome user name</span>
        <input autoComplete="username" autoCapitalize="off" spellCheck={false} maxLength={128} value={username} onChange={(e) => setUsername(e.target.value)} required /></label>
      <label className="field"><span>Navidrome password</span>
        <input type="password" autoComplete="current-password" maxLength={500} value={password} onChange={(e) => setPassword(e.target.value)}
          placeholder={login.password_set ? "saved: type to change it" : ""} required={!login.password_set} /></label>
      <div className="row">
        <button className="btn primary" disabled={save.isPending}>{save.isPending ? "Checking…" : "Save"}</button>
        <button type="button" className="btn" disabled={test.isPending || !username.trim() || (!password && !login.password_set)}
          onClick={() => { setError(""); setTested(""); test.mutate(); }}>{test.isPending ? "Testing…" : "Test"}</button>
        {login.password_set && <button type="button" className="btn" disabled={remove.isPending} onClick={() => { if (window.confirm("Remove your Navidrome login? The player goes back to this installation's login.")) remove.mutate(); }}>Remove</button>}
      </div>
    </form>
  );
}

function Navidrome() {
  const login = useQuery({ queryKey: ["navidrome"], queryFn: () => get<NavidromeLogin>("/api/me/navidrome") });
  return (
    <Section title="Navidrome" hint="Your own Navidrome user: the player here plays and scrobbles as you, and what you play and star there shapes your suggestions. Without one, this installation's login is used. The password is checked with the server, kept on this server only and never shown again.">
      {login.isLoading ? <Skeleton rows={2} />
        : login.isError || !login.data ? <ErrorState error={login.error} retry={() => login.refetch()} />
        : <NavidromeForm key={`${login.data.username}|${login.data.url}|${login.data.updated_at ?? ""}`} login={login.data} />}
    </Section>
  );
}

function ChangePassword() {
  const toast = useToast();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState("");
  const change = useMutation({
    mutationFn: () => post("/api/me/password", { current, new: next }),
    onSuccess: () => { setCurrent(""); setNext(""); setAgain(""); toast.push({ kind: "ok", text: "Password changed. Your other devices were signed out." }); },
    onError: (e) => setError(errorText(e)),
  });
  const submit = (e: FormEvent) => {
    e.preventDefault(); setError("");
    if (next !== again) { setError("The two new passwords differ."); return; }
    change.mutate();
  };
  return (
    <Section title="Password">
      <form className="stack" onSubmit={submit}>
        {error && <div className="banner err" role="alert">{error}</div>}
        <label className="field"><span>Current password</span><input type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} required /></label>
        <label className="field"><span>New password</span><input type="password" autoComplete="new-password" minLength={10} value={next} onChange={(e) => setNext(e.target.value)} required /><small className="muted">At least 10 characters.</small></label>
        <label className="field"><span>Repeat new password</span><input type="password" autoComplete="new-password" value={again} onChange={(e) => setAgain(e.target.value)} required /></label>
        <div><button className="btn" disabled={change.isPending}>{change.isPending ? "Changing…" : "Change password"}</button></div>
      </form>
    </Section>
  );
}

export default function Account() {
  const { logout } = useAuth();
  const me = useMe();
  if (me.isLoading) return <Skeleton rows={3} />;
  if (me.isError || !me.data) return <ErrorState error={me.error} retry={() => me.refetch()} />;
  const { user, via } = me.data;
  return (
    <>
      <section className="hero" style={{ paddingBottom: 0 }}>
        <div className="eyebrow">Account</div><h1>{via === "token" ? "API token session" : user.username}</h1>
        <p>{user.role === "admin" ? "Administrator" : "User"}{user.last_login ? ` · last sign-in ${ago(user.last_login)}` : ""}</p>
      </section>
      {via === "token"
        ? <div style={{ maxWidth: 560, marginTop: 16 }}><Banner kind="warn">You signed in with the shared API token, which has no personal profile. Sign out and sign in with an account to set preferences or a password.</Banner></div>
        : <><Preferences user={user} />
          <Section title="ListenBrainz" hint="Your plays there make your suggestions and your Wrapped. Plays from BPM Tagger or Navidrome get there once they send them.">
            <ListenBrainzName key={user.prefs.listenbrainz_user ?? ""} current={user.prefs.listenbrainz_user} />
            <div><Link to="/wrapped">Open your Wrapped</Link></div>
          </Section>
          <Navidrome />
          <ChangePassword /></>}
      {user.role === "admin" && <div style={{ maxWidth: 560 }}><Banner kind="ok">People and API keys moved to <Link to="/settings#people">Settings</Link>, with the rest of the administration.</Banner></div>}
      <div className="row" style={{ margin: "10px 0 70px" }}>
        {user.role === "admin" && <Link className="btn" to="/settings">Settings</Link>}
        <button className="btn" onClick={logout}>Sign out</button>
      </div>
    </>
  );
}
