import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Banner, ErrorState, Pill, Section, Skeleton, Switch } from "./ui";
import { del, errorText, get, patch, post } from "../lib/api";
import { ago } from "../lib/hooks";
import { useToast } from "../lib/toast";
import type { ApiKey, TaggerAccounts, User } from "../lib/types";

/** The administration sections that live on Settings: the people who can sign in, and API keys for other apps. */

/** Which BPM Tagger account a person's music goes to: the admin's pick, else their library login when it
 *  points at BPM Tagger. Only shown once BPM_TAGGER_URL and BPM_TAGGER_API_KEY are set. */
export function TaggerAccountPicker({ user, link, onChange }: { user: User; link: TaggerAccounts; onChange: (name: string) => void }) {
  const manual = user.tagger_source === "manual" ? user.tagger_account ?? "" : "";
  // BPM Tagger's admin has a library of their own too, so they are a choice like anyone else.
  const names = link.accounts.map((a) => a.username);
  if (manual && !names.includes(manual)) names.unshift(manual);
  const auto = user.tagger_source === "library_login" ? user.tagger_account : null;
  return (
    <label className="row tight small">
      <span className="muted">BPM Tagger account</span>
      <select aria-label={`BPM Tagger account for ${user.username}`} value={manual} onChange={(e) => onChange(e.target.value)}>
        <option value="">{auto ? `${auto} (their library login)` : "None"}</option>
        {names.map((n) => <option key={n} value={n}>{n}</option>)}
      </select>
    </label>
  );
}

export function Users({ meId }: { meId: number | null }) {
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
    <Section id="people" title="People" hint="Everyone here can find, download and play music. Administrators can also change settings and manage accounts.">
      {q.isLoading && <Skeleton rows={2} />}
      {q.isError && <ErrorState error={q.error} retry={() => q.refetch()} />}
      <ul className="list lines">
        {(q.data?.users ?? []).map((u) => (
          <li key={u.id} className="row between">
            <div><b>{u.username}</b> {u.id === meId && <span className="muted">(you)</span>}<br />
              <span className="muted small">{u.last_login ? `last sign-in ${ago(u.last_login)}` : "never signed in"}{u.two_factor?.on ? ", two-step sign-in on" : ""}</span>
              {link.data?.configured && <div style={{ marginTop: 6 }}>
                <TaggerAccountPicker user={u} link={link.data} onChange={(name) => update.mutate({ id: u.id as number, changes: { tagger_account: name } })} />
              </div>}</div>
            <div className="row tight">
              <Pill kind={u.role === "admin" ? "ok" : "mute"}>{u.role === "admin" ? "Administrator" : "User"}</Pill>
              {u.id !== meId && <>
                <button className="btn sm" onClick={() => update.mutate({ id: u.id as number, changes: { role: u.role === "admin" ? "user" : "admin" } })}>{u.role === "admin" ? "Make user" : "Make admin"}</button>
                <button className="btn sm" onClick={() => reset(u)}>Reset password</button>
                {u.two_factor?.on && <button className="btn sm" onClick={() => { if (window.confirm(`Turn off two-step sign-in for ${u.username}? Do this when they lost their authenticator: their password alone will sign them in, until they turn it on again.`)) update.mutate({ id: u.id as number, changes: { two_factor: false } }); }}>Turn off two-step sign-in</button>}
                <button className="btn sm danger" onClick={() => { if (window.confirm(`Delete ${u.username}? Their sign-ins stop working.`)) remove.mutate(u.id as number); }}>Delete</button>
              </>}
            </div>
          </li>
        ))}
      </ul>
      {link.data?.configured && (link.data.error
        ? <Banner kind="warn">BPM Tagger: {link.data.error.message}</Banner>
        : <p className="muted small" style={{ margin: 0 }}>What a person downloads also goes into their BPM Tagger library.
          {link.data.status?.claims?.pending ? ` ${link.data.status.claims.pending} waiting for BPM Tagger to have them.` : ""}</p>)}
      <form className="stack" onSubmit={(e) => { e.preventDefault(); setError(""); add.mutate(); }} aria-label="Add a person">
        <h3>Add a person</h3>
        {error && <div className="banner err" role="alert">{error}</div>}
        <label className="field"><span>Username</span><input name="new-username" autoComplete="off" data-bwignore autoCapitalize="off" value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} required /></label>
        <label className="field"><span>Temporary password</span><input type="password" name="new-user-password" autoComplete="new-password" data-bwignore minLength={10} value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} required /></label>
        <label className="field"><span>Role</span><select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}><option value="user">User</option><option value="admin">Administrator</option></select></label>
        <div><button className="btn have" disabled={add.isPending}>{add.isPending ? "Adding…" : "Add person"}</button></div>
      </form>
    </Section>
  );
}

const KEY_SCOPES: { id: string; label: string }[] = [
  { id: "request", label: "Request songs" }, { id: "browse", label: "Search the catalogue" }, { id: "library", label: "Check the library" },
  { id: "suggestions", label: "Read suggestions and new releases" }, { id: "stats", label: "Read dashboard stats" },
];

export function ApiKeys() {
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
    <Section id="api-keys" title="API keys" hint="Let another app (BPM Tagger, say) search and request music. A key only works on /api/v1, never on settings or accounts.">
      {q.isLoading && <Skeleton rows={2} />}
      {q.isError && <ErrorState error={q.error} retry={() => q.refetch()} />}
      <ul className="list lines">
        {(q.data?.keys ?? []).map((k) => (
          <li key={k.id} className="row between">
            <div><b>{k.name}</b><br /><span className="muted small">{k.scopes.join(", ")}, {k.last_used_at ? `used ${ago(k.last_used_at)}` : "never used"}</span></div>
            {k.revoked_at ? <Pill kind="mute">Revoked</Pill>
              : <button className="btn sm" onClick={() => { if (window.confirm(`Revoke ${k.name}? The app using it stops working.`)) revoke.mutate(k.id); }}>Revoke</button>}
          </li>
        ))}
      </ul>
      {shown && <Banner kind="warn">Copy this key now, it is not shown again: <code style={{ wordBreak: "break-all" }}>{shown}</code></Banner>}
      <form className="stack" onSubmit={(e) => { e.preventDefault(); setError(""); setShown(""); create.mutate(); }} aria-label="Create an API key">
        <h3>Create a key</h3>
        {error && <div className="banner err" role="alert">{error}</div>}
        <label className="field"><span>Name</span><input autoComplete="off" maxLength={40} value={name} onChange={(e) => setName(e.target.value)} required /></label>
        <div className="stack" style={{ gap: 6 }}>{KEY_SCOPES.map((s) => (
          <Switch key={s.id} checked={scopes.includes(s.id)} onChange={() => toggle(s.id)} label={s.label} />))}</div>
        <div><button className="btn have" disabled={create.isPending || scopes.length === 0}>{create.isPending ? "Creating…" : "Create key"}</button></div>
      </form>
    </Section>
  );
}

