// The library player's sound: one Web Audio graph that every <audio> deck plays through.
//   deck gain (crossfade) → preamp → 10-band EQ → analyser (the visualizer) → volume → speakers
// Without Web Audio (old browsers, the tests) the player still plays and the volume falls back to the element's own.

export const EQ_BANDS = [32, 64, 125, 250, 500, 1000, 2000, 4000, 8000, 16000];
export const EQ_MAX = 12;                                     // dB either way
const flat = () => EQ_BANDS.map(() => 0);
export const EQ_PRESETS: { name: string; gains: number[] }[] = [
  { name: "Flat", gains: flat() },
  { name: "Bass boost", gains: [6, 5, 4, 2, 0, 0, 0, 0, 0, 0] },
  { name: "Treble boost", gains: [0, 0, 0, 0, 0, 1, 2, 4, 5, 6] },
  { name: "Vocal", gains: [-2, -2, -1, 1, 3, 4, 3, 1, 0, -1] },
  { name: "Rock", gains: [5, 3, 1, -1, -2, -1, 1, 3, 4, 5] },
  { name: "Electronic", gains: [5, 4, 1, 0, -2, 1, 0, 1, 4, 5] },
  { name: "Acoustic", gains: [4, 3, 2, 1, 1, 1, 2, 3, 3, 2] },
  { name: "Late night", gains: [-3, -2, 0, 1, 2, 2, 1, 0, -2, -3] },
];
export const presetOf = (gains: number[]) => EQ_PRESETS.find((p) => p.gains.every((g, i) => g === gains[i]))?.name ?? "Custom";

export type Viz = "bars" | "wave" | "off";
export type Repeat = "off" | "all" | "one";
/** Volume levelling from ReplayGain: each track's own gain, the album's (keeps an album's quiet songs quiet), or none. */
export type Level = "track" | "album" | "off";
/** Streaming quality: the file as it is (0), or the server transcodes to MP3 at most this many kbit/s. */
export const QUALITIES = [0, 320, 256, 192, 128, 96] as const;
export interface SoundPrefs { volume: number; muted: boolean; eqOn: boolean; eq: number[]; crossfade: number; viz: Viz; repeat: Repeat; level: Level; quality: number }
export interface ReplayGain { track_gain?: number; album_gain?: number; track_peak?: number; album_peak?: number }

const KEY = "mg.sound";
export const XFADE_MAX = 12;
const clamp = (v: unknown, lo: number, hi: number, d: number) => (typeof v === "number" && Number.isFinite(v) ? Math.min(hi, Math.max(lo, v)) : d);

export function loadPrefs(): SoundPrefs {
  let raw: Partial<SoundPrefs> = {};
  try { raw = JSON.parse(localStorage.getItem(KEY) ?? "{}") ?? {}; } catch { /* storage blocked or junk */ }
  const eq = Array.isArray(raw.eq) && raw.eq.length === EQ_BANDS.length ? raw.eq.map((g) => clamp(g, -EQ_MAX, EQ_MAX, 0)) : flat();
  const reduced = typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  return {
    volume: clamp(raw.volume, 0, 1, 1), muted: raw.muted === true, eqOn: raw.eqOn === true, eq,
    crossfade: clamp(raw.crossfade, 0, XFADE_MAX, 0),
    viz: raw.viz === "bars" || raw.viz === "wave" || raw.viz === "off" ? raw.viz : reduced ? "off" : "bars",
    repeat: raw.repeat === "all" || raw.repeat === "one" ? raw.repeat : "off",
    level: raw.level === "album" || raw.level === "off" ? raw.level : "track",
    quality: (QUALITIES as readonly number[]).includes(raw.quality as number) ? (raw.quality as number) : 0,
  };
}
export function savePrefs(p: SoundPrefs) {
  try { localStorage.setItem(KEY, JSON.stringify(p)); } catch { /* storage blocked */ }
}

/** A volume slider is linear; ears are not. Squaring makes the bottom half of the slider useful. */
export const loudness = (p: Pick<SoundPrefs, "volume" | "muted">) => (p.muted ? 0 : p.volume * p.volume);
const db = (x: number) => Math.pow(10, x / 20);

/** A track with no ReplayGain plays this much lower while levelling is on: about where tagged modern masters land,
 *  so an untagged one doesn't jump out between them. */
export const UNTAGGED_DB = -6;
/** How much to scale a track by to level it: its ReplayGain as a factor, never so high that its peak clips. */
export function levelGain(rg: ReplayGain | null | undefined, mode: Level): number {
  if (mode === "off") return 1;
  const g = mode === "album" ? rg?.album_gain ?? rg?.track_gain : rg?.track_gain ?? rg?.album_gain;
  const peak = mode === "album" ? rg?.album_peak ?? rg?.track_peak : rg?.track_peak ?? rg?.album_peak;
  const x = db(g ?? UNTAGGED_DB);
  return g != null && peak && peak > 0 ? Math.min(x, 1 / peak) : x;
}

/** iPhone and iPad (every browser there is WebKit) suspend Web Audio when the app leaves the foreground, and an
 *  <audio> routed through it goes silent with it. A plain <audio> keeps playing, with the lock-screen controls. */
export function webAudioStopsInBackground(): boolean {
  if (typeof navigator === "undefined") return false;
  return /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
}
/** Whether a deck plays through the Web Audio graph. Where that stops in the background, only while something needs
 *  it (the equalizer or crossfade); elsewhere always (levelling, the volume curve and the visualizer use it too). */
export const wantsGraph = (p: Pick<SoundPrefs, "eqOn" | "crossfade">) =>
  !webAudioStopsInBackground() || p.eqOn || p.crossfade > 0;

export class SoundGraph {
  readonly ctx: AudioContext;
  readonly analyser: AnalyserNode;
  private readonly pre: GainNode;
  private readonly out: GainNode;
  private readonly bands: BiquadFilterNode[];
  private readonly decks = new Map<HTMLMediaElement, GainNode>();

  constructor(ctx: AudioContext) {
    this.ctx = ctx;
    this.pre = ctx.createGain();
    this.bands = EQ_BANDS.map((f, i) => {
      const b = ctx.createBiquadFilter();
      b.type = i === 0 ? "lowshelf" : i === EQ_BANDS.length - 1 ? "highshelf" : "peaking";
      b.frequency.value = f; b.Q.value = 1.4; b.gain.value = 0;
      return b;
    });
    this.analyser = ctx.createAnalyser();
    this.analyser.fftSize = 2048;
    this.analyser.smoothingTimeConstant = 0.8;
    this.out = ctx.createGain();
    let at: AudioNode = this.pre;
    for (const b of this.bands) { at.connect(b); at = b; }
    at.connect(this.analyser);
    this.analyser.connect(this.out);
    this.out.connect(ctx.destination);
  }

  /** Route an <audio> through the graph (once per element: the browser allows only one source per element). */
  deck(el: HTMLMediaElement): GainNode {
    let g = this.decks.get(el);
    if (!g) {
      g = this.ctx.createGain();
      this.ctx.createMediaElementSource(el).connect(g);
      g.connect(this.pre);
      this.decks.set(el, g);
    }
    return g;
  }

  /** Set a deck's level (its levelling gain, or 0), dropping any fade in progress. */
  level(el: HTMLMediaElement, v: number) {
    const g = this.deck(el).gain, now = this.ctx.currentTime;
    g.cancelScheduledValues(now); g.setValueAtTime(v, now);
  }

  /** Fade one deck out and another in over `sec` seconds (equal power, so the middle doesn't dip).
   *  Both decks must already be routed through the graph (see `deck`). */
  crossfade(from: HTMLMediaElement, to: HTMLMediaElement, sec: number, toLevel = 1) {
    // Short linear ramps along the curves (ramps, unlike value curves, may follow any earlier automation).
    const now = this.ctx.currentTime, steps = 12;
    const a = this.deck(from).gain, b = this.deck(to).gain, start = a.value;
    a.cancelScheduledValues(now); b.cancelScheduledValues(now);
    a.setValueAtTime(start, now); b.setValueAtTime(0, now);
    for (let i = 1; i <= steps; i++) {
      const x = i / steps, t = now + x * sec;
      a.linearRampToValueAtTime(start * Math.cos(x * Math.PI / 2), t);
      b.linearRampToValueAtTime(toLevel * Math.sin(x * Math.PI / 2), t);
    }
  }

  setVolume(v: number) { this.out.gain.setTargetAtTime(v, this.ctx.currentTime, 0.02); }

  /** The EQ, with the preamp lowered by the biggest boost so a boosted band can't clip. */
  setEq(on: boolean, gains: number[]) {
    const now = this.ctx.currentTime;
    this.bands.forEach((b, i) => b.gain.setTargetAtTime(on ? gains[i] ?? 0 : 0, now, 0.03));
    this.pre.gain.setTargetAtTime(on ? db(-Math.max(0, ...gains)) : 1, now, 0.03);
  }

  /** A suspended context plays silence: wake it whenever playback starts. iOS leaves it "interrupted" (not
   *  "suspended") after another app took the audio, and it stays silent until resumed too. */
  wake() { const st = this.ctx.state as string; if (st !== "running" && st !== "closed") this.ctx.resume().catch(() => undefined); }
}

let graph: SoundGraph | null | undefined;
/** The one graph, made on first use; null where Web Audio is missing or refuses. */
export function soundGraph(): SoundGraph | null {
  if (graph !== undefined) return graph;
  const Ctor = typeof window !== "undefined"
    ? (window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext) : undefined;
  try { graph = Ctor ? new SoundGraph(new Ctor()) : null; } catch { graph = null; }
  return graph;
}
/** For tests: forget the graph so the next call makes a new one. */
export const resetSoundGraph = () => { graph = undefined; };
