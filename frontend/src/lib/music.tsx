import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { ApiError, get, post, put } from "./api";
import { useAuth } from "./auth";
import { clock } from "./clock";
import { useFreshCover } from "./covers";
import { levelGain, loadPrefs, loudness, savePrefs, soundGraph, wantsGraph, type ReplayGain, type SoundPrefs } from "./sound";
import { useToast } from "./toast";

// The library player: one <audio> playing a queue of your own tracks through the Subsonic server (the API relays
// the stream from a signed link and scrobbles the plays). Previews and this player pause each other.

export interface PlayTrack { path: string; title: string; artist: string; album: string; duration_ms: number | null; cover_url?: string }

interface Music {
  queue: PlayTrack[]; index: number; current: PlayTrack | null;
  playing: boolean; loading: boolean; shuffle: boolean;
  play: (tracks: PlayTrack[], start?: number, opts?: { shuffle?: boolean }) => void;
  add: (tracks: PlayTrack[]) => void;
  toggle: () => void; next: () => void; prev: () => void; seek: (sec: number) => void;
  /** Go this many seconds on (or back) from where the track is. */
  seekBy: (sec: number) => void;
  jump: (i: number) => void; remove: (i: number) => void; clear: () => void;
  /** Move the track at `from` to `to` (the playing track keeps playing). */
  move: (from: number, to: number) => void;
  setShuffle: (on: boolean) => void; shuffleAll: () => Promise<void>;
  /** Take over the queue your music server keeps (another device's, or another app's) and play on from there. */
  resumeElsewhere: () => Promise<void>;
  /** Put tracks right after the current one. */
  playNext: (tracks: PlayTrack[]) => void;
  /** Whether Next has somewhere to go (the queue goes on, or Repeat all wraps it). */
  hasNext: boolean;
  /** Volume, EQ, crossfade, visualizer and repeat: kept in this browser. */
  sound: SoundPrefs; setSound: (p: Partial<SoundPrefs>) => void;
}
const Ctx = createContext<Music | null>(null);
/** Where the track is, apart from the rest: it changes several times a second while playing, and only a seek bar and
 *  the lyrics care. Anything else reading it would render at that rate too. */
interface MusicTime { time: number; duration: number }
const TimeCtx = createContext<MusicTime>({ time: 0, duration: 0 });

/** Previews and the library player share the speakers: whoever starts tells the other to stop. */
export const AUDIO_EVENT = "mg:audio";
export const claimAudio = (who: "music" | "preview") => window.dispatchEvent(new CustomEvent(AUDIO_EVENT, { detail: who }));

const REFILL_AT = 5;            // Shuffle all fetches more when this few tracks are left
const BATCH = 100;
const MAX_SKIPS = 3;            // consecutive tracks that would not play before the player gives up
const PRELOAD_AT = 30;          // this many seconds before the end, the next track is fetched and buffered on a spare deck
const BOOKMARK_MIN = 600;       // tracks this long (a mix, a talk) remember on the server where you stopped
const MARK_EVERY = 60;          // ...saved this often while they play, and on pause
const QUEUE_SYNC_MAX = 1000;    // the most of the queue kept on the server (around the current track)
const SYNC_DELAY = 4000;        // the queue goes to the server this long after it last changed

/** A signed stream link, and how it plays: a transcode (`bitrate`) starts `offset` seconds in, and with
 *  `offset_seek` seeking it asks for a new link at that second (a transcode has no byte ranges to seek by). */
interface StreamLink { url: string; replay_gain?: ReplayGain | null; bitrate?: number; offset?: number; offset_seek?: boolean; bookmark_ms?: number | null }
/** What a deck is playing: its track's path and length, and where its link starts within it. */
interface DeckInfo { path: string; base: number; offsetSeek: boolean; transcoded: boolean; dur: number }
interface ServerQueue { tracks: PlayTrack[]; index: number; position_ms: number; changed_by: string; missing: number }

export function shuffled<T>(xs: T[], rnd: () => number = Math.random): T[] {
  const a = [...xs];
  for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(rnd() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; }
  return a;
}

/** The part a listen must reach to count (as Last.fm and ListenBrainz do): half the track, at most four minutes. */
export const scrobbleAt = (duration: number) => Math.min(240, (duration || 0) / 2);

// The queue survives a reload: kept in this browser, it comes back paused where it was.
const SAVED = "mg.queue";
const SAVED_AT = "mg.queue.at";       // the position alone, written while playing: the whole queue is too much to rewrite every 5 s
const SAVE_MAX = 2000;
interface Saved { queue: PlayTrack[]; index: number; time: number; original: PlayTrack[] | null; refill: boolean }
function loadQueue(): Saved | null {
  try {
    const s = JSON.parse(localStorage.getItem(SAVED) ?? "null") as Saved | null;
    if (!s || !Array.isArray(s.queue) || !s.queue.length || !s.queue.every((t) => t && typeof t.path === "string")) return null;
    const index = Number.isInteger(s.index) && s.index >= 0 && s.index < s.queue.length ? s.index : 0;
    const at = Number(localStorage.getItem(SAVED_AT) ?? s.time);
    return { queue: s.queue, index, time: at > 0 ? at : 0, original: Array.isArray(s.original) ? s.original : null, refill: s.refill === true };
  } catch { return null; }
}
function saveQueue(s: Saved) {
  try {
    localStorage.removeItem(SAVED_AT);                                   // it belonged to what is replaced here
    if (!s.queue.length || s.index >= SAVE_MAX) localStorage.removeItem(SAVED);
    else localStorage.setItem(SAVED, JSON.stringify({ ...s, queue: s.queue.slice(0, SAVE_MAX), original: s.original?.slice(0, SAVE_MAX) ?? null }));
  } catch { /* storage full or blocked: the queue just won't come back */ }
}

function savePosition(sec: number) {
  try { if (localStorage.getItem(SAVED)) localStorage.setItem(SAVED_AT, String(sec)); } catch { /* as above */ }
}

export function MusicProvider({ children }: { children: ReactNode }) {
  const toast = useToast();
  const { authed } = useAuth();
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
    const t = audio.current && hasSrc.current ? pos(audio.current) : resumeAt.current;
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
  // The next track, already linked and buffering on a spare deck, so it starts the moment this one ends.
  const preload = useRef<{ path: string; deck: HTMLAudioElement; link: StreamLink; quality: number } | null>(null);
  const preloading = useRef("");                                           // the path a preload link was asked for
  const preloadRef = useRef<() => void>(() => undefined);
  const info = useRef(new Map<HTMLAudioElement, DeckInfo>());
  /** Where a deck is in its track, and how long the track is: a transcode that started mid-track counts from there,
   *  and its own length is only an estimate, so the track's is used. */
  const pos = useCallback((a: HTMLAudioElement) => (info.current.get(a)?.base ?? 0) + (a.currentTime || 0), []);
  const len = useCallback((a: HTMLAudioElement) => {
    const i = info.current.get(a);
    if (i?.transcoded && i.dur > 0) return i.dur;
    return Number.isFinite(a.duration) && a.duration > 0 ? a.duration : i?.dur ?? 0;
  }, []);
  const link = useCallback((path: string, offset = 0) => {
    const q = soundRef.current.quality;
    return post<StreamLink>("/api/player/stream", q ? { path, bitrate: q, offset: Math.floor(offset) } : { path });
  }, []);
  // Long tracks keep their place on the server (a bookmark), saved as they play and forgotten once played through.
  const markedAt = useRef(-1e9);
  const syncOff = useRef(false);                                         // the server keeps nothing for us
  const mark = useCallback((path: string, sec: number) => {
    markedAt.current = sec;
    if (syncOff.current) return;
    post("/api/player/bookmark", { path, position_ms: Math.round(sec * 1000) }).catch(() => undefined);
  }, []);
  const syncRef = useRef<() => void>(() => undefined);
  const syncedAt = useRef(0);
  const seekToken = useRef(0);
  /** Go to a second of the deck's track: within its link, or (a transcode the server can start anywhere) a new link. */
  const seekTo = useCallback((a: HTMLAudioElement, sec: number, play = false) => {
    const i = info.current.get(a);
    if (!i || !i.transcoded || !i.offsetSeek) { a.currentTime = Math.max(0, sec); if (play) Promise.resolve(a.play()).catch(() => undefined); return; }
    const mine = ++seekToken.current, was = play || !a.paused;
    setTime(sec); setLoading(true);
    link(i.path, sec).then((r) => {
      if (mine !== seekToken.current || a !== audio.current) return;
      i.base = r.offset ?? 0;
      a.src = r.url;
      if (was) return a.play();
      setLoading(false);
    }).catch(() => { if (mine === seekToken.current) setLoading(false); });
  }, [link]);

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
      if (t && pos(a) < 1) post("/api/player/scrobble", { path: t.path, submission: false }).catch(() => undefined);
    });
    on("pause", () => {
      setPlaying(false);
      const i = info.current.get(a), p = pos(a), L = len(a);
      if (i && L >= BOOKMARK_MIN && !a.ended && p > 30 && L - p > 30) mark(i.path, p);
      syncRef.current();
    });
    on("waiting", () => setLoading(true));
    on("durationchange", () => setDuration(len(a)));
    on("timeupdate", () => {
      const p = pos(a), L = len(a);
      setTime(p);
      if (Math.abs(p - savedAt.current) >= 5) { savedAt.current = p; savePosition(p); }
      const xf = soundRef.current.crossfade;
      if (xf > 0 && routed.current.has(a) && !fadeAsked.current && !a.paused && L > xf * 2
          && L - p <= xf && soundRef.current.repeat !== "one" && nextIndex() >= 0) {
        fadeAsked.current = true; fadeNext.current = true;
        goRef.current(nextIndex());
      }
      if (!fadeAsked.current && L > 0 && L - p <= PRELOAD_AT && !a.paused && soundRef.current.repeat !== "one") preloadRef.current();
      const i = info.current.get(a);
      if (i && L >= BOOKMARK_MIN && !a.paused && Math.abs(p - markedAt.current) >= MARK_EVERY) mark(i.path, p);
      if (!a.paused && Math.abs(p - syncedAt.current) >= MARK_EVERY) syncRef.current();
      const t = state.current.queue[state.current.index];
      const need = scrobbleAt(L || (t?.duration_ms ?? 0) / 1000);
      if (t && !scrobbled.current && need > 0 && p >= need) {
        scrobbled.current = true;
        post("/api/player/scrobble", { path: t.path, submission: true }).catch(() => undefined);
      }
    });
    on("ended", () => {
      const i = info.current.get(a);
      if (i && len(a) >= BOOKMARK_MIN && markedAt.current > 0) mark(i.path, 0);          // played through: forget the place
      advance.current();
    });
    on("error", () => {
      if (!hasSrc.current) return;
      setLoading(false);
      if (a.paused && pos(a) > 0) return;                 // died while paused (in the background): Play reloads it
      if (++skips.current < MAX_SKIPS) advance.current();
    });
    return a;
  }, [applySound, nextIndex, route, pos, len, mark]);
  /** The current deck, made on the first play (pages that never play make none). */
  const el = useCallback(() => (audio.current ??= makeDeck()), [makeDeck]);
  /** A deck other than the current one, for the next track to fade in on. */
  const spare = useCallback(() => decks.current.find((d) => d !== audio.current) ?? makeDeck(), [makeDeck]);
  const pauseAll = useCallback(() => { window.clearTimeout(fadeTimer.current); for (const d of decks.current) d.pause(); }, []);
  const dropPreload = useCallback(() => {
    const p = preload.current;
    preload.current = null; preloading.current = "";
    if (p && p.deck !== audio.current) { p.deck.removeAttribute("src"); p.deck.load(); }      // stop buffering it
  }, []);
  preloadRef.current = () => {
    const n = nextIndex();
    const t = n >= 0 ? state.current.queue[n] : undefined;
    if (!t || n === state.current.index || preloading.current === t.path || preload.current?.path === t.path) return;
    preloading.current = t.path;
    const quality = soundRef.current.quality;
    link(t.path)
      .then((r) => {
        if (preloading.current !== t.path) return;
        const d = spare();
        if (wantsGraph(soundRef.current)) route(d);
        d.preload = "auto"; d.src = r.url; d.load();
        preload.current = { path: t.path, deck: d, link: r, quality };
      })
      .catch(() => { if (preloading.current === t.path) preloading.current = ""; });
  };

  // A track starts only when asked to (play, next, previous, jump, or the one after a removed current track); editing
  // the queue around it never restarts it.
  const [playId, setPlayId] = useState(0);
  const go = useCallback((i: number) => { resumeAt.current = 0; setIndex(i); setPlayId((n) => n + 1); }, []);
  const goRef = useRef(go);
  goRef.current = go;
  const stop = useCallback(() => {
    token.current++;
    pauseAll(); dropPreload(); hasSrc.current = false;
    setPlaying(false); setLoading(false); setTime(0); setDuration(0);
  }, [pauseAll, dropPreload]);

  const next = useCallback(() => {
    const n = nextIndex();
    if (n >= 0) go(n);
    else { audio.current?.pause(); setPlaying(false); }
  }, [go, nextIndex]);
  advance.current = () => {                                                // a track ended by itself
    const a = audio.current;
    if (soundRef.current.repeat === "one" && a) { scrobbled.current = false; seekTo(a, 0, true); }
    else next();
  };
  const prev = useCallback(() => {
    const a = audio.current;
    if (a && (pos(a) > 3 || state.current.index <= 0)) seekTo(a, 0);
    else if (state.current.index > 0) go(state.current.index - 1);
  }, [go, pos, seekTo]);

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
    // The track buffered ahead, unless it failed meanwhile, or it went through the graph that the EQ and crossfade no
    // longer need (a plain deck is routed below when they do).
    let pre = preload.current?.path === path && preload.current.deck !== audio.current && !preload.current.deck.error ? preload.current : null;
    if (pre && routed.current.has(pre.deck) && !wantsGraph(soundRef.current)) pre = null;
    if (pre && pre.quality !== soundRef.current.quality) pre = null;      // the quality changed since
    if (!pre) dropPreload();
    preload.current = null; preloading.current = "";
    const a = pre ? pre.deck : fade ? spare() : el();
    if (wantsGraph(soundRef.current)) route(a);
    if (fade || pre) audio.current = a;                                    // the old deck fades out (or stops) unwatched
    if (!fade) for (const d of decks.current) if (d !== a) d.pause();      // a skip cuts any fade still going
    const mine = ++token.current;
    seekToken.current++;
    const from = resumeAt.current;
    resumeAt.current = 0;
    scrobbled.current = false; markedAt.current = -1e9;
    const dur = (state.current.queue[state.current.index]?.duration_ms ?? 0) / 1000;
    setLoading(true); setTime(from); setDuration(dur);
    (pre ? Promise.resolve(pre.link) : link(path, soundRef.current.quality ? from : 0))
      .then((r) => {
        if (mine !== token.current) return;
        claimAudio("music");
        if (!pre) a.src = r.url;                                           // a preloaded deck keeps what it buffered
        hasSrc.current = true;
        gains.current.set(a, r.replay_gain ?? null);
        const base = r.offset ?? 0;
        info.current.set(a, { path, base, offsetSeek: !!r.offset_seek, transcoded: !!r.bitrate, dur });
        let start = from - base;                                           // what is left to seek within this link
        let later = 0;                                                     // a bookmark a transcode needs a new link for
        const bm = (r.bookmark_ms ?? 0) / 1000;
        if (!from && bm > 0 && (!dur || dur - bm > 30)) {
          if (r.bitrate && r.offset_seek) later = bm; else start = bm;
          toast.push({ kind: "info", text: `Picking up where you stopped (${clock(bm)})` });
        }
        if (start > 0.5) a.addEventListener("loadedmetadata", () => { a.currentTime = start; }, { once: true });
        if (later) window.setTimeout(() => { if (audio.current === a && mine === token.current) seekTo(a, later); }, 0);
        applySound();
        const g = routed.current.has(a) ? soundGraph() : null;
        if (g) {
          g.wake();
          if (fade && old) {
            const left = len(old) - pos(old);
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
        const why = e instanceof ApiError && e.code === "not_on_server" ? "isn't on your music server yet" : "couldn't be played";
        toast.push({ kind: "err", text: `“${state.current.queue[state.current.index]?.title ?? "This track"}” ${why}` });
        if (++skips.current < MAX_SKIPS) next();
      });
  }, [playId, el, spare, next, stop, toast, applySound, levelOf, route, dropPreload, link, pos, len, seekTo]);

  // The queue on the server: saved a little after it changes, on pause and now and then while playing, so another
  // device (or another Subsonic app) can carry on; and a fresh browser with no queue of its own starts from it.
  const syncTimer = useRef(0);
  syncRef.current = () => {
    window.clearTimeout(syncTimer.current);
    const { queue: q, index: i } = state.current;
    if (syncOff.current || !authed || !q.length || i < 0) return;     // an empty queue would wipe another device's
    const start = Math.max(0, Math.min(i - 100, q.length - QUEUE_SYNC_MAX));
    const a = audio.current, t = a && hasSrc.current ? pos(a) : resumeAt.current;
    syncedAt.current = t;
    put("/api/player/queue", { paths: q.slice(start, start + QUEUE_SYNC_MAX).map((x) => x.path), index: i - start, position_ms: Math.round(t * 1000) })
      .catch((e) => { if (e instanceof ApiError && [403, 404, 409].includes(e.status)) syncOff.current = true; });   // no player, or not our own login there
  };
  const adopt = useCallback((r: ServerQueue) => {
    token.current++; pauseAll(); dropPreload(); hasSrc.current = false;
    setQueue(r.tracks); setOriginal(null); setRefill(false); setIndex(r.index);
    resumeAt.current = r.position_ms / 1000;
    setPlaying(false); setLoading(false); setTime(r.position_ms / 1000); setDuration((r.tracks[r.index]?.duration_ms ?? 0) / 1000);
  }, [pauseAll, dropPreload]);
  const loaded = useRef(false);
  useEffect(() => {
    if (!authed || loaded.current) return;
    loaded.current = true;
    if (state.current.queue.length) return;
    get<ServerQueue>("/api/player/queue").then((r) => {
      if (!state.current.queue.length && r.tracks?.length && r.index >= 0) adopt(r);
    }).catch(() => undefined);
  }, [authed, adopt]);
  useEffect(() => {
    if (!loaded.current || !queue.length) return;
    window.clearTimeout(syncTimer.current);
    syncTimer.current = window.setTimeout(() => syncRef.current(), SYNC_DELAY);
    return () => window.clearTimeout(syncTimer.current);
  }, [queue, index]);
  const resumeElsewhere = useCallback(async () => {
    const r = await get<ServerQueue>("/api/player/queue");
    if (!r.tracks.length || r.index < 0) { toast.push({ kind: "info", text: "Your music server has no play queue to carry on with" }); return; }
    adopt(r);
    setPlayId((n) => n + 1);                                             // plays from where it was (resumeAt)
    toast.push({ kind: "ok", text: `Carrying on from ${r.changed_by || "your music server"}${r.missing ? ` (${r.missing} not in your library left out)` : ""}` });
  }, [adopt, toast]);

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
    const away = () => { persist(); syncRef.current(); };
    window.addEventListener("pagehide", away);
    return () => window.removeEventListener("pagehide", away);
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
    toast.push({ kind: "ok", text: tracks.length === 1 ? `Added “${tracks[0].title}” to the play queue` : `Added ${tracks.length} songs to the play queue` });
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
    const reload = () => { resumeAt.current = pos(a) || resumeAt.current; setPlayId((n) => n + 1); };
    if (a.error) { reload(); return; }
    claimAudio("music"); soundGraph()?.wake();
    Promise.resolve(a.play()).catch((e) => { if (!(e instanceof DOMException && e.name === "NotAllowedError")) reload(); });
  }, [pauseAll, pos]);

  const playNext = useCallback((tracks: PlayTrack[]) => {
    if (!tracks.length) return;
    const i = state.current.index;
    if (i < 0) { play(tracks); return; }
    setQueue((q) => [...q.slice(0, i + 1), ...tracks, ...q.slice(i + 1)]);
    setOriginal((o) => (o ? [...o, ...tracks] : o));
    toast.push({ kind: "ok", text: tracks.length === 1 ? `“${tracks[0].title}” plays next` : `${tracks.length} songs play next` });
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
    if (!tracks.length) { toast.push({ kind: "info", text: "Your library is empty" }); return; }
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
  const seek = useCallback((sec: number) => { if (audio.current) seekTo(audio.current, sec); }, [seekTo]);
  const seekBy = useCallback((sec: number) => {
    const a = audio.current;
    if (a) seekTo(a, Math.max(0, pos(a) + sec));
  }, [seekTo, pos]);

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
    queue, index, current, playing, loading, shuffle: original !== null || refill,
    play, add, toggle, next, prev, seek, seekBy, jump, remove, clear, move, setShuffle, shuffleAll, playNext, resumeElsewhere,
    hasNext: index + 1 < queue.length || (sound.repeat === "all" && queue.length > 0) || refill, sound, setSound,
  }), [queue, index, current, playing, loading, original, refill, play, add, toggle, next, prev, seek, seekBy, jump, remove, clear, move,
    setShuffle, shuffleAll, playNext, resumeElsewhere, sound, setSound]);
  const at = useMemo(() => ({ time, duration }), [time, duration]);
  return <Ctx.Provider value={value}><TimeCtx.Provider value={at}>{children}</TimeCtx.Provider></Ctx.Provider>;
}

/** The position in the current track and its length, in seconds. Renders its caller several times a second. */
export const useMusicTime = (): MusicTime => useContext(TimeCtx);

export function useMusic(): Music {
  const v = useContext(Ctx);
  if (!v) throw new Error("useMusic outside MusicProvider");
  return v;
}
