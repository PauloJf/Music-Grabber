import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState, type FormEvent, type ReactNode } from "react";
import { encode } from "uqr";
import { errorText, post } from "../lib/api";
import { useToast } from "../lib/toast";
import type { User } from "../lib/types";
import { Banner, Section } from "./ui";

/** Black on white in both themes, with the quiet border scanners need (Bitwarden's extension reads it off the page). */
export function QrCode({ text }: { text: string }) {
  const { size, path } = useMemo(() => {
    const { data, size } = encode(text, { ecc: "M", border: 4 });
    return { size, path: data.map((row, y) => row.map((on, x) => (on ? `M${x} ${y}h1v1h-1z` : "")).join("")).join("") };
  }, [text]);
  return <svg className="qr" viewBox={`0 0 ${size} ${size}`} shapeRendering="crispEdges" role="img" aria-label="QR code to scan with your authenticator app"><rect width={size} height={size} className="qr-bg" /><path d={path} className="qr-fg" /></svg>;
}

/** A small form that asks for the password, a code, or both, and passes on what is in the fields (typed or filled in). */
function Ask({ username, password, code, button, busy, error, onSubmit, onCancel, label }: {
  username: string; password?: boolean; code?: boolean; button: string; busy: boolean; error: string; label: string;
  onSubmit: (v: { password: string; code: string }) => void; onCancel?: () => void;
}) {
  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const { elements } = e.currentTarget, val = (k: string) => (elements.namedItem(k) as HTMLInputElement | null)?.value ?? "";
    onSubmit({ password: val("password"), code: val("totp").trim() });
  };
  return (
    <form className="stack" onSubmit={submit} aria-label={label}>
      {error && <Banner kind="err">{error}</Banner>}
      {password && <>
        <input className="sr" type="text" name="username" autoComplete="username" value={username} readOnly tabIndex={-1} aria-hidden />
        <label className="field"><span>Password</span><input type="password" name="password" autoComplete="current-password" autoFocus required /></label></>}
      {code && <label className="field"><span>Code</span>
        <input type="text" name="totp" autoComplete="one-time-code" autoCapitalize="off" autoCorrect="off" spellCheck={false} maxLength={32} autoFocus={!password} required />
        <small className="muted">{password ? "The 6 digits your authenticator app shows now, or a recovery code." : "The 6 digits your authenticator app shows now."}</small></label>}
      <div className="row"><button className="btn have" disabled={busy}>{busy ? "Checking…" : button}</button>
        {onCancel && <button type="button" className="btn quiet" onClick={onCancel}>Cancel</button>}</div>
    </form>
  );
}

function RecoveryCodes({ codes, onDone }: { codes: string[]; onDone: () => void }) {
  const toast = useToast();
  const copy = () => navigator.clipboard?.writeText(codes.join("\n")).then(() => toast.push({ kind: "ok", text: "Recovery codes copied" }), () => undefined);
  const file = useMemo(() => `data:text/plain;charset=utf-8,${encodeURIComponent(`Music Grabber recovery codes. Each works once.\n\n${codes.join("\n")}\n`)}`, [codes]);
  return (
    <div className="stack">
      <Banner kind="warn">Save these recovery codes now: they are not shown again. Each one signs you in once if you lose your authenticator. Your password manager is a good place.</Banner>
      <ul className="codes code" aria-label="Recovery codes">{codes.map((c) => <li key={c}>{c}</li>)}</ul>
      <div className="row"><button className="btn have" onClick={onDone}>I have saved them</button>
        {!!navigator.clipboard && <button className="btn" onClick={copy}>Copy</button>}
        <a className="btn" href={file} download="music-grabber-recovery-codes.txt">Save as a file</a></div>
    </div>
  );
}

type Step = "" | "password" | "scan" | "off" | "again";

/** Two-step sign-in (2FA): turning it on, new recovery codes, turning it off. */
export default function TwoFactor({ user }: { user: User }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [step, setStep] = useState<Step>("");
  const [setup, setSetup] = useState<{ secret: string; uri: string } | null>(null);
  const [codes, setCodes] = useState<string[]>([]);
  const [error, setError] = useState("");
  const on = !!user.two_factor?.on, left = user.two_factor?.recovery_left ?? 0;
  const go = (s: Step) => { setError(""); setStep(s); if (s !== "scan") setSetup(null); };
  const refresh = () => qc.invalidateQueries({ queryKey: ["me"] });
  const fail = (e: unknown) => setError(errorText(e));
  const start = useMutation({ mutationFn: (v: { password: string }) => post<{ secret: string; uri: string }>("/api/me/2fa", { password: v.password }), onError: fail,
    onSuccess: (r) => { setError(""); setSetup(r); setStep("scan"); } });
  const confirm = useMutation({ mutationFn: (v: { code: string }) => post<{ recovery_codes: string[] }>("/api/me/2fa/confirm", { code: v.code }), onError: fail,
    onSuccess: (r) => { go(""); setCodes(r.recovery_codes); refresh(); toast.push({ kind: "ok", text: "Two-step sign-in is on. Your other devices were signed out." }); } });
  const again = useMutation({ mutationFn: (v: { password: string; code: string }) => post<{ recovery_codes: string[] }>("/api/me/2fa/recovery", v), onError: fail,
    onSuccess: (r) => { go(""); setCodes(r.recovery_codes); refresh(); } });
  const off = useMutation({ mutationFn: (v: { password: string; code: string }) => post("/api/me/2fa/off", v), onError: fail,
    onSuccess: () => { go(""); setCodes([]); refresh(); toast.push({ kind: "ok", text: "Two-step sign-in is off" }); } });

  let body: ReactNode;
  if (codes.length) body = <RecoveryCodes codes={codes} onDone={() => setCodes([])} />;
  else if (step === "password") body = <Ask key="password" label="Turn on two-step sign-in" username={user.username} password button="Continue" busy={start.isPending} error={error} onSubmit={start.mutate} onCancel={() => go("")} />;
  else if (step === "scan" && setup) body = (
    <div className="stack">
      <p className="ink2 prose">Scan this with your authenticator app. In Bitwarden, edit your Music Grabber login and scan it from the <b>Authenticator key</b> field: the browser extension can read it off this page.</p>
      <QrCode text={setup.uri} />
      <p className="ink2">Or type the key in: <span className="code wrap">{setup.secret.match(/.{1,4}/g)?.join(" ")}</span></p>
      <Ask key="scan" label="Confirm the code" username={user.username} code button="Turn on" busy={confirm.isPending} error={error} onSubmit={confirm.mutate} onCancel={() => go("")} />
    </div>);
  else if (step === "off") body = <Ask key="off" label="Turn off two-step sign-in" username={user.username} password code button="Turn off" busy={off.isPending} error={error} onSubmit={off.mutate} onCancel={() => go("")} />;
  else if (step === "again") body = <Ask key="again" label="New recovery codes" username={user.username} password code button="Make new codes" busy={again.isPending} error={error} onSubmit={again.mutate} onCancel={() => go("")} />;
  else if (!on) body = <div><button className="btn" onClick={() => go("password")}>Turn on two-step sign-in</button></div>;
  else body = <>
    {left <= 2
      ? <Banner kind="warn">{left ? `Only ${left} recovery ${left === 1 ? "code" : "codes"} left. Make new ones before you need them.` : "No recovery codes left. Make new ones, or a lost phone locks you out."}</Banner>
      : <p className="ink2" style={{ margin: 0 }}>On, with {left} recovery codes left.</p>}
    <div className="row"><button className="btn" onClick={() => go("again")}>New recovery codes</button><button className="btn" onClick={() => go("off")}>Turn off</button></div></>;
  return <Section id="two-step" title="Two-step sign-in" hint="Also called 2FA: signing in asks for your password and then a 6-digit code from an authenticator app or Bitwarden.">{body}</Section>;
}
