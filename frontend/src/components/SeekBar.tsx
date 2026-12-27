import { clock } from "../lib/clock";
import { useMusic, useMusicTime } from "../lib/music";

/** Where the track is, to drag. On its own because it renders several times a second while playing; the player around
 *  it does not have to. `times` also shows the clock under it. */
export default function SeekBar({ times }: { times?: boolean }) {
  const m = useMusic();
  const { time, duration } = useMusicTime();
  const total = duration || (m.current?.duration_ms ?? 0) / 1000;
  return (
    <>
      <input className="pseek" type="range" min={0} max={Math.max(1, total)} step={1} value={Math.min(time, total || time)}
        style={{ ["--fill" as string]: `${total ? Math.min(100, (time / total) * 100) : 0}%` }}
        aria-label="Seek" aria-valuetext={`${clock(time)} of ${clock(total)}`} onChange={(e) => m.seek(Number(e.target.value))} />
      {times && <div className="np-times num"><span>{clock(time)}</span><span>{m.loading ? "Loading…" : clock(total)}</span></div>}
    </>
  );
}
