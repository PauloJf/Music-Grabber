import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { Banner, ErrorState, Pill, Skeleton } from "../components/ui";
import { del, errorText, get, patch, post, put } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ago, useMe } from "../lib/hooks";
import { useToast } from "../lib/toast";
import type { ApiKey, NavidromeLogin, TaggerAccounts, User } from "../lib/types";
import { ListenBrainzName } from "./Wrapped";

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
        {login.password_set && <button type="button" className="btn" disabled={remove.isPending} onClick={() => remove.mutate()}>Remove</button>}
      </div>
    </form>
  );
}

function Navidrome() {
  const login = useQuery({ queryKey: ["navidrome"], queryFn: () => get<NavidromeLogin>("/api/me/navidrome") });
  return (
    <Section title="Navidrome" hint="Your own Navidrome user: the player here plays and scrobbles as you, and your starred songs weigh your suggestions. Without one, this installation's login is used. The password is checked with the server, kept on this server only and never shown again.">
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

/** Which BPM Tagger account a person's music goes to: the admin's pick, else their library login when it
 *  points at BPM Tagger. Only shown once BPM_TAGGER_URL and BPM_TAGGER_API_KEY are set. */
function TaggerAccountPicker({ user, link, onChange }: { user: User; link: TaggerAccounts; onChange: (name: string) => void }) {
  const manual = user.tagger_source === "manual" ? user.tagger_account ?? "" : "";
  const names = link.accounts.filter((a) => a.role !== "admin").map((a) => a.username);
  if (manual && !names.includes(manual)) names.unshift(manual);
  const auto = user.tagger_source === "library_login" ? user.tagger_account : null;
  return (
    <label className="row tight" style={{ fontSize: 13 }}>
      <span className="muted">BPM Tagger account</span>
      <select aria-label={`BPM Tagger account for ${user.username}`} value={manual} onChange={(e) => onChange(e.target.value)}>
        <option value="">{auto ? `${auto} (their library login)` : "None"}</option>
        {names.map((n) => <option key={n} value={n}>{n}</option>)}
      </select>
    </label>
  );
}

function Users({ meId }: { meId: number | null }) {
  const qc = useQueryClient();
  const toast = useToast();
  const q = useQuery({ queryKey: ["users"], queryFn: () => get<{ users: User[] }>("/api/users") });
  const link = useQuery({ queryKey: ["tagger-accounts"], queryFn: () => get<TaggerAccounts>("/api/users/tagger-accounts"), staleTime: 60_000 });
  const [form, setForm] = useState({ username: "", password: "", role: "user" });
  const [error, setError] = useState("");
  const done = (text: string) => () => { toast.push({ kind: "ok", text }); qc.invalidateQueries({ queryKey: ["users"] }); };
  const fail = (e: unknown) => toast.push({ kind: "err", text: errorText(e) });
  const add = useMutation({ mutationFn: () => post("/api/users", form), onError: (e) => setError(errorText(e)),
    onSuccess: () => { setForm({ username: "", password: "", role: "user" }); setError(""); done("Account created")(); } });
  const update = useMutation({ mutationFn: ({ id, changes }: { id: number; changes: object }) => patch(`/api/users/${id}`, changes), onSuccess: done("Updated"), onError: fail });
  const remove = useMutation({ mutationFn: (id: number) => del(`/api/users/${id}`), onSuccess: done("Account deleted"), onError: fail });
  const reset = (u: User) => {
    const pw = window.prompt(`New password for ${u.username} (at least 10 characters). They will be signed out everywhere.`);
    if (pw) update.mutate({ id: u.id as number, changes: { password: pw } });
  };
  return (
    <Section title="People" hint="Everyone here can browse and queue music. Administrators can also change settings and manage accounts. Only administrators see this section.">
      {q.isLoading && <Skeleton rows={2} />}
      {q.isError && <ErrorState error={q.error} retry={() => q.refetch()} />}
      <ul className="stack" style={{ listStyle: "none", padding: 0, margin: 0, gap: 10 }}>
        {(q.data?.users ?? []).map((u) => (
          <li key={u.id} className="row" style={{ justifyContent: "space-between", borderBottom: "1px solid var(--rule)", paddingBottom: 10 }}>
            <div><b>{u.username}</b> {u.id === meId && <span className="muted">(you)</span>}<br />
              <span className="muted" style={{ fontSize: 13 }}>{u.last_login ? `last sign-in ${ago(u.last_login)}` : "never signed in"}</span>
              {link.data?.configured && <div style={{ marginTop: 6 }}>
                <TaggerAccountPicker user={u} link={link.data} onChange={(name) => update.mutate({ id: u.id as number, changes: { tagger_account: name } })} />
              </div>}</div>
            <div className="row tight">
              <Pill kind={u.role === "admin" ? "signal" : "mute"}>{u.role}</Pill>
              {u.id !== meId && <>
                <button className="btn sm" onClick={() => update.mutate({ id: u.id as number, changes: { role: u.role === "admin" ? "user" : "admin" } })}>{u.role === "admin" ? "Make user" : "Make admin"}</button>
                <button className="btn sm" onClick={() => reset(u)}>Reset password</button>
                <button className="btn sm" onClick={() => { if (window.confirm(`Delete ${u.username}? Their sign-ins stop working.`)) remove.mutate(u.id as number); }}>Delete</button>
              </>}
            </div>
          </li>
        ))}
      </ul>
      {link.data?.configured && (link.data.error
        ? <Banner kind="warn">BPM Tagger: {link.data.error.message}</Banner>
        : <p className="muted" style={{ fontSize: 13, margin: 0 }}>What a person queues also goes into their BPM Tagger library.
          {link.data.status?.claims?.pending ? ` ${link.data.status.claims.pending} waiting for BPM Tagger to have them.` : ""}</p>)}
      <form className="stack" onSubmit={(e) => { e.preventDefault(); setError(""); add.mutate(); }} aria-label="Add a person">
        <h3 style={{ margin: "10px 0 0" }}>Add a person</h3>
        {error && <div className="banner err" role="alert">{error}</div>}
        <label className="field"><span>Username</span><input autoComplete="off" autoCapitalize="off" value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} required /></label>
        <label className="field"><span>Temporary password</span><input type="password" autoComplete="new-password" minLength={10} value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} required /></label>
        <label className="field"><span>Role</span><select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}><option value="user">User</option><option value="admin">Administrator</option></select></label>
        <div><button className="btn primary" disabled={add.isPending}>{add.isPending ? "Adding…" : "Add person"}</button></div>
      </form>
    </Section>
  );
}

const KEY_SCOPES: { id: string; label: string }[] = [
  { id: "request", label: "Request tracks" }, { id: "browse", label: "Search the catalogue" }, { id: "library", label: "Check the library" },
  { id: "suggestions", label: "Read suggestions and new releases" }, { id: "stats", label: "Read dashboard stats" },
];

function ApiKeys() {
  const qc = useQueryClient();
  const toast = useToast();
  const q = useQuery({ queryKey: ["api-keys"], queryFn: () => get<{ keys: ApiKey[] }>("/api/keys") });
  const [name, setName] = useState("");
  const [scopes, setScopes] = useState<string[]>(["request"]);
  const [shown, setShown] = useState("");
  const [error, setError] = useState("");
  const refresh = () => qc.invalidateQueries({ queryKey: ["api-keys"] });
  const create = useMutation({ mutationFn: () => post<{ token: string }>("/api/keys", { name, scopes }), onError: (e) => setError(errorText(e)),
    onSuccess: (d) => { setShown(d.token); setName(""); setError(""); refresh(); } });
  const revoke = useMutation({ mutationFn: (id: number) => del(`/api/keys/${id}`), onSuccess: () => { toast.push({ kind: "ok", text: "Key revoked" }); refresh(); },
    onError: (e) => toast.push({ kind: "err", text: errorText(e) }) });
  const toggle = (id: string) => setScopes(scopes.includes(id) ? scopes.filter((s) => s !== id) : [...scopes, id]);
  return (
    <Section title="API keys" hint="Let another app (BPM Tagger, say) search and request music. A key only works on /api/v1, never on settings or accounts. Only administrators see this section.">
      {q.isLoading && <Skeleton rows={2} />}
      {q.isError && <ErrorState error={q.error} retry={() => q.refetch()} />}
      <ul className="stack" style={{ listStyle: "none", padding: 0, margin: 0, gap: 10 }}>
        {(q.data?.keys ?? []).map((k) => (
          <li key={k.id} className="row" style={{ justifyContent: "space-between", borderBottom: "1px solid var(--rule)", paddingBottom: 10 }}>
            <div><b>{k.name}</b><br /><span className="muted" style={{ fontSize: 13 }}>{k.scopes.join(", ")} · {k.last_used_at ? `used ${ago(k.last_used_at)}` : "never used"}</span></div>
            {k.revoked_at ? <Pill kind="mute">revoked</Pill>
              : <button className="btn sm" onClick={() => { if (window.confirm(`Revoke ${k.name}? The app using it stops working.`)) revoke.mutate(k.id); }}>Revoke</button>}
          </li>
        ))}
      </ul>
      {shown && <Banner kind="warn">Copy this key now, it is not shown again: <code style={{ wordBreak: "break-all" }}>{shown}</code></Banner>}
      <form className="stack" onSubmit={(e) => { e.preventDefault(); setError(""); setShown(""); create.mutate(); }} aria-label="Create an API key">
        <h3 style={{ margin: "10px 0 0" }}>Create a key</h3>
        {error && <div className="banner err" role="alert">{error}</div>}
        <label className="field"><span>Name</span><input autoComplete="off" maxLength={40} value={name} onChange={(e) => setName(e.target.value)} required /></label>
        <div className="stack" style={{ gap: 6 }}>{KEY_SCOPES.map((s) => (
          <label key={s.id} className="row tight"><input type="checkbox" checked={scopes.includes(s.id)} onChange={() => toggle(s.id)} /> {s.label}</label>))}</div>
        <div><button className="btn primary" disabled={create.isPending || scopes.length === 0}>{create.isPending ? "Creating…" : "Create key"}</button></div>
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
          <Section title="Wrapped" hint="Your year of listening, read from ListenBrainz. Plays from BPM Tagger or Navidrome get there once they send them.">
            <ListenBrainzName key={user.prefs.listenbrainz_user ?? ""} current={user.prefs.listenbrainz_user} />
            <div><Link to="/wrapped">Open your Wrapped</Link></div>
          </Section>
          <Navidrome />
          <ChangePassword /></>}
      {user.role === "admin" && <Users meId={user.id} />}
      {user.role === "admin" && <ApiKeys />}
      <div className="row" style={{ margin: "10px 0 70px" }}>
        {user.role === "admin" && <Link className="btn" to="/settings">Settings</Link>}
        <button className="btn" onClick={logout}>Sign out</button>
      </div>
    </>
  );
}
