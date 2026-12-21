import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { ApiError, get, post } from "./api";
import { useFreshCover } from "./covers";
import { levelGain, loadPrefs, loudness, savePrefs, soundGraph, wantsGraph, type ReplayGain, type SoundPrefs } from "./sound";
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
  /** Move the track at `from` to `to` (the playing track keeps playing). */
  move: (from: number, to: number) => void;
  setShuffle: (on: boolean) => void; shuffleAll: () => Promise<void>;
  /** Put tracks right after the current one. */
  playNext: (tracks: PlayTrack[]) => void;
  /** Whether Next has somewhere to go (the queue goes on, or Repeat all wraps it). */
  hasNext: boolean;
  /** Volume, EQ, crossfade, visualizer and repeat: kept in this browser. */
  sound: SoundPrefs; setSound: (p: Partial<SoundPrefs>) => void;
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

// The queue survives a reload: kept in this browser, it comes back paused where it was.
const SAVED = "mg.queue";
const SAVE_MAX = 2000;
interface Saved { queue: PlayTrack[]; index: number; time: number; original: PlayTrack[] | null; refill: boolean }
function loadQueue(): Saved | null {
  try {
    const s = JSON.parse(localStorage.getItem(SAVED) ?? "null") as Saved | null;
    if (!s || !Array.isArray(s.queue) || !s.queue.length || !s.queue.every((t) => t && typeof t.path === "string")) return null;
    const index = Number.isInteger(s.index) && s.index >= 0 && s.index < s.queue.length ? s.index : 0;
    return { queue: s.queue, index, time: Number(s.time) > 0 ? Number(s.time) : 0, original: Array.isArray(s.original) ? s.original : null, refill: s.refill === true };
  } catch { return null; }
}
function saveQueue(s: Saved) {
  try {
    if (!s.queue.length || s.index >= SAVE_MAX) localStorage.removeItem(SAVED);
    else localStorage.setItem(SAVED, JSON.stringify({ ...s, queue: s.queue.slice(0, SAVE_MAX), original: s.original?.slice(0, SAVE_MAX) ?? null }));
  } catch { /* storage full or blocked: the queue just won't come back */ }
}

export function MusicProvider({ children }: { children: ReactNode }) {
  const toast = useToast();
  const audio = useRef<HTMLAudioElement | null>(null);
  const [saved] = useState(loadQueue);
  const [queue, setQueue] = useState<PlayTrack[]>(() => saved?.queue ?? []);
  const [original, setOriginal] = useState<PlayTrack[] | null>(() => saved?.original ?? null);   // the order before Shuffle
  const [index, setIndex] = useState(() => saved?.index ?? -1);
  const [playing, setPlaying] = useState(false);
  const [loading, setLoading] = useState(false);
  const [time, setTime] = useState(() => saved?.time ?? 0);
  const [duration, setDuration] = useState(() => (saved ? (saved.queue[saved.index]?.duration_ms ?? 0) / 1000 : 0));
  const [refill, setRefill] = useState(() => saved?.refill ?? false);       // Shuffle all keeps going
  const resumeAt = useRef(saved?.time ?? 0);                                // where a restored track picks up
  const skips = useRef(0);
  const token = useRef(0);                                                  // which track a stream link is for
  const scrobbled = useRef(false);
  const current = index >= 0 && index < queue.length ? queue[index] : null;
  const state = useRef({ queue, index, refill, original });
  state.current = { queue, index, refill, original };
  const savedAt = useRef(0);
  const persist = useCallback(() => {
    const { queue: q, index: i, refill: r, original: o } = state.current;
    const t = audio.current && hasSrc.current ? audio.current.currentTime : resumeAt.current;
    savedAt.current = t;
    saveQueue({ queue: q, index: i, time: t, original: o, refill: r });
  }, []);

  const hasSrc = useRef(false);
  const advance = useRef<() => void>(() => undefined);
  const [sound, setSoundState] = useState<SoundPrefs>(loadPrefs);
  const soundRef = useRef(sound);
  soundRef.current = sound;
  const decks = useRef<HTMLAudioElement[]>([]);                            // the current one is audio.current
  const routed = useRef(new Set<HTMLAudioElement>());                        // decks that play through Web Audio
  const fadeNext = useRef(false);                                           // the next start crossfades
  const fadeAsked = useRef(false);                                          // this track already asked for it
  const fadeTimer = useRef(0);
  const gains = useRef(new Map<HTMLAudioElement, ReplayGain | null>());    // each deck's track's ReplayGain
  const levelOf = useCallback((d: HTMLAudioElement) => levelGain(gains.current.get(d), soundRef.current.level), []);

  /** Where Next goes: the next track, the first again under Repeat all, or nowhere (-1). */
  const nextIndex = useCallback(() => {
    const { queue: q, index: i } = state.current;
    if (i + 1 < q.length) return i + 1;
    return soundRef.current.repeat === "all" && q.length ? 0 : -1;
  }, []);

  const applySound = useCallback(() => {
    const p = soundRef.current, g = routed.current.size ? soundGraph() : null;
    if (g) { g.setVolume(loudness(p)); g.setEq(p.eqOn, p.eq); }
    for (const d of decks.current) d.volume = routed.current.has(d) ? 1 : Math.min(1, loudness(p) * levelOf(d));
  }, [levelOf]);
  /** Send a deck through the graph (for good: an element can't be taken out again). False where Web Audio refuses. */
  const route = useCallback((a: HTMLAudioElement) => {
    if (routed.current.has(a)) return true;
    const g = soundGraph();
    if (!g) return false;
    try { g.deck(a); routed.current.add(a); return true; } catch { return false; }     // plays without the EQ and the visualizer
  }, []);

  /** A new <audio> deck. Only the current deck's events move the player; a deck fading out plays on unheard of. */
  const makeDeck = useCallback(() => {
    const a = new Audio();
    decks.current.push(a);
    if (wantsGraph(soundRef.current)) route(a);
    applySound();
    const on = (ev: string, fn: () => void) => a.addEventListener(ev, () => { if (a === audio.current) fn(); });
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
      if (Math.abs(a.currentTime - savedAt.current) >= 5) persistRef.current();
      const xf = soundRef.current.crossfade;
      if (xf > 0 && routed.current.has(a) && !fadeAsked.current && !a.paused && Number.isFinite(a.duration) && a.duration > xf * 2
          && a.duration - a.currentTime <= xf && soundRef.current.repeat !== "one" && nextIndex() >= 0) {
        fadeAsked.current = true; fadeNext.current = true;
        goRef.current(nextIndex());
      }
      const t = state.current.queue[state.current.index];
      const need = scrobbleAt(a.duration || (t?.duration_ms ?? 0) / 1000);
      if (t && !scrobbled.current && need > 0 && a.currentTime >= need) {
        scrobbled.current = true;
        post("/api/player/scrobble", { path: t.path, submission: true }).catch(() => undefined);
      }
    });
    on("ended", () => advance.current());
    on("error", () => {
      if (!hasSrc.current) return;
      setLoading(false);
      if (a.paused && a.currentTime > 0) return;            // died while paused (in the background): Play reloads it
      if (++skips.current < MAX_SKIPS) advance.current();
    });
    return a;
  }, [applySound, nextIndex, route]);
  /** The current deck, made on the first play (pages that never play make none). */
  const el = useCallback(() => (audio.current ??= makeDeck()), [makeDeck]);
  /** A deck other than the current one, for the next track to fade in on. */
  const spare = useCallback(() => decks.current.find((d) => d !== audio.current) ?? makeDeck(), [makeDeck]);
  const pauseAll = useCallback(() => { window.clearTimeout(fadeTimer.current); for (const d of decks.current) d.pause(); }, []);

  // A track starts only when asked to (play, next, previous, jump, or the one after a removed current track); editing
  // the queue around it never restarts it.
  const [playId, setPlayId] = useState(0);
  const go = useCallback((i: number) => { resumeAt.current = 0; setIndex(i); setPlayId((n) => n + 1); }, []);
  const persistRef = useRef(persist);
  persistRef.current = persist;
  const goRef = useRef(go);
  goRef.current = go;
  const stop = useCallback(() => {
    token.current++;
    pauseAll(); hasSrc.current = false;
    setPlaying(false); setLoading(false); setTime(0); setDuration(0);
  }, [pauseAll]);

  const next = useCallback(() => {
    const n = nextIndex();
    if (n >= 0) go(n);
    else { audio.current?.pause(); setPlaying(false); }
  }, [go, nextIndex]);
  advance.current = () => {                                                // a track ended by itself
    const a = audio.current;
    if (soundRef.current.repeat === "one" && a) { a.currentTime = 0; scrobbled.current = false; Promise.resolve(a.play()).catch(() => undefined); }
    else next();
  };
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
    let old = audio.current;
    const fade = fadeNext.current && !!old && routed.current.has(old) && !old.paused;
    fadeNext.current = false; fadeAsked.current = false;
    window.clearTimeout(fadeTimer.current);
    if (!fade && old && routed.current.has(old) && !wantsGraph(soundRef.current)) {
      // The EQ and crossfade were switched off where Web Audio stops in the background: retire the routed deck so
      // this track plays on a plain one, which keeps playing there.
      old.pause();
      decks.current = decks.current.filter((d) => d !== old);
      routed.current.delete(old); gains.current.delete(old);
      audio.current = null; old = null;
    }
    const a = fade ? spare() : el();
    if (wantsGraph(soundRef.current)) route(a);
    if (fade) audio.current = a;                                           // the old deck fades out unwatched
    else for (const d of decks.current) if (d !== a) d.pause();            // a skip cuts any fade still going
    const mine = ++token.current;
    const from = resumeAt.current;
    resumeAt.current = 0;
    scrobbled.current = false;
    setLoading(true); setTime(from); setDuration(0);
    post<{ url: string; replay_gain?: ReplayGain | null }>("/api/player/stream", { path })
      .then(({ url, replay_gain }) => {
        if (mine !== token.current) return;
        claimAudio("music");
        a.src = url;
        hasSrc.current = true;
        gains.current.set(a, replay_gain ?? null);
        if (from > 0) a.addEventListener("loadedmetadata", () => { a.currentTime = from; }, { once: true });
        applySound();
        const g = routed.current.has(a) ? soundGraph() : null;
        if (g) {
          g.wake();
          if (fade && old) {
            const left = Number.isFinite(old.duration) ? old.duration - old.currentTime : 0;
            const sec = Math.max(0.5, Math.min(soundRef.current.crossfade, left));
            g.crossfade(old, a, sec, levelOf(a));
            fadeTimer.current = window.setTimeout(() => { if (old !== audio.current) old.pause(); }, sec * 1000 + 250);
          } else g.level(a, levelOf(a));
        }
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
  }, [playId, el, spare, next, stop, toast, applySound, levelOf, route]);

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
    const other = (e: Event) => { if ((e as CustomEvent).detail === "preview") pauseAll(); };
    window.addEventListener(AUDIO_EVENT, other);
    return () => { window.removeEventListener(AUDIO_EVENT, other); pauseAll(); };
  }, [pauseAll]);

  // Keep the queue as it changes, and the position when the page goes away.
  useEffect(() => { persist(); }, [queue, index, original, refill, persist]);
  useEffect(() => {
    window.addEventListener("pagehide", persist);
    return () => window.removeEventListener("pagehide", persist);
  }, [persist]);

  // The sound settings reach the speakers at once, and are kept for next time. Turning the EQ or crossfade on where
  // decks play plain routes the playing one through the graph now.
  useEffect(() => {
    const a = audio.current;
    if (a && hasSrc.current && wantsGraph(sound) && !routed.current.has(a) && route(a)) {
      const g = soundGraph();
      g?.wake(); g?.level(a, levelOf(a));
    }
    applySound(); savePrefs(sound);
  }, [sound, applySound, route, levelOf]);
  // A new levelling mode applies to the track playing now (not to one fading out).
  useEffect(() => {
    const a = audio.current, g = a && routed.current.has(a) ? soundGraph() : null;
    if (a && g && hasSrc.current) g.level(a, levelOf(a));
  }, [sound.level, levelOf]);
  // Back in the foreground: a graph the system suspended meanwhile plays again. And where the browser lets a page say
  // so, this is media playback (it keeps going with the ringer switch on silent).
  useEffect(() => {
    const session = (navigator as Navigator & { audioSession?: { type: string } }).audioSession;
    if (session) { try { session.type = "playback"; } catch { /* read-only here */ } }
    const back = () => {
      const a = audio.current;
      if (document.visibilityState === "visible" && a && !a.paused && routed.current.has(a)) soundGraph()?.wake();
    };
    document.addEventListener("visibilitychange", back);
    return () => document.removeEventListener("visibilitychange", back);
  }, []);
  const setSound = useCallback((p: Partial<SoundPrefs>) => setSoundState((s) => ({ ...s, ...p })), []);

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
    if (!a || !hasSrc.current) {
      const { queue: q, index: i } = state.current;                         // a restored queue: start where it was
      if (i >= 0 && i < q.length) setPlayId((n) => n + 1);              // (not go: that forgets resumeAt)
      return;
    }
    if (!a.paused) { pauseAll(); return; }
    // After the system took the audio away (another app played, iOS suspended the page) the element can be dead:
    // errored, or refusing to play its old link. Then fetch a fresh link and pick up where it stopped.
    const reload = () => { resumeAt.current = a.currentTime || resumeAt.current; setPlayId((n) => n + 1); };
    if (a.error) { reload(); return; }
    claimAudio("music"); soundGraph()?.wake();
    Promise.resolve(a.play()).catch((e) => { if (!(e instanceof DOMException && e.name === "NotAllowedError")) reload(); });
  }, [pauseAll]);

  const playNext = useCallback((tracks: PlayTrack[]) => {
    if (!tracks.length) return;
    const i = state.current.index;
    if (i < 0) { play(tracks); return; }
    setQueue((q) => [...q.slice(0, i + 1), ...tracks, ...q.slice(i + 1)]);
    setOriginal((o) => (o ? [...o, ...tracks] : o));
    toast.push({ kind: "ok", text: tracks.length === 1 ? `“${tracks[0].title}” plays next` : `${tracks.length} tracks play next` });
  }, [play, toast]);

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
  const move = useCallback((from: number, to: number) => {
    const { queue: q, index: cur } = state.current;
    if (from === to || from < 0 || to < 0 || from >= q.length || to >= q.length) return;
    const nq = [...q];
    const [t] = nq.splice(from, 1);
    nq.splice(to, 0, t);
    const ni = from === cur ? to : from < cur && to >= cur ? cur - 1 : from > cur && to <= cur ? cur + 1 : cur;
    state.current = { ...state.current, queue: nq, index: ni };            // a second move before the next render sees this one
    setQueue(nq); setIndex(ni);
  }, []);
  const clear = useCallback(() => { stop(); setQueue([]); setOriginal(null); setIndex(-1); setRefill(false); }, [stop]);
  const seek = useCallback((sec: number) => { if (audio.current) audio.current.currentTime = sec; }, []);

  // Lock screen and headset controls.
  const artwork = useFreshCover(current?.cover_url);
  useEffect(() => {
    if (!("mediaSession" in navigator)) return;
    const ms = navigator.mediaSession;
    ms.metadata = current ? new MediaMetadata({
      title: current.title, artist: current.artist, album: current.album,
      artwork: artwork ? [{ src: new URL(artwork, window.location.href).href }] : [],
    }) : null;
    const handlers: [MediaSessionAction, MediaSessionActionHandler | null][] = [
      ["play", () => toggle()], ["pause", () => toggle()], ["nexttrack", () => next()], ["previoustrack", () => prev()],
      ["seekto", (d) => { if (d.seekTime != null) seek(d.seekTime); }],
    ];
    for (const [action, fn] of handlers) { try { ms.setActionHandler(action, fn); } catch { /* not supported here */ } }
  }, [current, artwork, toggle, next, prev, seek]);

  const value = useMemo<Music>(() => ({
    queue, index, current, playing, loading, time, duration, shuffle: original !== null || refill,
    play, add, toggle, next, prev, seek, jump, remove, clear, move, setShuffle, shuffleAll, playNext,
    hasNext: index + 1 < queue.length || (sound.repeat === "all" && queue.length > 0) || refill, sound, setSound,
  }), [queue, index, current, playing, loading, time, duration, original, refill, play, add, toggle, next, prev, seek, jump, remove, clear, move,
    setShuffle, shuffleAll, playNext, sound, setSound]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useMusic(): Music {
  const v = useContext(Ctx);
  if (!v) throw new Error("useMusic outside MusicProvider");
  return v;
}
