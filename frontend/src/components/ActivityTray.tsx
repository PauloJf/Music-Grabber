import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { JOB_WORD } from "../lib/api";
import { ago, plural, useActivity } from "../lib/hooks";
import { useToast } from "../lib/toast";
import { CloseButton, Pill } from "./ui";

const SHOWN = 12;                              // rows in the sheet; the Downloads page has them all
const OWNED = ["browse", "lib-album", "lib-albums", "lib-artist", "lib-artists", "owned", "suggest"];   // what a finished download changes

/** Downloads at work, on every page: a button in the frame while something runs, a sheet with the progress, and a toast
 *  the moment one finishes or fails. */
export default function ActivityTray() {
  const { data } = useActivity();
  const toast = useToast();
  const qc = useQueryClient();
  const navigate = useNavigate();              // not a page load: that would stop the music
  const [open, setOpen] = useState(false);
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  useLayoutEffect(() => setSlot(document.getElementById("tray-slot")), []);
  const seen = useRef<Map<number, { title: string }> | null>(null);
  const loc = useLocation();
  useEffect(() => setOpen(false), [loc.pathname]);
  useEffect(() => {
    if (!open) return;
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [open]);

  useEffect(() => {
    if (!data) return;
    const now = new Map(data.active.map((a) => [a.id, { title: a.title }]));
    if (seen.current) {
      const ended = [...seen.current].filter(([id]) => !now.has(id)).map(([id, info]) => ({ ...info, status: data.recent.find((r) => r.id === id)?.status }));
      const done = ended.filter((e) => e.status === "done"), failed = ended.filter((e) => e.status === "failed");
      const details = { label: "Details", run: () => navigate("/queue") };
      // Several at once (a tab that was in the background): one toast, not a stack that pushes itself out.
      if (done.length) { toast.push({ kind: "ok", text: done.length === 1 ? `Downloaded ${done[0].title}` : `Downloaded ${done.length} songs` }); OWNED.forEach((k) => qc.invalidateQueries({ queryKey: [k] })); }
      if (failed.length) toast.push({ kind: "err", text: failed.length === 1 ? `Couldn't download ${failed[0].title}` : `${failed.length} downloads failed`, action: details });
    }
    seen.current = now;
  }, [data, toast, navigate, qc]);

  // What is running first, then what waits.
  const running = (data?.active ?? []).filter((a) => a.status !== "pending");
  const waiting = (data?.active ?? []).filter((a) => a.status === "pending");
  const active = [...running, ...waiting];
  if (!data || (active.length === 0 && !open) || !slot || loc.pathname === "/queue") return null;
  const lead = active[0];
  const words = [running.length ? `${running.length} downloading` : "", waiting.length ? `${waiting.length} waiting` : ""].filter(Boolean).join(", ");
  const pct = (p?: number | null) => Math.round((p || 0) * 100);
  return (
    <>
      {open && createPortal(<>
        <div className="scrim" onClick={() => setOpen(false)} />
        <div className="sheet" role="dialog" aria-label="Downloads">
          <div className="row between"><h2>Downloads</h2><CloseButton onClick={() => setOpen(false)} /></div>
          {active.length === 0 && <p className="muted">Nothing is downloading.</p>}
          {active.slice(0, SHOWN).map((a) => (
            <div key={a.id} className="job">
              <div className="row between nowrap"><div className="clamp"><b>{a.title}</b> <span className="muted">{a.artist}</span></div><span className="muted small">{JOB_WORD[a.status] ?? a.status}</span></div>
              {a.status !== "pending" && <div className="bar" style={{ marginTop: 7 }}><i style={{ width: `${pct(a.progress)}%` }} /></div>}
            </div>
          ))}
          {active.length > SHOWN && <p className="muted">and {active.length - SHOWN} more waiting</p>}
          {data.recent.length > 0 && <h3 style={{ margin: "16px 0 4px" }}>Lately</h3>}
          {data.recent.slice(0, 5).map((r) => (
            <div key={r.id} className="row between nowrap" style={{ padding: "4px 0" }}>
              <span className="clamp">{r.title} <span className="muted">{r.artist}</span></span>
              <span className="row tight nowrap"><Pill kind={r.status === "done" ? "ok" : r.status === "failed" ? "err" : "mute"}>{JOB_WORD[r.status] ?? r.status}</Pill><span className="muted small">{ago(r.updated_at)}</span></span>
            </div>
          ))}
          <div className="row" style={{ marginTop: 16 }}>
            <Link className="btn" to="/queue">All downloads</Link>
            {data.inbox > 0 && <Link className="btn get" to="/inbox">Review {data.inbox}</Link>}
          </div>
        </div></>, document.body)}
      {active.length > 0 && createPortal(
        <button className="traybtn" onClick={() => setOpen(!open)} aria-expanded={open} aria-label={`${words}, open downloads`} title={active.length === 1 ? lead.title : words}>
          <span className="ring" style={{ ["--p" as string]: pct(lead.progress) }} />
          <span className="txt">{active.length === 1 ? lead.title : plural(active.length, "download")}</span>
        </button>, slot)}
    </>
  );
}
