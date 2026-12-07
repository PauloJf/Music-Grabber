import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { ApiError, get, post } from "./api";
import { useToast } from "./toast";

// The library player: one <audio> playing a queue of your own tracks through the Subsonic server (the API relays
// the stream from a signed link and scrobbles the plays). Previews and this player pause each other.

export interface PlayTrack { path: string; title: string; artist: string; album: string; duration_ms: number | null; cover_url?: string }

interface Music {
  queue: PlayTrack[]; index: number; current: PlayTrack | null;
  playing: boolean; loading: boolean; time: number; duration: number; shuffle: boolean;
  play: (tracks: PlayTrack[], start?: number, opts?: { shuffle?: boolean }) => void;
  add: (tracks: PlayTrack[]) => void;
  toggle: () => void; next: () => void; prev: () => void; seek: (sec: number) => void;
  jump: (i: number) => void; remove: (i: number) => void; clear: () => void;
  setShuffle: (on: boolean) => void; shuffleAll: () => Promise<void>;
}
const Ctx = createContext<Music | null>(null);

/** Previews and the library player share the speakers: whoever starts tells the other to stop. */
export const AUDIO_EVENT = "mg:audio";
export const claimAudio = (who: "music" | "preview") => window.dispatchEvent(new CustomEvent(AUDIO_EVENT, { detail: who }));

const REFILL_AT = 5;            // Shuffle all fetches more when this few tracks are left
const BATCH = 100;
const MAX_SKIPS = 3;            // consecutive tracks that would not play before the player gives up

export function shuffled<T>(xs: T[], rnd: () => number = Math.random): T[] {
  const a = [...xs];
  for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(rnd() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; }
  return a;
}

/** The part a listen must reach to count (as Last.fm and ListenBrainz do): half the track, at most four minutes. */
export const scrobbleAt = (duration: number) => Math.min(240, (duration || 0) / 2);

export function MusicProvider({ children }: { children: ReactNode }) {
  const toast = useToast();
  const audio = useRef<HTMLAudioElement | null>(null);
  const [queue, setQueue] = useState<PlayTrack[]>([]);
  const [original, setOriginal] = useState<PlayTrack[] | null>(null);      // the order before Shuffle, to undo it
  const [index, setIndex] = useState(-1);
  const [playing, setPlaying] = useState(false);
  const [loading, setLoading] = useState(false);
  const [time, setTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [refill, setRefill] = useState(false);                              // Shuffle all keeps going
  const skips = useRef(0);
  const token = useRef(0);                                                  // which track a stream link is for
  const scrobbled = useRef(false);
  const current = index >= 0 && index < queue.length ? queue[index] : null;
  const state = useRef({ queue, index, refill });
  state.current = { queue, index, refill };

  const hasSrc = useRef(false);
  const advance = useRef<() => void>(() => undefined);

  /** The <audio>, made on the first play (pages that never play make none). */
  const el = useCallback(() => {
    if (audio.current) return audio.current;
    const a = new Audio();
    audio.current = a;
    const on = (ev: string, fn: () => void) => a.addEventListener(ev, fn);
    on("playing", () => {
      setPlaying(true); setLoading(false); skips.current = 0;
      const t = state.current.queue[state.current.index];
      if (t && a.currentTime < 1) post("/api/player/scrobble", { path: t.path, submission: false }).catch(() => undefined);
    });
    on("pause", () => setPlaying(false));
    on("waiting", () => setLoading(true));
    on("durationchange", () => setDuration(Number.isFinite(a.duration) ? a.duration : 0));
    on("timeupdate", () => {
      setTime(a.currentTime);
      const t = state.current.queue[state.current.index];
      const need = scrobbleAt(a.duration || (t?.duration_ms ?? 0) / 1000);
      if (t && !scrobbled.current && need > 0 && a.currentTime >= need) {
        scrobbled.current = true;
        post("/api/player/scrobble", { path: t.path, submission: true }).catch(() => undefined);
      }
    });
    on("ended", () => advance.current());
    on("error", () => { if (hasSrc.current) { setLoading(false); if (++skips.current < MAX_SKIPS) advance.current(); } });
    return a;
  }, []);

  // A track starts only when asked to (play, next, previous, jump, or the one after a removed current track); editing
  // the queue around it never restarts it.
  const [playId, setPlayId] = useState(0);
  const go = useCallback((i: number) => { setIndex(i); setPlayId((n) => n + 1); }, []);
  const stop = useCallback(() => {
    token.current++;
    audio.current?.pause(); hasSrc.current = false;
    setPlaying(false); setLoading(false); setTime(0); setDuration(0);
  }, []);

  const next = useCallback(() => {
    const { queue: q, index: i } = state.current;
    if (i + 1 < q.length) go(i + 1);
    else { audio.current?.pause(); setPlaying(false); }
  }, [go]);
  advance.current = next;
  const prev = useCallback(() => {
    const a = audio.current;
    if (a && (a.currentTime > 3 || state.current.index <= 0)) a.currentTime = 0;
    else if (state.current.index > 0) go(state.current.index - 1);
  }, [go]);

  // Get the current track's signed stream link and play it.
  useEffect(() => {
    if (!playId) return;
    const path = state.current.queue[state.current.index]?.path;
    if (!path) { stop(); return; }
    const a = el();
    const mine = ++token.current;
    scrobbled.current = false;
    setLoading(true); setTime(0); setDuration(0);
    post<{ url: string }>("/api/player/stream", { path })
      .then(({ url }) => {
        if (mine !== token.current) return;
        claimAudio("music");
        a.src = url;
        hasSrc.current = true;
        return a.play();
      })
      .catch((e) => {
        if (mine !== token.current) return;
        setLoading(false); setPlaying(false);
        if (e instanceof DOMException && e.name === "NotAllowedError") return;      // autoplay refused: press play
        const why = e instanceof ApiError && e.code === "not_on_server" ? "isn't in Navidrome yet" : "couldn't be played";
        toast.push({ kind: "err", text: `“${state.current.queue[state.current.index]?.title ?? "This track"}” ${why}` });
        if (++skips.current < MAX_SKIPS) next();
      });
  }, [playId, el, next, stop, toast]);

  // Shuffle all: fetch more before the queue runs out.
  useEffect(() => {
    if (!refill || index < 0 || queue.length - index > REFILL_AT) return;
    let gone = false;
    get<{ tracks: PlayTrack[] }>(`/api/player/random?n=${BATCH}`).then(({ tracks }) => {
      if (gone) return;
      setQueue((q) => { const have = new Set(q.map((t) => t.path)); return [...q, ...tracks.filter((t) => !have.has(t.path))]; });
    }).catch(() => undefined);
    return () => { gone = true; };
  }, [refill, index, queue.length]);

  // Another player (a preview) took the speakers; and stop when the app goes away.
  useEffect(() => {
    const other = (e: Event) => { if ((e as CustomEvent).detail === "preview") audio.current?.pause(); };
    window.addEventListener(AUDIO_EVENT, other);
    return () => { window.removeEventListener(AUDIO_EVENT, other); audio.current?.pause(); };
  }, []);

  const play = useCallback((tracks: PlayTrack[], start = 0, opts: { shuffle?: boolean } = {}) => {
    if (!tracks.length) return;
    skips.current = 0;
    setRefill(false);
    if (opts.shuffle) {
      setOriginal(tracks); setQueue(shuffled(tracks)); go(0);
    } else {
      setOriginal(null); setQueue(tracks); go(Math.max(0, Math.min(start, tracks.length - 1)));
    }
  }, [go]);

  const add = useCallback((tracks: PlayTrack[]) => {
    if (!tracks.length) return;
    setQueue((q) => [...q, ...tracks]);
    setOriginal((o) => (o ? [...o, ...tracks] : o));
    if (state.current.index < 0) go(state.current.queue.length);              // nothing was playing: start here
    toast.push({ kind: "ok", text: tracks.length === 1 ? `Added “${tracks[0].title}” to the queue` : `Added ${tracks.length} tracks to the queue` });
  }, [go, toast]);

  const toggle = useCallback(() => {
    const a = audio.current;
    if (!a || !hasSrc.current) return;
    if (a.paused) { claimAudio("music"); Promise.resolve(a.play()).catch(() => undefined); } else a.pause();
  }, []);

  const setShuffle = useCallback((on: boolean) => {
    const { queue: q, index: i } = state.current;
    const cur = q[i];
    if (on) {
      setOriginal(q);
      setQueue(cur ? [cur, ...shuffled(q.filter((_, j) => j !== i))] : shuffled(q));
      setIndex(cur ? 0 : -1);
    } else if (original) {
      setQueue(original);
      setIndex(cur ? Math.max(0, original.indexOf(cur)) : -1);
      setOriginal(null);
    }
  }, [original]);

  const shuffleAll = useCallback(async () => {
    const { tracks } = await get<{ tracks: PlayTrack[] }>(`/api/player/random?n=${BATCH}`);
    if (!tracks.length) { toast.push({ kind: "info", text: "The library index is empty" }); return; }
    play(tracks);
    setOriginal(null);
    setRefill(true);
  }, [play, toast]);

  const jump = useCallback((i: number) => go(i), [go]);
  const remove = useCallback((i: number) => {
    const { queue: q, index: cur } = state.current;
    const gone = q[i];
    setQueue(q.filter((_, j) => j !== i));
    setOriginal((o) => (o ? o.filter((t) => t !== gone) : o));
    if (i < cur) setIndex(cur - 1);
    else if (i === cur && cur < q.length - 1) go(cur);                       // the next track moves up and plays
    else if (i === cur) { stop(); setIndex(-1); }
  }, [go, stop]);
  const clear = useCallback(() => { stop(); setQueue([]); setOriginal(null); setIndex(-1); setRefill(false); }, [stop]);
  const seek = useCallback((sec: number) => { if (audio.current) audio.current.currentTime = sec; }, []);

  // Lock screen and headset controls.
  useEffect(() => {
    if (!("mediaSession" in navigator)) return;
    const ms = navigator.mediaSession;
    ms.metadata = current ? new MediaMetadata({
      title: current.title, artist: current.artist, album: current.album,
      artwork: current.cover_url ? [{ src: new URL(current.cover_url, window.location.href).href }] : [],
    }) : null;
    const handlers: [MediaSessionAction, MediaSessionActionHandler | null][] = [
      ["play", () => toggle()], ["pause", () => toggle()], ["nexttrack", () => next()], ["previoustrack", () => prev()],
      ["seekto", (d) => { if (d.seekTime != null) seek(d.seekTime); }],
    ];
    for (const [action, fn] of handlers) { try { ms.setActionHandler(action, fn); } catch { /* not supported here */ } }
  }, [current, toggle, next, prev, seek]);

  const value = useMemo<Music>(() => ({
    queue, index, current, playing, loading, time, duration, shuffle: original !== null || refill,
    play, add, toggle, next, prev, seek, jump, remove, clear, setShuffle, shuffleAll,
  }), [queue, index, current, playing, loading, time, duration, original, refill, play, add, toggle, next, prev, seek, jump, remove, clear, setShuffle, shuffleAll]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useMusic(): Music {
  const v = useContext(Ctx);
  if (!v) throw new Error("useMusic outside MusicProvider");
  return v;
}
