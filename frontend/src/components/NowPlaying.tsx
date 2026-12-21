import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { get, post } from "../lib/api";
import { useToast } from "../lib/toast";
import { reducedMotion } from "../lib/motion";
import { useFreshCover } from "../lib/covers";
import { useMusic } from "../lib/music";
import type { LyricLine, TrackDetails } from "../lib/types";
import { albumPath, artistPath } from "../pages/LibraryBrowse";
import { ChevronDown, ListIcon, LyricsIcon, Next, Pause, Play, Prev, Heart, Radio, Repeat, RepeatOne, Shuffle, Sliders, Star } from "./icons";
import { SoundPanel, Visualizer, VolumeControl } from "./Sound";
import QueueList from "./QueueList";
import { Cover } from "./ui";
import { AddToPlaylist, DownloadButton, ShareButton } from "./ServerActions";
import type { PlayTrack } from "../lib/music";
import type { Repeat as RepeatMode } from "../lib/sound";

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
type View = "art" | "lyrics" | "next" | "similar";
const REPEAT_NEXT: Record<RepeatMode, RepeatMode> = { off: "all", all: "one", one: "off" };
const REPEAT_SAYS: Record<RepeatMode, string> = { off: "Repeat: off", all: "Repeat: the queue", one: "Repeat: this track" };

/** The player as a full screen: a big cover, who made it, the controls, and the lyrics or what plays next. */
export default function NowPlaying({ onClose }: { onClose: () => void }) {
  const m = useMusic();
  const t = m.current;
  const bg = useFreshCover(t?.cover_url);
  const [view, setView] = useState<View>("art");
  const [leaving, setLeaving] = useState(false);
  const [soundOpen, setSoundOpen] = useState(false);
  const soundShown = useRef(false);
  soundShown.current = soundOpen;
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
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      if (soundShown.current) setSoundOpen(false); else leave.current();
    };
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
  const side: Exclude<View, "art"> = view === "art" ? "lyrics" : view;
  const toggle = (v: View) => setView(view === v ? "art" : v);
  const artistLinks = artists.map((a, i) => (
    <span key={a}>{i > 0 && <span className="muted">, </span>}<Link to={artistPath(a)} onClick={onClose}>{a}</Link></span>
  ));

  return (
    <section className={`np np-v-${view} ${leaving ? "leaving" : ""}`} role="dialog" aria-modal="true" aria-label="Now playing">
      {bg && <div key={bg} className="np-bg" style={{ backgroundImage: `url("${bg}")` }} aria-hidden />}
      <header className="np-top">
        <button ref={closeBtn} className="btn quiet icon" aria-label="Close the full-screen player" onClick={() => leave.current()}><ChevronDown /></button>
        <span className="eyebrow">Now playing{m.queue.length > 1 ? ` · ${m.index + 1} of ${m.queue.length}` : ""}</span>
        <button className={`btn quiet icon ${soundOpen ? "on" : ""}`} aria-label="Sound: volume, equalizer, crossfade" aria-expanded={soundOpen}
          onClick={() => setSoundOpen(!soundOpen)}><Sliders /></button>
      </header>
      {soundOpen && <SoundPanel onClose={() => setSoundOpen(false)} />}

      <div className="np-body">
        <div className="np-main">
          {/* Each keyed child needs its own key: siblings sharing one confuse React, which then keeps old covers. */}
          <div className="np-art" key={`art:${t.path}`}><Cover src={t.cover_url} name={t.album || t.title} size="xl" /></div>
          <Visualizer mode={m.sound.viz} playing={m.playing} />
          <div className="np-meta" key={`meta:${t.path}`}>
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
            <button role="tab" aria-selected={side === "similar"} onClick={() => setView("similar")}>Similar</button>
          </div>
          {side === "lyrics"
            ? <LyricsPane key={view} loading={details.isLoading} failed={details.isError} details={d} time={m.time} seek={m.seek} />
            : side === "similar" ? <SimilarPane path={t.path} onLeave={onClose} />
            : <div className="np-next"><QueueList from={m.index + 1} empty="Nothing after this one." /></div>}
        </div>

        <div className="np-controls">
          <Mine path={t.path} d={d} />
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
            <button className="btn quiet icon" aria-label="Next" disabled={!m.hasNext} onClick={m.next}><Next /></button>
            <button className={`btn quiet icon prep ${m.sound.repeat !== "off" ? "on" : ""}`} aria-label={REPEAT_SAYS[m.sound.repeat]}
              title={REPEAT_SAYS[m.sound.repeat]} aria-pressed={m.sound.repeat !== "off"}
              onClick={() => m.setSound({ repeat: REPEAT_NEXT[m.sound.repeat] })}>
              {m.sound.repeat === "one" ? <RepeatOne /> : <Repeat />}
            </button>
          </div>
          <VolumeControl />
          <div className="np-modes">
            <button className={`btn quiet sm ${view === "lyrics" ? "on" : ""}`} aria-pressed={view === "lyrics"} onClick={() => toggle("lyrics")}>
              <LyricsIcon width={18} height={18} /> Lyrics
            </button>
            <button className={`btn quiet sm ${view === "next" ? "on" : ""}`} aria-pressed={view === "next"} onClick={() => toggle("next")}>
              <ListIcon width={18} height={18} /> Up next
            </button>
            <button className={`btn quiet sm ${view === "similar" ? "on" : ""}`} aria-pressed={view === "similar"} onClick={() => toggle("similar")}>
              <Radio width={18} height={18} /> Similar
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

interface Similar {
  found: boolean; artist: { dz_id: string; name: string } | null;
  related: { dz_id: string; name: string; image_url: string; fans: number | null; in_library: boolean; tracks: number }[];
  tracks: PlayTrack[];
}

/** Songs like this one by your music server's lights (Last.fm, through it), from your library, to play next. */
function ServerRadio({ path }: { path: string }) {
  const m = useMusic();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const go = () => {
    setBusy(true);
    get<{ tracks: PlayTrack[] }>(`/api/player/radio?path=${encodeURIComponent(path)}`)
      .then(({ tracks }) => (tracks.length ? m.playNext(tracks) : toast.push({ kind: "info", text: "Your music server knows no songs like this one that you have" })))
      .catch(() => toast.push({ kind: "err", text: "Your music server's radio isn't available" }))
      .finally(() => setBusy(false));
  };
  return <button className="btn quiet sm" disabled={busy} onClick={go} title="Songs like this one, chosen by your music server">Server radio</button>;
}

/** Artists like this one (Deezer's "fans also like"): yours link to your library and make a radio of your own tracks,
 *  the others link to their Deezer page, where they can be grabbed. */
function SimilarPane({ path, onLeave }: { path: string; onLeave: () => void }) {
  const m = useMusic();
  const q = useQuery({
    queryKey: ["player-similar", path], staleTime: 10 * 60_000, retry: false,
    queryFn: () => get<Similar>(`/api/player/similar?path=${encodeURIComponent(path)}`),
  });
  if (q.isLoading) return <p className="muted np-empty">Looking for similar artists…</p>;
  if (q.isError) return <p className="muted np-empty">Similar artists couldn't be loaded (Deezer may be unreachable).</p>;
  const s = q.data!;
  if (!s.found) return <p className="muted np-empty">This artist couldn't be found on Deezer, so there's nothing to compare.</p>;
  const mine = s.related.filter((r) => r.in_library), others = s.related.filter((r) => !r.in_library);
  const row = (r: Similar["related"][number]) => (
    <li key={r.dz_id} className="item np-sim">
      {r.image_url ? <img className="cover round" src={r.image_url} alt="" loading="lazy" /> : <span className="cover round ph">{r.name.charAt(0)}</span>}
      <Link className="grow clamp" to={r.in_library ? artistPath(r.name) : `/artist/${r.dz_id}`} onClick={onLeave}>{r.name}</Link>
      <span className="muted num">{r.in_library ? `${r.tracks} in library` : "Not in library"}</span>
    </li>
  );
  return (
    <div className="np-next np-similar">
      <div className="row tight" style={{ flexWrap: "wrap" }}>
        <button className="btn sm" disabled={!s.tracks.length} onClick={() => m.playNext(s.tracks)}>
          <Radio width={16} height={16} /> Play similar next{s.tracks.length ? ` (${s.tracks.length})` : ""}
        </button>
        <button className="btn quiet sm" disabled={!s.tracks.length} onClick={() => m.add(s.tracks)}>Add to the end</button>
        <ServerRadio path={path} />
      </div>
      {s.related.length === 0 && <p className="muted np-empty">Deezer knows no artists like {s.artist?.name ?? "this one"}.</p>}
      {mine.length > 0 && <><h3 className="eyebrow">In your library</h3><ol className="list">{mine.map(row)}</ol></>}
      {others.length > 0 && <><h3 className="eyebrow">Not in your library yet</h3><ol className="list">{others.map(row)}</ol></>}
    </div>
  );
}

/** Your star and rating for the track, kept on your music server (stars also shape your suggestions). */
function Mine({ path, d }: { path: string; d?: TrackDetails }) {
  const qc = useQueryClient();
  const toast = useToast();
  if (!d || d.starred == null) return null;
  const rating = d.rating ?? 0;
  const save = (patch: Partial<TrackDetails>, call: () => Promise<unknown>) => {
    const key = ["player-track", path];
    qc.setQueryData(key, { ...d, ...patch });                              // at once; undone if the server says no
    call().catch(() => { qc.setQueryData(key, d); toast.push({ kind: "err", text: "Couldn't save that on your music server" }); });
  };
  const rate = (n: number) => { const v = n === rating ? 0 : n; save({ rating: v }, () => post("/api/player/rate", { path, rating: v })); };
  return (
    <div className="np-mine">
      <button className={`btn quiet icon sm np-heart ${d.starred ? "on" : ""}`} aria-label={d.starred ? "Unstar" : "Star"} aria-pressed={!!d.starred}
        onClick={() => save({ starred: !d.starred }, () => post("/api/player/star", { path, starred: !d.starred }))}>
        <Heart width={20} height={20} />
      </button>
      <AddToPlaylist paths={() => [path]} label="this track" small />
      <ShareButton body={{ kind: "track", path }} label="this track" small />
      <DownloadButton path={path} label="this track" />
      <div className="np-stars" role="radiogroup" aria-label="Rating">
        {[1, 2, 3, 4, 5].map((n) => (
          <button key={n} role="radio" aria-checked={n === rating} className={n <= rating ? "on" : ""}
            aria-label={`${n} star${n > 1 ? "s" : ""}`} title={n === rating ? "Clear the rating" : undefined} onClick={() => rate(n)}>
            <Star width={18} height={18} />
          </button>
        ))}
      </div>
    </div>
  );
}
