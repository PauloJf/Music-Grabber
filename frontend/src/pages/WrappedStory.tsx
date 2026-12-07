import { useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState, type PointerEvent, type ReactNode } from "react";
import { Cover } from "../components/ui";
import { X } from "../components/icons";
import { get } from "../lib/api";
import { useMe } from "../lib/hooks";
import { usePlayer } from "../lib/player";
import type { Wrapped as W, WrappedMedia } from "../lib/types";

// A full-screen story: one card at a time, a progress bar per card, auto-advance, a 30-second Deezer preview of
// your top tracks underneath. Built for a phone first (and the installed app): tap right/left to move, hold to
// pause, swipe down to close; arrows, space and Escape on a keyboard.

/** What each genre spread is called, and what it means (the effective number of genres you played). */
export const GENRE_TYPE: Record<string, [string, string]> = {
  devoted: ["Devoted", "a few genres, and you went deep"],
  curious: ["Curious", "a home base, with regular trips out"],
  explorer: ["Explorer", "lots of genres, none of them in charge"],
  omnivore: ["Omnivore", "a bit of everything, all year"],
};
const SLIDE_MS = 6500;
const PERSONA: Record<string, [string, string]> = {
  morning: ["an early bird", "Most of your plays came before lunch."],
  afternoon: ["an afternoon listener", "The music came on after lunch and stayed on."],
  evening: ["an evening listener", "Your days ended with music."],
  night: ["a night owl", "Most of your plays came after 11 at night."],
};
const n = (v?: number | null) => (v ?? 0).toLocaleString("en-GB");
const day = (iso?: string) => (iso ? new Date(`${iso.slice(0, 10)}T12:00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "long" }) : "");
const when = (range: string, year: number) => (range === "this_year" ? "this year" : range === "year" ? `in ${year}` : "of all time");
const pct = (v: number) => `${Math.round(v * 100)}%`;
const reduced = () => typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

function CountUp({ to, ms = 1600 }: { to: number; ms?: number }) {
  const [v, setV] = useState(reduced() ? to : 0);
  useEffect(() => {
    if (reduced()) { setV(to); return; }
    let raf = 0; const t0 = performance.now();
    const step = (t: number) => { const k = Math.min(1, (t - t0) / ms); setV(Math.round(to * (1 - (1 - k) ** 3))); if (k < 1) raf = requestAnimationFrame(step); };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [to, ms]);
  return <>{n(v)}</>;
}

interface Slide { id: string; tone: "ink" | "signal" | "paper"; track?: number; hold?: boolean; body: ReactNode }

function slides(w: W, media: WrappedMedia | undefined, loading: boolean, start: () => void, again: () => void, close: () => void): Slide[] {
  const photo = (name: string, fallback = "") => media?.artists.find((a) => a.name === name)?.image_url || fallback;
  const cover = (i: number, fallback = "") => w.top_tracks?.[i]?.cover_url || media?.tracks[i]?.cover_url || fallback;
  const out: Slide[] = [];
  const s = w.social;
  out.push({ id: "intro", tone: "ink", hold: true, body: (
    <>
      <div className="st-kicker">Music·Grabber Wrapped</div>
      <h1 className="st-huge">{w.year}</h1>
      <p className="st-lead">{n(w.total_listens)} plays later, here is your year in music.</p>
      <button className="btn primary st-go" disabled={loading} onClick={(e) => { e.stopPropagation(); start(); }}>{loading ? "Finding the songs…" : `Play my ${w.year}`}</button>
      <p className="st-small">Sound on. Tap to move, hold to pause.</p>
    </>) });
  out.push({ id: "minutes", tone: "signal", track: 0, body: (
    <>
      <div className="st-kicker">You listened for</div>
      <div className="st-huge"><CountUp to={w.minutes ?? 0} /></div>
      <p className="st-lead">minutes. That's {((w.minutes ?? 0) / 1440).toLocaleString("en-GB", { maximumFractionDigits: 1 })} days of music, across {n(w.days_listened)} days of the year.</p>
    </>) });
  if (w.first_listen) out.push({ id: "first", tone: "paper", track: 0, body: (
    <>
      <div className="st-kicker">Your year started with</div>
      <h2 className="st-big">{w.first_listen.title}</h2>
      <p className="st-lead">{w.first_listen.artist}</p>
      <p className="st-small">{day(w.first_listen.at)}{w.first_day && w.first_day > `${w.year}-01-07` ? `, the first play ListenBrainz has for ${w.year}` : ""}.</p>
    </>) });
  const lead = w.top_artists?.[0];
  if (lead) out.push({ id: "artist", tone: "ink", track: 0, body: (
    <>
      <div className="st-kicker">Your artist of the year</div>
      <div className="st-photo"><Cover src={photo(lead.name, lead.image_url)} name={lead.name} size="xl" round /></div>
      <h2 className="st-big">{lead.name}</h2>
      <p className="st-lead">{n(lead.plays)} plays, {n(lead.minutes)} minutes.</p>
    </>) });
  if (s?.fan) {
    const f = s.fan;
    out.push({ id: "fan", tone: "signal", track: 0, body: f.rank ? (
      <>
        <div className="st-kicker">Biggest fan</div>
        <div className="st-huge">#{f.rank}</div>
        <p className="st-lead">You were <b>{f.name}</b>'s number {f.rank} listener on ListenBrainz {when(f.range, w.year)}, out of {n(f.listeners)}.</p>
      </>) : (
      <>
        <div className="st-kicker">Biggest fan</div>
        <div className="st-huge">{pct(f.share ?? 0)}</div>
        <p className="st-lead">of every <b>{f.name}</b> play on ListenBrainz {when(f.range, w.year)} was yours, among {n(f.listeners)} listeners.</p>
      </>) });
  }
  if ((w.top_artists?.length ?? 0) > 1) out.push({ id: "artists", tone: "paper", track: 1, body: (
    <>
      <div className="st-kicker">Your top artists</div>
      <ol className="st-rank">{w.top_artists!.slice(0, 5).map((a, i) => (
        <li key={a.name} style={{ animationDelay: `${0.15 + i * 0.12}s` }}><span className="st-n">{i + 1}</span><Cover src={photo(a.name, a.image_url)} name={a.name} round /><b className="clamp">{a.name}</b><span className="st-c">{n(a.plays)}</span></li>))}
      </ol>
    </>) });
  const more = w.more;
  const disc = more?.discoveries && !more.discoveries.pending ? more.discoveries : null;
  if (disc && disc.new_artists > 0) out.push({ id: "discoveries", tone: "ink", track: 1, body: (
    <>
      <div className="st-kicker">New to you</div>
      <div className="st-huge"><CountUp to={disc.new_artists} /></div>
      <p className="st-lead">artists you'd never played before {w.year}.{disc.top[0] ? <> The biggest find: <b>{disc.top[0].name}</b>, {n(disc.top[0].plays)} plays.</> : null}</p>
    </>) });
  const top = w.top_tracks?.[0];
  if (top) out.push({ id: "track", tone: "signal", track: 0, body: (
    <>
      <div className="st-kicker">Your song of the year</div>
      <div className="st-photo sq"><Cover src={cover(0)} name={top.title} size="xl" /></div>
      <h2 className="st-big">{top.title}</h2>
      <p className="st-lead">{top.artist} · {n(top.plays)} plays</p>
    </>) });
  if (w.on_repeat && w.on_repeat.plays > 2) out.push({ id: "repeat", tone: "ink", track: 0, body: (
    <>
      <div className="st-kicker">On repeat</div>
      <div className="st-huge">{w.on_repeat.plays}×</div>
      <p className="st-lead"><b>{w.on_repeat.title}</b> by {w.on_repeat.artist}, all on {day(w.on_repeat.date)}.</p>
    </>) });
  if ((w.top_tracks?.length ?? 0) > 1) out.push({ id: "tracks", tone: "paper", track: 2, body: (
    <>
      <div className="st-kicker">Your top songs</div>
      <ol className="st-rank">{w.top_tracks!.slice(0, 5).map((t, i) => (
        <li key={`${t.title}-${t.artist}`} style={{ animationDelay: `${0.15 + i * 0.12}s` }}><span className="st-n">{i + 1}</span><Cover src={cover(i)} name={t.title} /><span className="clamp"><b>{t.title}</b><br /><small>{t.artist}</small></span><span className="st-c">{n(t.plays)}</span></li>))}
      </ol>
    </>) });
  const album = w.top_albums?.[0];
  if (album) out.push({ id: "album", tone: "ink", track: 2, body: (
    <>
      <div className="st-kicker">The album you came back to</div>
      <div className="st-photo sq"><Cover src={album.cover_url} name={album.title} size="xl" /></div>
      <h2 className="st-big">{album.title}</h2>
      <p className="st-lead">{album.artist} · {n(album.plays)} plays</p>
    </>) });
  if ((w.top_albums?.length ?? 0) > 1) out.push({ id: "albums", tone: "paper", track: 2, body: (
    <>
      <div className="st-kicker">Your top albums</div>
      <ol className="st-rank">{w.top_albums!.slice(0, 5).map((a, i) => (
        <li key={`${a.title}-${a.artist}`} style={{ animationDelay: `${0.15 + i * 0.12}s` }}><span className="st-n">{i + 1}</span><Cover src={a.cover_url} name={a.title} /><span className="clamp"><b>{a.title}</b><br /><small>{a.artist}</small></span><span className="st-c">{n(a.plays)}</span></li>))}
      </ol>
    </>) });
  if (more?.sonic) out.push({ id: "sonic", tone: "signal", track: 2, body: (
    <>
      <div className="st-kicker">Your sonic age</div>
      <div className="st-huge"><CountUp to={more.sonic.age} /></div>
      <p className="st-lead">Your music sounds like you were 18 in {more.sonic.median_year}. Mostly the {more.sonic.decades[0]?.name}.</p>
    </>) });
  if (more?.genres) out.push({ id: "genres", tone: "ink", track: 3, body: (
    <>
      <div className="st-kicker">{n(more.genres.count)} genres</div>
      <h2 className="st-big">You're {/^[AEIOU]/.test(GENRE_TYPE[more.genres.type][0]) ? "an" : "a"} {GENRE_TYPE[more.genres.type][0]}.</h2>
      <p className="st-lead">{GENRE_TYPE[more.genres.type][1]}: mostly {more.genres.top.slice(0, 3).map((g) => g.name).join(", ")}.</p>
    </>) });
  if (more?.languages && more.languages.count > 0) out.push({ id: "languages", tone: "paper", track: 3, body: (
    <>
      <div className="st-kicker">Sung in</div>
      <div className="st-huge"><CountUp to={more.languages.count} /></div>
      <p className="st-lead">{more.languages.count === 1 ? "language" : "languages"}: {more.languages.top.slice(0, 3).map((l) => `${l.name} ${pct(l.share)}`).join(", ")}.</p>
    </>) });
  if (more?.places && more.places.top[0]) out.push({ id: "places", tone: "signal", track: 3, body: (
    <>
      <div className="st-kicker">Your music is from</div>
      <h2 className="st-big">{more.places.top[0].name}</h2>
      <p className="st-lead">{pct(more.places.top[0].share)} of it, and {n(more.places.count - 1)} other places{more.places.top[1] ? `, ${more.places.top[1].name} next` : ""}.</p>
    </>) });
  if (w.hours && w.daypart) {
    const [who, why] = PERSONA[w.daypart] ?? ["a listener", ""];
    const peak = Math.max(1, ...w.hours);
    out.push({ id: "time", tone: "signal", track: 3, body: (
      <>
        <div className="st-kicker">When you listen</div>
        <h2 className="st-big">You're {who}.</h2>
        <div className="st-hours" aria-hidden>{w.hours.map((v, h) => <i key={h} className={h === w.peak_hour ? "on" : ""} style={{ height: `${Math.max(3, (v / peak) * 100)}%`, animationDelay: `${h * 0.03}s` }} />)}</div>
        <p className="st-lead">{why} Your busiest hour was {String(w.peak_hour).padStart(2, "0")}:00, your busiest day of the week {w.peak_weekday}.</p>
      </>) });
  }
  if (w.streak) out.push({ id: "records", tone: "paper", track: 3, body: (
    <>
      <div className="st-kicker">Small records</div>
      <div className="st-facts">
        <div><b>{n(w.streak.days)}</b><span>days in a row with music{w.streak.days > 1 ? `, ${day(w.streak.start)} to ${day(w.streak.end)}` : ""}</span></div>
        {w.busiest_day && <div><b>{n(w.busiest_day.plays)}</b><span>plays on {day(w.busiest_day.date)}, your busiest day</span></div>}
        <div><b>{n(w.artists)}</b><span>artists, {n(w.tracks)} songs, {n(w.albums)} albums</span></div>
        {more?.sessions && <div><b>{n(more.sessions.longest_minutes)}</b><span>minutes of music without a break on {day(more.sessions.longest_date)}</span></div>}
      </div>
    </>) });
  const twin = s?.similar_users?.[0];
  const near = s?.household?.[0];
  if (twin || near) out.push({ id: "soulmate", tone: "ink", track: 4, body: (
    <>
      <div className="st-kicker">Your taste twin</div>
      {near && <>
        <h2 className="st-big">{near.account}</h2>
        <p className="st-lead">{pct(near.similarity)} the same taste as you here{near.shared.length ? `: you both played ${near.shared.join(", ")}` : ""}.</p>
      </>}
      {more?.soulmate && !near && <p className="st-small">They'd play you <b>{more.soulmate.title}</b> by {more.soulmate.artist}: their favourite you haven't heard.</p>}
      {twin && <p className={near ? "st-small" : "st-lead"}>{near ? "Out in the world, " : ""}ListenBrainz says your closest listener is <b><a href={`https://listenbrainz.org/user/${encodeURIComponent(twin.user_name)}/`} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}>{twin.user_name}</a></b> ({pct(twin.similarity)} alike).</p>}
    </>) });
  if (w.grabber.filed || w.grabber.plays) out.push({ id: "grabber", tone: "signal", track: 4, body: (
    <>
      <div className="st-kicker">Music Grabber's part</div>
      <div className="st-huge"><CountUp to={w.grabber.filed} /></div>
      <p className="st-lead">tracks filed in {w.year}. You played the ones it grabbed {n(w.grabber.plays)} times{w.grabber.top_tracks ? `, and ${w.grabber.top_tracks} of your top ${w.top_tracks?.length ?? 10} came through it` : ""}.</p>
    </>) });
  out.push({ id: "summary", tone: "paper", track: 0, hold: true, body: (
    <div className="st-sum">
      <div className="st-kicker">My {w.year} in music</div>
      <div className="st-sum-grid">
        <div><small>Top artists</small><ol>{(w.top_artists ?? []).slice(0, 5).map((a) => <li key={a.name} className="clamp">{a.name}</li>)}</ol></div>
        <div><small>Top songs</small><ol>{(w.top_tracks ?? []).slice(0, 5).map((t) => <li key={t.title + t.artist} className="clamp">{t.title}</li>)}</ol></div>
        <div><small>Minutes</small><b>{n(w.minutes)}</b></div>
        <div><small>Listener type</small><b>{(PERSONA[w.daypart ?? ""] ?? ["a listener"])[0].replace(/^an? /, "")}</b></div>
      </div>
      <div className="row" style={{ justifyContent: "center", marginTop: 18 }}>
        <button className="btn" onClick={(e) => { e.stopPropagation(); again(); }}>Watch again</button>
        <button className="btn primary" onClick={(e) => { e.stopPropagation(); close(); }}>Done</button>
      </div>
    </div>) });
  return out;
}

export default function WrappedStory({ w, onClose }: { w: W; onClose: () => void }) {
  const me = useMe();
  const shared = usePlayer();
  const media = useQuery({ queryKey: ["wrapped", w.year, "media"], queryFn: () => get<WrappedMedia>(`/api/wrapped/${w.year}/media`), staleTime: 6 * 3600_000 });
  const [i, setI] = useState(0);
  const [paused, setPaused] = useState(false);
  const [muted, setMuted] = useState(false);
  const [started, setStarted] = useState(false);
  const audio = useRef<HTMLAudioElement | null>(null);
  const hold = useRef<{ x: number; y: number; t: number; timer?: number } | null>(null);
  const root = useRef<HTMLDivElement | null>(null);

  const stopAudio = useCallback(() => { audio.current?.pause(); }, []);
  const close = useCallback(() => { stopAudio(); onClose(); }, [onClose, stopAudio]);
  const start = useCallback(() => {
    shared.stop();
    if (!audio.current) audio.current = new Audio();
    audio.current.volume = (me.data?.user.prefs.preview_volume ?? 1) * 0.8;
    audio.current.loop = true;
    // Unlock audio inside the tap (iOS plays only from a user gesture; later src changes on the same element work).
    const first = media.data?.tracks.find((t) => t.preview_url)?.preview_url;
    if (first && !muted) { audio.current.src = first; audio.current.play().catch(() => undefined); }
    setStarted(true); setI(1);
  }, [shared, me.data, media.data, muted]);
  const loading = media.isLoading;
  const list = useMemo(() => slides(w, media.data, loading, start, () => { setI(1); setPaused(false); }, close), [w, media.data, loading, start, close]);
  const cur = list[Math.min(i, list.length - 1)];
  // The card's song, or the first one with a preview when it has none.
  const tracks = media.data?.tracks ?? [];
  const playing = cur.track == null ? undefined : (tracks[cur.track]?.preview_url ? tracks[cur.track] : tracks.find((t) => t.preview_url));
  const next = useCallback(() => setI((v) => (v === 0 ? v : Math.min(v + 1, list.length - 1))), [list.length]);
  const prev = useCallback(() => setI((v) => Math.max(v - 1, started ? 1 : 0)), [started]);

  // Advance on a timer unless paused, on the intro, or on the last card.
  useEffect(() => {
    if (paused || cur.hold) return;
    const t = window.setTimeout(next, SLIDE_MS);
    return () => window.clearTimeout(t);
  }, [i, paused, cur.hold, next]);

  // The card's song (a 30-second preview, looped), only when it changes.
  useEffect(() => {
    const a = audio.current;
    if (!a || !started) return;
    const url = playing?.preview_url ?? "";
    if (muted || paused || !url) { a.pause(); return; }
    if (a.src !== url) a.src = url;
    a.play().catch(() => undefined);
  }, [playing, started, muted, paused]);

  // Leaving the app (or the tab) pauses; Escape, arrows and space work on a keyboard.
  useEffect(() => {
    const vis = () => { if (document.hidden) setPaused(true); };
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") close();
      else if (e.key === "ArrowRight") next();
      else if (e.key === "ArrowLeft") prev();
      else if (e.key === " ") { e.preventDefault(); if (i === 0) start(); else setPaused((p) => !p); }
    };
    document.addEventListener("visibilitychange", vis);
    window.addEventListener("keydown", key);
    const body = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    root.current?.focus();
    return () => { document.removeEventListener("visibilitychange", vis); window.removeEventListener("keydown", key); document.body.style.overflow = body; };
  }, [close, next, prev, start, i]);
  useEffect(() => () => { audio.current?.pause(); }, []);

  const down = (e: PointerEvent) => {
    if ((e.target as HTMLElement).closest("button, a")) return;
    hold.current = { x: e.clientX, y: e.clientY, t: Date.now(), timer: window.setTimeout(() => setPaused(true), 220) };
  };
  const up = (e: PointerEvent) => {
    const h = hold.current; hold.current = null;
    if (!h) return;
    window.clearTimeout(h.timer);
    if (e.clientY - h.y > 90) { close(); return; }                        // swipe down
    if (Date.now() - h.t > 220) { setPaused(false); return; }             // a hold just pauses
    if (i === 0) return;
    const w0 = (e.currentTarget as HTMLElement).clientWidth;
    if (e.clientX < w0 * 0.3) prev(); else next();
  };

  return (
    <div ref={root} className={`st ${cur.tone}`} role="dialog" aria-modal="true" aria-label={`Your ${w.year} Wrapped`} tabIndex={-1}
      onPointerDown={down} onPointerUp={up} onPointerCancel={() => { hold.current = null; setPaused(false); }}>
      <div className="st-top">
        <div className="st-bars">{list.slice(1).map((s, k) => (
          <span key={s.id} className={k + 1 < i ? "done" : k + 1 === i ? `now ${paused || cur.hold ? "paused" : ""}` : ""}>
            <i style={k + 1 === i ? { animationDuration: `${SLIDE_MS}ms` } : undefined} key={k + 1 === i ? `${i}` : undefined} />
          </span>))}
        </div>
        <div className="row tight">
          {started && <button className="st-btn" aria-label={muted ? "Sound on" : "Sound off"} aria-pressed={muted} onClick={() => setMuted(!muted)}>{muted ? "♪̸" : "♪"}</button>}
          <button className="st-btn" aria-label="Close" onClick={close}><X width={20} height={20} /></button>
        </div>
      </div>
      <section key={cur.id} className="st-slide" aria-live="polite">{cur.body}</section>
      {started && playing && !muted && <div className="st-now">♪ {playing.title} · {playing.artist}</div>}
    </div>
  );
}
