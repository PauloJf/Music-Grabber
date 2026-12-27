import { useCallback, useEffect, useRef, useState } from "react";
import { useMusic } from "../lib/music";
import SeekBar from "./SeekBar";
import { Expand, ListIcon, Next, Pause, Play, Prev, Shuffle } from "./icons";
import Menu, { MenuItem } from "./Menu";
import NowPlaying from "./NowPlaying";
import { VolumeControl } from "./Sound";
import QueueList from "./QueueList";
import { CloseButton, Cover } from "./ui";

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

  // Keys, while something is queued and no field has the focus: Space plays or pauses, ←/→ skip 5 s back or on,
  // Shift+←/→ the previous or next track, ↑/↓ the volume (Shift held: the page scrolls as usual), M mutes.
  const keys = useRef(m);
  keys.current = m;
  useEffect(() => {
    if (!on) return;
    const key = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented) return;
      if (el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) || el.closest?.("[role=menu], [role=tablist], [role=radiogroup]"))) return;
      const k = keys.current, s = k.sound;
      const act = (fn: () => void) => { e.preventDefault(); fn(); };
      if (e.key === " " && !(el && /^(BUTTON|A)$/.test(el.tagName))) act(k.toggle);
      else if (e.key === "ArrowRight") act(e.shiftKey ? k.next : () => k.seekBy(5));
      else if (e.key === "ArrowLeft") act(e.shiftKey ? k.prev : () => k.seekBy(-5));
      else if (e.key === "ArrowUp" && !e.shiftKey && document.documentElement.classList.contains("np-open")) act(() => k.setSound({ volume: Math.min(1, s.volume + 0.05), muted: false }));
      else if (e.key === "ArrowDown" && !e.shiftKey && document.documentElement.classList.contains("np-open")) act(() => k.setSound({ volume: Math.max(0, s.volume - 0.05) }));
      else if (e.key === "m" || e.key === "M") act(() => k.setSound({ muted: !s.muted }));
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [on]);
  if (!m.current) return null;
  const t = m.current;

  const openFull = () => { setOpen(false); setFull(true); };
  return (
    <>
      {full && <NowPlaying onClose={closeFull} />}
      {open && (
        <section className="qsheet" role="dialog" aria-label="Play queue">
          <div className="row between" style={{ marginBottom: 6 }}>
            <h2>Play queue</h2>
            <div className="row tight">
              <button className="btn quiet sm" onClick={m.clear}>Clear</button>
              <Menu label="More for the play queue">{({ close }) => <MenuItem onClick={() => { close(); m.resumeElsewhere().catch(() => undefined); }}>Carry on from another device</MenuItem>}</Menu>
              <CloseButton label="Close the play queue" onClick={() => setOpen(false)} />
            </div>
          </div>
          <QueueList />
        </section>
      )}
      <div className="pbar-wrap" role="region" aria-label="Player">
        <SeekBar />
        <div className="playerbar">
          <button className="popen" aria-label="Open the full-screen player" onClick={openFull}>
            <Cover src={t.cover_url} name={t.album || t.title} />
            <span className="pinfo"><span className="t clamp">{t.title}</span><span className="s clamp">{m.loading ? "Loading…" : t.artist}</span></span>
          </button>
          <div className="pctl">
            <button className={`btn quiet icon wide ${m.shuffle ? "on" : ""}`} aria-label="Shuffle" aria-pressed={m.shuffle} onClick={() => m.setShuffle(!m.shuffle)}><Shuffle /></button>
            <button className="btn quiet icon wide" aria-label="Previous" onClick={m.prev}><Prev /></button>
            <button className="btn icon pplay" aria-label={m.playing ? "Pause" : "Play"} onClick={m.toggle}>{m.playing ? <Pause /> : <Play />}</button>
            <button className="btn quiet icon" aria-label="Next" disabled={!m.hasNext} onClick={m.next}><Next /></button>
          </div>
          <div className="pbar-more">
            <VolumeControl compact />
            <button className={`btn quiet icon ${open ? "on" : ""}`} aria-label="Play queue" title="Play queue" aria-expanded={open} onClick={() => setOpen(!open)}><ListIcon /></button>
            <button className="btn quiet icon" aria-label="Full screen" title="Full screen" onClick={openFull}><Expand /></button>
          </div>
        </div>
      </div>
    </>
  );
}
