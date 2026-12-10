import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { get } from "../lib/api";
import { reducedMotion } from "../lib/motion";
import { useMusic } from "../lib/music";
import type { LyricLine, TrackDetails } from "../lib/types";
import { albumPath, artistPath } from "../pages/LibraryBrowse";
import { ChevronDown, ListIcon, LyricsIcon, Next, Pause, Play, Prev, Shuffle } from "./icons";
import { Cover } from "./ui";

/** m:ss, and 0:00 for nothing yet (the bar's times count from zero). */
export const clock = (sec: number) => {
  const s = Math.max(0, Math.floor(sec || 0));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
};

/** The synced line being sung at `time`: the last one that has started (a hair early reads better), or -1. */
export function activeLine(lines: LyricLine[], time: number): number {
  let at = -1;
  for (let i = 0; i < lines.length; i++) {
    const t = lines[i].t;
    if (t == null || t > time + 0.25) break;
    at = i;
  }
  return at;
}

/** What the screen shows besides the controls. On a desktop the cover is always there and the side shows the lyrics
 * (for "art" too) or the queue; on a phone "art" is the cover alone, the others a small cover over the lyrics or queue. */
type View = "art" | "lyrics" | "next";

/** The player as a full screen: a big cover, who made it, the controls, and the lyrics or what plays next. */
export default function NowPlaying({ onClose }: { onClose: () => void }) {
  const m = useMusic();
  const t = m.current;
  const [view, setView] = useState<View>("art");
  const [leaving, setLeaving] = useState(false);
  const leave = useRef(onClose);
  leave.current = () => {                              // slide away, then go (at once when motion is reduced)
    if (reducedMotion()) { onClose(); return; }
    setLeaving(true);
    window.setTimeout(onClose, 200);
  };
  const closeBtn = useRef<HTMLButtonElement>(null);
  const details = useQuery({
    queryKey: ["player-track", t?.path], enabled: !!t,
    queryFn: () => get<TrackDetails>(`/api/player/track?path=${encodeURIComponent(t!.path)}`),
    staleTime: Infinity, retry: false,
  });

  useEffect(() => {
    closeBtn.current?.focus();
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") leave.current(); };
    window.addEventListener("keydown", key);
    document.documentElement.classList.add("np-open");
    return () => { window.removeEventListener("keydown", key); document.documentElement.classList.remove("np-open"); };
  }, [onClose]);

  if (!t) return null;
  const d = details.data?.path === t.path ? details.data : undefined;
  const total = m.duration || (t.duration_ms ?? 0) / 1000;
  const artists = d?.artists.length ? d.artists : [t.artist].filter(Boolean);
  const owner = d?.album_artist || artists[0] || t.artist;
  const upNext = m.queue.slice(m.index + 1);
  const side: Exclude<View, "art"> = view === "next" ? "next" : "lyrics";
  const toggle = (v: View) => setView(view === v ? "art" : v);
  const artistLinks = artists.map((a, i) => (
    <span key={a}>{i > 0 && <span className="muted">, </span>}<Link to={artistPath(a)} onClick={onClose}>{a}</Link></span>
  ));

  return (
    <section className={`np np-v-${view} ${leaving ? "leaving" : ""}`} role="dialog" aria-modal="true" aria-label="Now playing">
      {t.cover_url && <div key={t.cover_url} className="np-bg" style={{ backgroundImage: `url("${t.cover_url}")` }} aria-hidden />}
      <header className="np-top">
        <button ref={closeBtn} className="btn quiet icon" aria-label="Close the full-screen player" onClick={() => leave.current()}><ChevronDown /></button>
        <span className="eyebrow">Now playing{m.queue.length > 1 ? ` · ${m.index + 1} of ${m.queue.length}` : ""}</span>
        <span style={{ width: 40 }} />
      </header>

      <div className="np-body">
        <div className="np-main">
          <div className="np-art" key={t.path}><Cover src={t.cover_url} name={t.album || t.title} size="xl" /></div>
          <div className="np-meta" key={t.path}>
            <h1 className="np-title wrap">{t.title}</h1>
            <p className="np-artists">{artistLinks}</p>
            {t.album && (
              <p className="np-album muted">
                <Link to={albumPath(owner, t.album)} onClick={onClose}>{t.album}</Link>
                {d?.year ? <> · <span className="num">{d.year}</span></> : null}
              </p>
            )}
          </div>
        </div>

        <div className="np-mini" aria-hidden={view === "art" ? true : undefined}>
          <button className="np-mini-art" aria-label="Show the cover" onClick={() => setView("art")}>
            <Cover src={t.cover_url} name={t.album || t.title} />
          </button>
          <div className="np-mini-t" key={t.path}>
            <div className="t clamp">{t.title}</div>
            <div className="s clamp">{artists.join(", ")}</div>
          </div>
        </div>

        <div className="np-side">
          <div className="seg" role="tablist" aria-label="Show">
            <button role="tab" aria-selected={side === "lyrics"} onClick={() => setView("lyrics")}>Lyrics</button>
            <button role="tab" aria-selected={side === "next"} onClick={() => setView("next")}>Up next{upNext.length ? ` (${upNext.length})` : ""}</button>
          </div>
          {side === "lyrics"
            ? <LyricsPane key={view} loading={details.isLoading} failed={details.isError} details={d} time={m.time} seek={m.seek} />
            : (
              <ol className="list np-next">
                {upNext.length === 0 && <li className="muted np-empty">Nothing after this one.</li>}
                {upNext.map((q, j) => {
                  const i = m.index + 1 + j;
                  return (
                    <li key={`${i}:${q.path}`} className="item qitem">
                      <span className="ord">{j + 1}</span>
                      <button className="qjump" aria-label={`Play ${q.title}`} onClick={() => m.jump(i)}>
                        <span className="t clamp">{q.title}</span>
                        <span className="s clamp">{[q.artist, q.album].filter(Boolean).join(" · ")}</span>
                      </button>
                      <span />
                    </li>
                  );
                })}
              </ol>
            )}
        </div>

        <div className="np-controls">
          <div className="np-seek">
            <input className="pseek" type="range" min={0} max={Math.max(1, total)} step={1} value={Math.min(m.time, total || m.time)}
              aria-label="Seek" aria-valuetext={`${clock(m.time)} of ${clock(total)}`}
              onChange={(e) => m.seek(Number(e.target.value))} />
            <div className="np-times num"><span>{clock(m.time)}</span><span>{m.loading ? "loading…" : clock(total)}</span></div>
          </div>
          <div className="np-ctl">
            <button className={`btn quiet icon pshuf ${m.shuffle ? "on" : ""}`} aria-label="Shuffle" aria-pressed={m.shuffle} onClick={() => m.setShuffle(!m.shuffle)}><Shuffle /></button>
            <button className="btn quiet icon" aria-label="Previous" onClick={m.prev}><Prev /></button>
            <button className="btn icon np-play" aria-label={m.playing ? "Pause" : "Play"} onClick={m.toggle}>{m.playing ? <Pause key="pause" className="pop" /> : <Play key="play" className="pop" />}</button>
            <button className="btn quiet icon" aria-label="Next" disabled={m.index + 1 >= m.queue.length} onClick={m.next}><Next /></button>
            <span style={{ width: 40 }} />
          </div>
          <div className="np-modes">
            <button className={`btn quiet sm ${view === "lyrics" ? "on" : ""}`} aria-pressed={view === "lyrics"} onClick={() => toggle("lyrics")}>
              <LyricsIcon width={18} height={18} /> Lyrics
            </button>
            <button className={`btn quiet sm ${view === "next" ? "on" : ""}`} aria-pressed={view === "next"} onClick={() => toggle("next")}>
              <ListIcon width={18} height={18} /> Up next
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}

function LyricsPane({ loading, failed, details, time, seek }:
  { loading: boolean; failed: boolean; details?: TrackDetails; time: number; seek: (s: number) => void }) {
  const box = useRef<HTMLDivElement>(null);
  const ly = details?.lyrics;
  const lines = useMemo(() => ly?.lines ?? [], [ly]);
  const at = ly?.synced ? activeLine(lines, time) : -1;

  // Keep the line being sung in the middle of the box (the box scrolls, never the page): at once when the lyrics
  // appear, smoothly after that.
  const shown = useRef(false);
  useEffect(() => {
    const el = box.current, line = el?.querySelector<HTMLElement>(`[data-line="${at}"]`);
    if (!el || !line || typeof el.scrollTo !== "function") return;
    el.scrollTo({ top: line.offsetTop - el.clientHeight / 2 + line.clientHeight / 2, behavior: shown.current ? "smooth" : "auto" });
    shown.current = true;
  }, [at]);

  if (loading) return <p className="muted np-empty">Looking for the lyrics…</p>;
  if (failed) return <p className="muted np-empty">The lyrics couldn't be loaded.</p>;
  if (ly?.instrumental) return <p className="muted np-empty">An instrumental: no lyrics.</p>;
  if (!ly || !lines.length) return <p className="muted np-empty">No lyrics for this track.</p>;
  return (
    <div ref={box} className={`np-lyrics ${ly.synced ? "synced" : ""}`} aria-label="Lyrics">
      {lines.map((l, i) => ly.synced && l.t != null
        ? <button key={i} data-line={i} className={`np-line ${i === at ? "now" : i < at ? "past" : ""}`}
            aria-current={i === at ? "true" : undefined} onClick={() => seek(l.t!)}>{l.text || "♪"}</button>
        : <p key={i} data-line={i} className="np-line">{l.text || " "}</p>)}
      <p className="np-src muted">Lyrics: {ly.source === "lrclib" ? "LRCLIB" : "your music server"}</p>
    </div>
  );
}
