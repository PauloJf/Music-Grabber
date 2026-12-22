/** What the listening pages share: your weeks (pages/Me) and your year (pages/Wrapped). */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent, type ReactNode } from "react";
import { errorText, patch } from "../lib/api";
import { useToast } from "../lib/toast";

export const DAYPART: Record<string, string> = { morning: "a morning listener", afternoon: "an afternoon listener", evening: "an evening listener", night: "a night owl" };
export const n = (v?: number) => (v ?? 0).toLocaleString("en-GB");
export const day = (iso?: string) => (iso ? new Date(`${iso.slice(0, 10)}T12:00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "long" }) : "");
export const hour = (h?: number) => (h == null ? "" : `${String(h).padStart(2, "0")}:00`);

/** Ask for the ListenBrainz user name: saved on the account, like the theme. */
export function ListenBrainzName({ current, onSaved }: { current?: string; onSaved?: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [name, setName] = useState(current ?? "");
  const save = useMutation({
    mutationFn: () => patch("/api/me/prefs", { listenbrainz_user: name.trim() }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["me"] }); qc.invalidateQueries({ queryKey: ["wrapped"] }); qc.invalidateQueries({ queryKey: ["weeks"] }); toast.push({ kind: "ok", text: name.trim() ? "ListenBrainz name saved" : "ListenBrainz name removed" }); onSaved?.(); },
    onError: (e) => toast.push({ kind: "err", text: errorText(e) }),
  });
  const submit = (e: FormEvent) => { e.preventDefault(); save.mutate(); };
  return (
    <form className="stack" onSubmit={submit} aria-label="Your ListenBrainz account">
      <label className="field"><span>ListenBrainz user name</span>
        <input autoComplete="off" autoCapitalize="off" spellCheck={false} maxLength={64} value={name} onChange={(e) => setName(e.target.value)} placeholder="as in listenbrainz.org/user/…" /></label>
      <div><button className="btn primary" disabled={save.isPending}>{save.isPending ? "Saving…" : "Save"}</button></div>
    </form>
  );
}

export function Card({ eyebrow, tone = "", wide = false, children }: { eyebrow: string; tone?: "ink" | "signal" | ""; wide?: boolean; children: ReactNode }) {
  return <section className={`wr-card ${tone} ${wide ? "wide" : ""}`}><div className="eyebrow">{eyebrow}</div>{children}</section>;
}

export function Bars({ values, labels, mark }: { values: number[]; labels: string[]; mark?: number }) {
  const top = Math.max(1, ...values);
  return (
    <div className="wr-bars" style={{ gridTemplateColumns: `repeat(${values.length}, 1fr)` }} role="img" aria-label={labels.map((l, i) => `${l}: ${values[i]}`).join(", ")}>
      {values.map((v, i) => (
        <div key={i} className="wr-bar"><i className={i === mark ? "on" : ""} style={{ height: `${Math.max(2, (v / top) * 100)}%` }} /><span>{labels[i]}</span></div>
      ))}
    </div>
  );
}
