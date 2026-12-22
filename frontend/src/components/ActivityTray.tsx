import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { JOB_WORD } from "../lib/api";
import { ago, useActivity } from "../lib/hooks";
import { useToast } from "../lib/toast";
import { CloseButton, Pill } from "./ui";

const SHOWN = 12;                              // rows in the sheet; the Queue page has them all

/** Always-on view of background work: a floating button with the running count, a sheet with
 *  progress, and a toast the moment a download finishes or fails. */
export default function ActivityTray() {
  const { data } = useActivity();
  const toast = useToast();
  const navigate = useNavigate();              // not a page load: that would stop the music
  const [open, setOpen] = useState(false);
  const seen = useRef<Map<number, { title: string }> | null>(null);
  const loc = useLocation();
  useEffect(() => setOpen(false), [loc.pathname]);

  useEffect(() => {
    if (!data) return;
    const now = new Map(data.active.map((a) => [a.id, { title: a.title }]));
    if (seen.current) {
      const ended = [...seen.current].filter(([id]) => !now.has(id)).map(([id, info]) => ({ ...info, status: data.recent.find((r) => r.id === id)?.status }));
      const done = ended.filter((e) => e.status === "done"), failed = ended.filter((e) => e.status === "failed");
      const details = { label: "Details", run: () => navigate("/queue") };
      // Several at once (a tab that was in the background): one toast, not a stack that pushes itself out.
      if (done.length) toast.push({ kind: "ok", text: done.length === 1 ? `Downloaded: ${done[0].title}` : `Downloaded ${done.length} songs` });
      if (failed.length) toast.push({ kind: "err", text: failed.length === 1 ? `Failed: ${failed[0].title}` : `${failed.length} downloads failed`, action: details });
    }
    seen.current = now;
  }, [data, toast, navigate]);

  // What is running first, then what waits.
  const running = (data?.active ?? []).filter((a) => a.status !== "pending");
  const waiting = (data?.active ?? []).filter((a) => a.status === "pending");
  const active = [...running, ...waiting];
  const slot = document.getElementById("tray-slot");
  if (!data || (active.length === 0 && !open) || !slot || loc.pathname === "/queue") return null;
  const lead = active[0];
  const words = [running.length ? `${running.length} downloading` : "", waiting.length ? `${waiting.length} waiting` : ""].filter(Boolean);
  const pct = Math.round((lead?.progress || 0) * 100);
  return (
    <>
      {open && <div className="scrim" onClick={() => setOpen(false)} />}
      {open && (
        <div className="sheet" role="dialog" aria-label="Activity">
          <div className="row" style={{ justifyContent: "space-between" }}><h3>Activity</h3><CloseButton onClick={() => setOpen(false)} /></div>
          {active.length === 0 && <p className="muted">Nothing running.</p>}
          {active.slice(0, SHOWN).map((a) => (
            <div key={a.id} style={{ padding: "8px 0", borderBottom: "1px solid var(--rule)" }}>
              <div className="row" style={{ justifyContent: "space-between", flexWrap: "nowrap" }}>
                <div className="clamp"><b>{a.title}</b> <span className="muted">{a.artist}</span></div>
                <span className="mono muted">{JOB_WORD[a.status] ?? a.status}</span>
              </div>
              <div className="bar" style={{ marginTop: 6 }}><i style={{ width: `${Math.round((a.progress || 0) * 100)}%` }} /></div>
            </div>
          ))}
          {active.length > SHOWN && <p className="muted">and {active.length - SHOWN} more waiting</p>}
          {data.recent.length > 0 && <div className="eyebrow" style={{ margin: "14px 0 4px" }}>Recently</div>}
          {data.recent.slice(0, 5).map((r) => (
            <div key={r.id} className="row" style={{ justifyContent: "space-between", flexWrap: "nowrap", padding: "4px 0" }}>
              <span className="clamp">{r.title} <span className="muted">{r.artist}</span></span>
              <span className="row tight" style={{ flexWrap: "nowrap" }}><Pill kind={r.status === "done" ? "ok" : r.status === "failed" ? "err" : "mute"}>{JOB_WORD[r.status] ?? r.status}</Pill><span className="muted" style={{ fontSize: 12 }}>{ago(r.updated_at)}</span></span>
            </div>
          ))}
          <div className="row" style={{ marginTop: 14 }}>
            <Link className="btn sm" to="/queue">Open queue</Link>
            {data.inbox > 0 && <Link className="btn sm signal" to="/inbox">{data.inbox} need you</Link>}
          </div>
        </div>
      )}
      {active.length > 0 && !open && createPortal(
          <button className="traybtn" onClick={() => setOpen(true)} aria-label={`${words.join(", ")}, open activity`}>
            <div className="ring" style={{ ["--p" as string]: pct, width: 28, height: 28 }}><span style={{ color: "var(--ink)" }}>{pct}</span></div>
            <span>{active.length === 1 ? lead.title : words.join(" · ")}</span>
          </button>, slot)}
    </>
  );
}
