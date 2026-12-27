/** Every list of songs is made of SongRow, so a song looks and works the same everywhere: press it to hear it (all of it
 *  when it is yours, 30 seconds when it isn't), its state or Download on the right, the rest behind the dots. */
import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { JOB_WORD, errorText, get, post } from "../lib/api";
import { fmtDuration, usePlayerOn, useRefreshJobs } from "../lib/hooks";
import { useMusic, type PlayTrack } from "../lib/music";
import { usePlayer } from "../lib/player";
import { useQueueing } from "../lib/queueing";
import { useToast } from "../lib/toast";
import type { CatTrack, TrackState } from "../lib/types";
import { Check, Down, Explicit, Pause, Play, Retry } from "./icons";
import { SongMenu } from "./ServerActions";
import { Cover, Eq, isDeezerId } from "./ui";

/** What pressing a song does. `on`: it is the one sounding (so pressing pauses). */
export interface Hear { label: string; run: () => void; on?: boolean; busy?: boolean; progress?: number; /** The library player's current song (even paused). */ now?: boolean }

export function SongRow({ title, sub = [], note, cover, coverName, ord, hear, time, explicit, actions, open }: {
  title: string; sub?: ReactNode[]; note?: ReactNode; cover?: string; coverName?: string; ord?: ReactNode; hear?: Hear; time?: number | null; explicit?: boolean; actions?: ReactNode; open?: ReactNode;
}) {
  const facts = sub.filter((x) => x !== "" && x != null && x !== false);
  const plain = cover === undefined;
  const nolead = plain && ord === undefined;
  const face = plain ? <span className="ord">{hear?.now ? <Eq playing={!!hear.on} /> : ord}</span> : <Cover src={cover} name={coverName || title} />;
  const text = <span className="t clamp2">{title}{explicit && <> <Explicit width={13} height={13} style={{ verticalAlign: "-2px", color: "var(--ink-3)" }} /></>}</span>;
  return (
    <li className={`song ${nolead ? "nolead" : ""} ${plain && !facts.length && !note ? "short" : ""} ${hear?.now ? "now" : ""}`}>
      {/* The picture does what the title does; only the title is offered to keyboards and screen readers. */}
      {nolead ? null : hear
        ? <button type="button" tabIndex={-1} aria-hidden className={`lead ${plain ? "plain" : ""} ${hear.on && !plain ? "on" : ""}`} disabled={hear.busy} onClick={hear.run}>{face}
            <span className="over">{hear.on ? <Pause /> : <Play />}</span>{hear.on && hear.progress != null && <span className="fill" style={{ width: `${hear.progress * 100}%` }} />}</button>
        : <span className="lead" style={{ cursor: "default" }}>{face}</span>}
      <div style={{ minWidth: 0 }}>
        {hear ? <button type="button" className="playt" aria-label={hear.label} aria-pressed={hear.now ? undefined : hear.on} aria-current={hear.now ? "true" : undefined} disabled={hear.busy} onClick={hear.run}>{text}</button> : text}
        {facts.length > 0 && <div className="s">{facts.map((x, i) => <span key={i}>{x}</span>)}</div>}
        {note && <div className="s"><span>{note}</span></div>}
      </div>
      <div className="end">{!!time && <span className="time">{fmtDuration(time)}</span>}{actions}</div>
      {open && <div className="open">{open}</div>}
    </li>
  );
}

/** Pressing a song of yours: play the list from it, or pause it if it is the one playing. */
export function useHearOwn() {
  const m = useMusic(), on = usePlayerOn();
  return (list: PlayTrack[], i: number): Hear | undefined => {
    if (!on) return undefined;
    const now = m.current?.path === list[i].path;
    return { label: `${now && m.playing ? "Pause" : "Play"} ${list[i].title}`, now, on: now && m.playing, run: () => (now ? m.toggle() : m.play(list, i)) };
  };
}

/** A list of songs from your library. */
export function OwnList({ tracks, cover = true, ord, sub, extra, hideAlbum }: {
  tracks: PlayTrack[]; cover?: boolean; ord?: (i: number) => ReactNode; sub?: (t: PlayTrack, i: number) => ReactNode[]; extra?: (t: PlayTrack, i: number, close: () => void) => ReactNode; hideAlbum?: boolean;
}) {
  const hear = useHearOwn();
  return (
    <ul className="list">{tracks.map((t, i) => (
      <SongRow key={`${i}:${t.path}`} title={t.title} cover={cover ? t.cover_url ?? "" : undefined} coverName={t.album} ord={ord ? ord(i) : undefined} time={t.duration_ms}
        sub={sub ? sub(t, i) : [t.artist, hideAlbum ? "" : t.album]} hear={hear(tracks, i)} actions={<SongMenu track={t} extra={extra ? (close) => extra(t, i, close) : undefined} />} />))}</ul>
  );
}

const NO_PREVIEW_HINT = "Deezer has no preview for this song. That usually means Deezer can't download it either, so it will have to come from YouTube.";

/** Where a song is on its way into the library, or the button that gets it. */
export function StateControl({ track, busy }: { track: CatTrack; busy: boolean }) {
  const { queueTracks } = useQueueing();
  const refresh = useRefreshJobs();
  const toast = useToast();
  const s: TrackState = track.state;
  if (busy) return <div className="ring spin" role="status" aria-label="Adding to your downloads" />;
  if (s.kind === "library") return <span className="owned" role="img" aria-label="In your library" title="In your library"><Check width={20} height={20} /></span>;
  if (s.kind === "queued") return <span className="pill">Waiting</span>;
  if (s.kind === "active") {
    const pct = Math.round((s.progress || 0) * 100), word = JOB_WORD[s.status] ?? s.status;
    return <><span className="small">{word}</span><div className="ring" style={{ ["--p" as string]: pct }} role="progressbar" aria-label={word} aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100} /></>;
  }
  if (s.kind === "review") return <Link className="pill warn" to={`/inbox/${s.item_id}`}>To review</Link>;
  if (s.kind === "failed") {
    return <><span className="pill err" title={s.error}>Failed</span>
      <button className="btn quiet icon sm" aria-label={`Try ${track.title} again`} title="Try again" onClick={() => post(`/api/queue/${s.item_id}/retry`).then(() => { toast.push({ kind: "info", text: `Trying ${track.title} again` }); refresh(); }).catch((e) => toast.push({ kind: "err", text: errorText(e) }))}><Retry /></button></>;
  }
  return <button className="btn sm icon dl" aria-label={`Download ${track.title}`} onClick={() => queueTracks([track], track.title)}><Down /><span className="word">Download</span></button>;
}

/** A song of the catalogue: yours plays (from `list`, the owned songs around it), the others preview. */
export function TrackRow({ track, list, ord, hideAlbum = false, hideArtist = false, note, extra }: {
  track: CatTrack; list?: CatTrack[]; ord?: ReactNode; hideAlbum?: boolean; hideArtist?: boolean; note?: ReactNode; /** Menu items of the page's own. */ extra?: (close: () => void) => ReactNode;
}) {
  const { pending } = useQueueing();
  const p = usePlayer(), toast = useToast(), hearOwn = useHearOwn();
  const [busy, setBusy] = useState(false);
  const own = track.state.kind === "library" ? track.state.play : undefined;
  const owned = own ? (list ?? [track]).flatMap((t) => (t.state.kind === "library" && t.state.play ? [t.state.play] : [])) : [];
  const previews = !!track.preview_url || !!track.preview_later;
  const sounding = p.playing === track.dz_id;
  const preview = () => {
    if (sounding || track.preview_url) { p.toggle(track.dz_id, track.preview_url); return; }
    setBusy(true);
    get<{ url: string }>(`/api/browse/track/${track.dz_id}/preview`)
      .then((r) => (r.url ? p.toggle(track.dz_id, r.url) : toast.push({ kind: "info", text: "No preview for this one" })))
      .catch((e) => toast.push({ kind: "err", text: errorText(e) })).finally(() => setBusy(false));
  };
  const hear = (own && hearOwn(owned, owned.findIndex((t) => t.path === own.path)))
    || (previews ? { label: `${sounding ? "Stop" : "Preview"} ${track.title}`, on: sounding, busy, progress: p.progress, run: preview } : undefined);
  return (
    <SongRow title={track.title} explicit={track.explicit} time={track.duration_ms} note={note} hear={hear} ord={ord} cover={ord === undefined ? track.cover_url : undefined} coverName={track.album}
      sub={[
        !hideArtist && track.artist ? (track.artist_id ? <Link to={`/artist/${track.artist_id}`}>{track.artist}</Link> : track.artist) : null,
        !hideAlbum && track.album ? (track.album_id ? <Link to={`/album/${track.album_id}`}>{track.album}</Link> : track.album) : null,
        !previews && !own ? <span title={isDeezerId(track.dz_id) ? NO_PREVIEW_HINT : undefined}>{isDeezerId(track.dz_id) ? "No preview on Deezer" : "No preview"}</span> : null,
      ]}
      actions={<><StateControl track={track} busy={pending.has(track.dz_id)} />{(own || extra) && <SongMenu track={own} label={track.title} extra={extra} />}</>} />
  );
}
