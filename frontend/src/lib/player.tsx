import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { AUDIO_EVENT, claimAudio } from "./music";

// One shared <audio> for 30-second previews: starting another stops the first.
interface P { playing: string | null; progress: number; toggle: (key: string, url: string) => void; stop: () => void; setVolume: (v: number) => void }
const Ctx = createContext<P | null>(null);

export function PlayerProvider({ children }: { children: ReactNode }) {
  const audio = useRef<HTMLAudioElement | null>(null);
  const [playing, setPlaying] = useState<string | null>(null);
  const [progress, setProgress] = useState(0);
  const volume = useRef(1);
  const setVolume = useCallback((v: number) => { volume.current = v; if (audio.current) audio.current.volume = v; }, []);

  const stop = useCallback(() => { audio.current?.pause(); setPlaying(null); setProgress(0); }, []);
  const toggle = useCallback((key: string, url: string) => {
    if (!audio.current) {
      audio.current = new Audio();
      audio.current.addEventListener("timeupdate", () => { const a = audio.current!; setProgress(a.duration ? a.currentTime / a.duration : 0); });
      audio.current.addEventListener("ended", () => { setPlaying(null); setProgress(0); });
      audio.current.addEventListener("error", () => { setPlaying(null); setProgress(0); });
    }
    const a = audio.current;
    if (playing === key) { stop(); return; }
    a.volume = volume.current;
    claimAudio("preview");
    a.src = url;
    setProgress(0);
    setPlaying(key);
    a.play().catch(() => setPlaying(null));
  }, [playing, stop]);

  useEffect(() => {
    const other = (e: Event) => { if ((e as CustomEvent).detail === "music") stop(); };
    window.addEventListener(AUDIO_EVENT, other);
    return () => window.removeEventListener(AUDIO_EVENT, other);
  }, [stop]);
  useEffect(() => () => { audio.current?.pause(); }, []);
  const value = useMemo(() => ({ playing, progress, toggle, stop, setVolume }), [playing, progress, toggle, stop, setVolume]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function usePlayer(): P {
  const v = useContext(Ctx);
  if (!v) throw new Error("usePlayer outside PlayerProvider");
  return v;
}
