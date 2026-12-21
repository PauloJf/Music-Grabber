import { Switch } from "./ui";
import { useEffect, useRef } from "react";
import { useMusic } from "../lib/music";
import { EQ_BANDS, EQ_MAX, EQ_PRESETS, XFADE_MAX, presetOf, soundGraph, wantsGraph, webAudioStopsInBackground, type Level, type Viz, QUALITIES } from "../lib/sound";
import { Muted, Volume, VolumeLow, X } from "./icons";

/** Mute and a volume slider. */
export function VolumeControl({ compact = false }: { compact?: boolean }) {
  const { sound, setSound } = useMusic();
  const level = sound.muted ? 0 : sound.volume;
  const Icon = level === 0 ? Muted : level < 0.5 ? VolumeLow : Volume;
  return (
    <div className={`pvol ${compact ? "compact" : ""}`}>
      <button className={`btn quiet icon ${compact ? "sm" : ""}`} aria-label={sound.muted ? "Unmute" : "Mute"} aria-pressed={sound.muted}
        onClick={() => setSound({ muted: !sound.muted, volume: sound.volume || 0.5 })}>
        <Icon width={compact ? 18 : 20} height={compact ? 18 : 20} />
      </button>
      <input className="pseek" type="range" min={0} max={100} step={1} value={Math.round(level * 100)} aria-label="Volume"
        aria-valuetext={`${Math.round(level * 100)}%`} style={{ ["--fill" as string]: `${level * 100}%` }}
        onChange={(e) => setSound({ volume: Number(e.target.value) / 100, muted: false })} />
    </div>
  );
}

/** What the music looks like: frequency bars or the waveform, drawn from the player's analyser. Nothing without
 *  Web Audio, while paused it settles flat. */
export function Visualizer({ mode: asked, playing }: { mode: Viz; playing: boolean }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const { sound } = useMusic();
  const mode: Viz = wantsGraph(sound) ? asked : "off";       // a deck playing plain feeds no analyser
  useEffect(() => {
    const c = canvas.current, g = soundGraph();
    if (!c || !g || mode === "off") return;
    const ctx = c.getContext("2d");
    if (!ctx) return;
    const an = g.analyser;
    const freq = new Uint8Array(an.frequencyBinCount), wave = new Uint8Array(an.fftSize);
    const color = getComputedStyle(c).color || "#f05a28";
    let raf = 0, still = 0;
    const draw = () => {
      const dpr = window.devicePixelRatio || 1, w = c.clientWidth, h = c.clientHeight;
      if (c.width !== Math.round(w * dpr) || c.height !== Math.round(h * dpr)) { c.width = Math.round(w * dpr); c.height = Math.round(h * dpr); }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);
      ctx.fillStyle = color; ctx.strokeStyle = color;
      if (mode === "bars") {
        an.getByteFrequencyData(freq);
        const n = Math.max(16, Math.min(64, Math.floor(w / 9))), gap = 3, bw = (w - gap * (n - 1)) / n;
        // Log-spaced bins (20 Hz to 16 kHz) so the bass doesn't take half the bars.
        const hz = g.ctx.sampleRate / an.fftSize;
        for (let i = 0; i < n; i++) {
          const lo = Math.floor(20 * Math.pow(800, i / n) / hz), hi = Math.max(lo + 1, Math.floor(20 * Math.pow(800, (i + 1) / n) / hz));
          let peak = 0;
          for (let k = lo; k < hi && k < freq.length; k++) peak = Math.max(peak, freq[k]);
          const bh = Math.max(2, (peak / 255) ** 1.6 * h);
          ctx.fillRect(i * (bw + gap), h - bh, bw, bh);
        }
      } else {
        an.getByteTimeDomainData(wave);
        ctx.lineWidth = 2; ctx.beginPath();
        for (let i = 0; i < wave.length; i += 4) {
          const x = (i / (wave.length - 1)) * w, y = (wave[i] / 255) * h;
          if (i) ctx.lineTo(x, y); else ctx.moveTo(x, y);
        }
        ctx.stroke();
      }
      still = playing ? 0 : still + 1;
      if (still < 90) raf = requestAnimationFrame(draw);                   // let it fall, then stop drawing
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [mode, playing]);
  if (mode === "off" || !soundGraph()) return null;
  return <canvas ref={canvas} className={`np-viz ${mode}`} aria-hidden />;
}

/** The sound sheet: the equalizer and its presets, crossfade, and the visualizer. */
export function SoundPanel({ onClose }: { onClose: () => void }) {
  const { sound, setSound } = useMusic();
  const web = !!soundGraph();
  const preset = presetOf(sound.eq);
  const band = (i: number, v: number) => setSound({ eq: sound.eq.map((g, j) => (j === i ? v : g)), eqOn: true });
  const label = (f: number) => (f >= 1000 ? `${f / 1000}k` : String(f));
  return (
    <section className="np-sound" role="dialog" aria-label="Sound">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h2 style={{ margin: 0 }}>Sound</h2>
        <button className="btn quiet icon sm" aria-label="Close sound settings" onClick={onClose}><X width={16} height={16} /></button>
      </div>

      <div className="np-sound-row"><span className="lbl">Volume</span><VolumeControl compact /></div>

      <div className="np-sound-row">
        <span className="lbl">Levelling</span>
        <div className="seg" role="radiogroup" aria-label="Volume levelling">
          {(["track", "album", "off"] as Level[]).map((v) => (
            <button key={v} role="radio" aria-checked={sound.level === v} aria-selected={sound.level === v}
              title={v === "track" ? "Every track at the same loudness" : v === "album" ? "Albums at the same loudness, songs within them as mastered" : "As the files are"}
              onClick={() => setSound({ level: v })}>{v === "track" ? "Track" : v === "album" ? "Album" : "Off"}</button>
          ))}
        </div>
      </div>

      <div className="np-sound-h">
        <label className="row tight">
          <Switch checked={sound.eqOn} disabled={!web} onChange={(v) => setSound({ eqOn: v })} />
          <span className="lbl">Equalizer</span>
        </label>
        <select aria-label="Equalizer preset" value={preset} disabled={!web}
          onChange={(e) => { const p = EQ_PRESETS.find((x) => x.name === e.target.value); if (p) setSound({ eq: [...p.gains], eqOn: true }); }}>
          {preset === "Custom" && <option value="Custom">Custom</option>}
          {EQ_PRESETS.map((p) => <option key={p.name} value={p.name}>{p.name}</option>)}
        </select>
      </div>
      <div className={`np-eq ${sound.eqOn ? "" : "off"}`}>
        {EQ_BANDS.map((f, i) => (
          <label key={f} className="np-band">
            <span className="num db">{sound.eq[i] > 0 ? "+" : ""}{sound.eq[i]}</span>
            <input type="range" min={-EQ_MAX} max={EQ_MAX} step={1} value={sound.eq[i]} disabled={!web}
              aria-label={`${label(f)}Hz`} aria-valuetext={`${sound.eq[i]} dB`} onChange={(e) => band(i, Number(e.target.value))} />
            <span className="num hz">{label(f)}</span>
          </label>
        ))}
      </div>

      <div className="np-sound-row">
        <span className="lbl">Crossfade</span>
        <input className="pseek" type="range" min={0} max={XFADE_MAX} step={1} value={sound.crossfade} disabled={!web}
          aria-label="Crossfade" aria-valuetext={sound.crossfade ? `${sound.crossfade} seconds` : "Off"}
          onChange={(e) => setSound({ crossfade: Number(e.target.value) })} />
        <span className="num val">{sound.crossfade ? `${sound.crossfade} s` : "Off"}</span>
      </div>

      <div className="np-sound-row">
        <span className="lbl">Visualizer</span>
        <div className="seg" role="radiogroup" aria-label="Visualizer">
          {(["bars", "wave", "off"] as Viz[]).map((v) => (
            <button key={v} role="radio" aria-checked={sound.viz === v} aria-selected={sound.viz === v} disabled={!web && v !== "off"}
              onClick={() => setSound({ viz: v })}>{v === "bars" ? "Bars" : v === "wave" ? "Wave" : "Off"}</button>
          ))}
        </div>
      </div>
      <div className="np-sound-row">
        <span className="lbl">Streaming</span>
        <select aria-label="Streaming quality" value={sound.quality} onChange={(e) => setSound({ quality: Number(e.target.value) })}
          title="Lower qualities ask your music server to convert to MP3: less data on a phone. Applies from the next track.">
          {QUALITIES.map((q) => <option key={q} value={q}>{q ? `MP3 ${q} kbit/s` : "Original"}</option>)}
        </select>
      </div>

      {!web && <p className="muted" style={{ margin: 0, fontSize: 13 }}>This browser has no Web Audio, so only the volume works here.</p>}
      {web && webAudioStopsInBackground() && <p className="muted" style={{ margin: 0, fontSize: 13 }}>
        On iPhone and iPad, music keeps playing in the background only while the equalizer and crossfade are off: they
        need Web Audio, which stops there when the app is not on screen. The visualizer, levelling and this volume slider
        work only while one of them is on; the phone's own volume buttons always do.</p>}
    </section>
  );
}
