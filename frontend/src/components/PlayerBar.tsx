import { useCallback, useEffect, useState } from "react";
import { fmtDuration } from "../lib/hooks";
import { useMusic } from "../lib/music";
import { Expand, ListIcon, Next, Pause, Play, Prev, Shuffle, X } from "./icons";
import NowPlaying from "./NowPlaying";
import { Cover, Eq } from "./ui";

/** The library player: a bar above the tab bar while something is queued, the queue as a sheet, and a full screen. */
export default function PlayerBar() {
  const m = useMusic();
  const [open, setOpen] = useState(false);
  const [full, setFull] = useState(false);
  const closeFull = useCallback(() => setFull(false), []);
  const on = !!m.current;
  useEffect(() => {
    document.body.classList.toggle("has-player", on);
    return () => document.body.classList.remove("has-player");
  }, [on]);
  useEffect(() => { if (!on) { setOpen(false); setFull(false); } }, [on]);
  if (!m.current) return null;
  const t = m.current;
  const total = m.duration || (t.duration_ms ?? 0) / 1000;

  return (
    <>
      {full && <NowPlaying onClose={closeFull} />}
      {open && (
        <section className="qsheet" role="dialog" aria-label="Play queue">
          <div className="row" style={{ justifyContent: "space-between", marginBottom: 6 }}>
            <h2 style={{ margin: 0 }}>Queue</h2>
            <div className="row tight">
              <button className="btn quiet sm" onClick={m.clear}>Clear</button>
              <button className="btn quiet icon sm" aria-label="Close the queue" onClick={() => setOpen(false)}><X width={16} height={16} /></button>
            </div>
          </div>
          <ol className="list">
            {m.queue.map((q, i) => (
              <li key={`${i}:${q.path}`} className={`item qitem ${i === m.index ? "now" : ""}`}>
                <span className="ord">{i === m.index ? <Eq playing={m.playing} /> : i + 1}</span>
                <button className="qjump" aria-label={`Play ${q.title}`} aria-current={i === m.index ? "true" : undefined} onClick={() => m.jump(i)}>
                  <span className="t clamp">{q.title}</span>
                  <span className="s clamp">{[q.artist, q.album].filter(Boolean).join(" · ")}</span>
                </button>
                <button className="btn quiet icon sm" aria-label={`Remove ${q.title} from the queue`} onClick={() => m.remove(i)}><X width={14} height={14} /></button>
              </li>
            ))}
          </ol>
        </section>
      )}
      <div className="pbar-wrap" role="region" aria-label="Player">
        <input className="pseek" type="range" min={0} max={Math.max(1, total)} step={1} value={Math.min(m.time, total || m.time)}
          aria-label="Seek" aria-valuetext={`${fmtDuration(m.time * 1000)} of ${fmtDuration(total * 1000)}`}
          onChange={(e) => m.seek(Number(e.target.value))} />
        <div className="playerbar">
          <button className="popen" aria-label="Open the full-screen player" onClick={() => { setOpen(false); setFull(true); }}>
            <Cover src={t.cover_url} name={t.album || t.title} />
            <span className="pinfo" key={t.path}>
              <span className="t clamp">{t.title}</span>
              <span className="s clamp">{t.artist}{m.loading ? " · loading…" : ""}</span>
            </span>
          </button>
          <div className="pctl">
            <button className={`btn quiet icon sm pshuf ${m.shuffle ? "on" : ""}`} aria-label="Shuffle" aria-pressed={m.shuffle} onClick={() => m.setShuffle(!m.shuffle)}><Shuffle width={18} height={18} /></button>
            <button className="btn quiet icon sm" aria-label="Previous" onClick={m.prev}><Prev width={18} height={18} /></button>
            <button className="btn icon pplay" aria-label={m.playing ? "Pause" : "Play"} onClick={m.toggle}>{m.playing ? <Pause key="pause" className="pop" /> : <Play key="play" className="pop" />}</button>
            <button className="btn quiet icon sm" aria-label="Next" disabled={m.index + 1 >= m.queue.length} onClick={m.next}><Next width={18} height={18} /></button>
            <button className="btn quiet icon sm" aria-label="Queue" aria-expanded={open} onClick={() => setOpen(!open)}><ListIcon width={18} height={18} /></button>
            <button className="btn quiet icon sm pfull" aria-label="Full screen" onClick={() => { setOpen(false); setFull(true); }}><Expand width={18} height={18} /></button>
          </div>
        </div>
      </div>
    </>
  );
}
