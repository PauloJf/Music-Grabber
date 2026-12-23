import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { JOB_WORD, errorText, get, post } from "../lib/api";
import { coverName, resignCover, useFreshCover } from "../lib/covers";
import { fmtDuration, useRefreshJobs } from "../lib/hooks";
import { usePlayer } from "../lib/player";
import { useQueueing } from "../lib/queueing";
import { useToast } from "../lib/toast";
import type { CatAlbum, CatTrack, TrackState } from "../lib/types";
import { Check, Explicit, Pause, Play, Plus, Retry, X } from "./icons";

/** Catalogue ids say where they are from: a bare number is Deezer's. */
export const isDeezerId = (id: string) => /^\d+$/.test(id);
const NO_PREVIEW_HINT = "Deezer has no preview for this track. That usually means Deezer can't download it either, so it will have to come from YouTube.";

export function Cover({ src, name, size = "", round = false }: { src?: string; name: string; size?: "lg" | "xl" | ""; round?: boolean }) {
  // Keyed by the picture: a cover that failed must not keep the next track's (the player bar stays mounted) blank.
  return <CoverOf key={src ?? ""} src={src} name={name} cls={`cover ${size} ${round ? "round" : ""}`} />;
}

function CoverOf({ src, name, cls }: { src?: string; name: string; cls: string }) {
  const current = useFreshCover(src);
  const [again, setAgain] = useState<string | null>(null);   // signed again after the link was refused
  const [bad, setBad] = useState(false);
  const url = again ?? current;
  const failed = () => {
    if (again === null && url && coverName(url)) resignCover(url, true).then((u) => (u && u !== url ? setAgain(u) : setBad(true)), () => setBad(true));
    else setBad(true);
  };
  if (!url || bad) return <div className={`${cls} ph`} aria-hidden>{(name || "?").trim().charAt(0).toUpperCase()}</div>;
  return <CoverImg key={url} cls={cls} src={url} onBad={failed} />;
}

/** A cover fades in once it has loaded (a new src is a new image, so it fades in too). */
function CoverImg({ cls, src, onBad }: { cls: string; src: string; onBad: () => void }) {
  const [ready, setReady] = useState(false);
  return <img className={`${cls} ${ready ? "ld" : ""}`} src={src} alt="" loading="lazy" decoding="async" onError={onBad} onLoad={() => setReady(true)}
    ref={(el) => { if (el?.complete && el.naturalWidth && !ready) setReady(true); }} />;
}

/** Three bars that bounce while the track plays and rest while it's paused. */
export function Eq({ playing }: { playing: boolean }) {
  return <span className={`eq ${playing ? "on" : ""}`} aria-hidden><i /><i /><i /></span>;
}

export function Banner({ kind, children, action }: { kind: "err" | "warn" | "ok"; children: ReactNode; action?: ReactNode }) {
  return <div className={`banner ${kind}`} role={kind === "err" ? "alert" : "status"}><div className="row">{<span className="grow">{children}</span>}{action}</div></div>;
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="empty"><h3>{title}</h3>{children && <div>{children}</div>}</div>;
}

export function ErrorState({ error, retry }: { error: unknown; retry?: () => void }) {
  return <Banner kind="err" action={retry && <button className="btn sm" onClick={retry}>Try again</button>}>{errorText(error)}</Banner>;
}

export function Skeleton({ rows = 6 }: { rows?: number }) {
  return (
    <div aria-busy="true" aria-label="Loading">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="item" style={{ gridTemplateColumns: "52px 1fr 70px" }}>
          <div className="skel" style={{ width: 52, height: 52 }} /><div><div className="skel" style={{ height: 14, width: `${50 + (i * 13) % 35}%`, marginBottom: 7 }} /><div className="skel" style={{ height: 11, width: "35%" }} /></div><div className="skel" style={{ height: 32, width: 70 }} />
        </div>
      ))}
    </div>
  );
}

export function Pill({ kind, children, title }: { kind: "ok" | "warn" | "err" | "signal" | "mute"; children: ReactNode; title?: string }) {
  return <span className={`pill ${kind}`} title={title}>{children}</span>;
}

/** One control that tells the whole story of a track: queue it, or see where it is. */
export function StateControl({ track, busy }: { track: CatTrack; busy: boolean }) {
  const { queueTracks } = useQueueing();
  const refresh = useRefreshJobs();
  const toast = useToast();
  const s: TrackState = track.state;
  if (busy) return <div className="state"><div className="ring spin" role="status" aria-label="Queuing" /></div>;
  if (s.kind === "library") return <div className="state"><Pill kind="ok"><Check width={13} height={13} />In library</Pill></div>;
  if (s.kind === "queued") return <div className="state"><Pill kind="signal">Queued</Pill></div>;
  if (s.kind === "active") {
    const pct = Math.round((s.progress || 0) * 100);
    return (
      <div className="state row tight" title={JOB_WORD[s.status] ?? s.status}>
        <span className="muted" style={{ fontSize: 12 }}>{JOB_WORD[s.status] ?? s.status}</span>
        <div className="ring" style={{ ["--p" as string]: pct }} role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}><span>{pct}</span></div>
      </div>
    );
  }
  if (s.kind === "review") return <div className="state"><Link className="pill warn" to={`/inbox/${s.item_id}`}>Needs you</Link></div>;
  if (s.kind === "failed") {
    return (
      <div className="state row tight">
        <span title={s.error}><Pill kind="err">Failed</Pill></span>
        <button className="btn sm icon" aria-label={`Retry ${track.title}`} onClick={() => post(`/api/queue/${s.item_id}/retry`).then(() => { toast.push({ kind: "info", text: "Trying again" }); refresh(); }).catch((e) => toast.push({ kind: "err", text: errorText(e) }))}><Retry width={16} height={16} /></button>
      </div>
    );
  }
  return (
    <div className="state">
      <button className="btn signal sm" aria-label={`Queue ${track.title}`} onClick={() => queueTracks([track], track.title)}><Plus width={16} height={16} />Queue</button>
    </div>
  );
}

export function PreviewButton({ track }: { track: CatTrack }) {
  const { playing, progress, toggle } = usePlayer();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const on = playing === track.dz_id;
  const go = () => {
    if (on || track.preview_url) { toggle(track.dz_id, track.preview_url); return; }
    setBusy(true);
    get<{ url: string }>(`/api/browse/track/${track.dz_id}/preview`)
      .then((r) => (r.url ? toggle(track.dz_id, r.url) : toast.push({ kind: "info", text: "No preview for this one" })))
      .catch((e) => toast.push({ kind: "err", text: errorText(e) })).finally(() => setBusy(false));
  };
  return (
    <div className="preview">
      <Cover src={track.cover_url} name={track.album || track.title} />
      {(track.preview_url || track.preview_later) && (
        <button className={`pbtn ${on ? "on" : ""}`} aria-label={`${on ? "Pause" : "Preview"} ${track.title}`} aria-pressed={on} disabled={busy} onClick={go}>
          {on ? <Pause /> : <Play />}
        </button>
      )}
      {on && <div className="pbar" style={{ width: `${progress * 100}%` }} />}
    </div>
  );
}

/** The small play button on an album's numbered rows (the cover is the album's own, so no cover here). The slot is
 * kept when there is no preview so titles stay in line down the list. */
function RowPreview({ track }: { track: CatTrack }) {
  const { playing, toggle } = usePlayer();
  const on = playing === track.dz_id;
  if (!track.preview_url) return <span style={{ width: 32, height: 32 }} aria-hidden />;
  return (
    <button className="btn quiet icon sm" style={{ width: 32, minHeight: 32 }} aria-label={`${on ? "Pause" : "Preview"} ${track.title}`} aria-pressed={on} onClick={() => toggle(track.dz_id, track.preview_url)}>
      {on ? <Pause width={16} height={16} /> : <Play width={16} height={16} />}
    </button>
  );
}

export function TrackRow({ track, ord, selected, onSelect, hideAlbum = false, hideArtist = false, note, actions }: {
  track: CatTrack; ord?: number; selected?: boolean; onSelect?: (on: boolean) => void; hideAlbum?: boolean; hideArtist?: boolean; note?: ReactNode; actions?: ReactNode;
}) {
  const { pending } = useQueueing();
  const own = track.state.kind === "library";
  return (
    <li className={`item ${own ? "dim" : ""}`} style={onSelect ? { gridTemplateColumns: "auto auto 1fr auto" } : actions ? { gridTemplateColumns: "minmax(0, 1fr) auto" } : undefined}>
      {onSelect && <input type="checkbox" aria-label={`Select ${track.title}`} checked={!!selected} disabled={track.state.kind !== "none"} onChange={(e) => onSelect(e.target.checked)} />}
      {ord != null ? <div className="row tight"><span className="ord">{ord}</span><RowPreview track={track} /></div> : null}
      <div className="row" style={{ flexWrap: "nowrap", minWidth: 0, gap: 12 }}>
        {ord == null && <PreviewButton track={track} />}
        <div style={{ minWidth: 0 }}>
          <div className="t clamp">{track.title}{track.explicit && <> <Explicit width={13} height={13} style={{ verticalAlign: "-2px", color: "var(--ink-3)" }} /></>}</div>
          <div className="s clamp">
            {[
              !hideArtist && track.artist ? (track.artist_id ? <Link key="ar" to={`/artist/${track.artist_id}`}>{track.artist}</Link> : track.artist) : null,
              !hideAlbum && track.album ? (track.album_id ? <Link key="al" to={`/album/${track.album_id}`}>{track.album}</Link> : track.album) : null,
              track.duration_ms ? <span key="d" className="mono">{fmtDuration(track.duration_ms)}</span> : null,
              !track.preview_url && !track.preview_later ? <Pill key="np" kind="mute" title={isDeezerId(track.dz_id) ? NO_PREVIEW_HINT : undefined}>{isDeezerId(track.dz_id) ? "No preview on Deezer" : "No preview"}</Pill> : null,
            ].filter(Boolean).flatMap((x, i) => (i ? [" · ", x] : [x]))}
          </div>
          {note && <div className="s wrap">{note}</div>}
        </div>
      </div>
      {actions ? <div className="row tight" style={{ flexWrap: "nowrap" }}>{actions}<StateControl track={track} busy={pending.has(track.dz_id)} /></div>
        : <StateControl track={track} busy={pending.has(track.dz_id)} />}
    </li>
  );
}

export function Tile({ to, cover, title, sub, round, note }: { to: string; cover?: string; title: string; sub?: string; round?: boolean; note?: ReactNode }) {
  return (
    <Link className="tile" to={to} title={[title, sub].filter(Boolean).join(" · ")}>
      <Cover src={cover} name={title} size="xl" round={round} />
      <div><div className="tn">{title}</div>{sub && <div className="ts">{sub}</div>}{note}</div>
    </Link>
  );
}

/** A 30-second preview for a tile: an artist plays its most popular track, an album its first. The track list is
 * fetched when you press play (and cached under the same keys the artist and album pages use). */
export function TilePreview({ kind, id }: { kind: "artist" | "album"; id: string }) {
  const { playing, toggle } = usePlayer();
  const qc = useQueryClient();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const key = `tile:${kind}:${id}`;
  const on = playing === key;
  const go = async () => {
    if (on) { toggle(key, ""); return; }
    setBusy(true);
    try {
      const opts = { queryKey: ["browse", kind, id], staleTime: 5 * 60_000 };
      const tracks: CatTrack[] = kind === "artist"
        ? (await qc.fetchQuery({ ...opts, queryFn: () => get<{ top: CatTrack[] }>(`/api/browse/artist/${id}`) })).top
        : (await qc.fetchQuery({ ...opts, queryFn: () => get<{ album: CatAlbum; tracks: CatTrack[] }>(`/api/browse/album/${id}`) })).tracks;
      // The open catalogue has no preview links in its lists: the first song's is looked up.
      const t = tracks.find((x) => x.preview_url) ?? tracks.find((x) => x.preview_later);
      const url = !t ? "" : t.preview_url || (await get<{ url: string }>(`/api/browse/track/${t.dz_id}/preview`)).url;
      if (url) toggle(key, url); else toast.push({ kind: "info", text: isDeezerId(id) ? "No preview on Deezer for this one, so it probably can't be downloaded from there" : "No preview for this one" });
    } catch (e) {
      toast.push({ kind: "err", text: errorText(e) });
    } finally {
      setBusy(false);
    }
  };
  return (
    <button className="btn quiet sm" style={{ paddingLeft: 0 }} aria-pressed={on} aria-label={`${on ? "Pause" : "Preview"} ${kind}`} disabled={busy} onClick={go}>
      {on ? <Pause width={16} height={16} /> : <Play width={16} height={16} />}{on ? "Pause" : "Preview"}
    </button>
  );
}

/** A tile with a row of actions under it. The tile stretches, so the actions sit on one line across a grid row
 * whatever the text above them; they start at the tile's left edge (a quiet button's own padding is removed). */
export function TileCard({ children, ...tile }: Parameters<typeof Tile>[0] & { children: ReactNode }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", minWidth: 0 }}>
      <div style={{ flex: 1 }}><Tile {...tile} /></div>
      <div className="row tight" style={{ marginTop: 6, gap: 4 }}>{children}</div>
    </div>
  );
}

export function CloseButton({ onClick, label = "Close" }: { onClick: () => void; label?: string }) {
  return <button className="btn quiet icon sm" aria-label={label} onClick={onClick}><X width={18} height={18} /></button>;
}

/** Every on/off choice is a switch, never a bare checkbox. A real checkbox underneath (role="switch"), so the
 *  label text toggles it and keyboards and screen readers treat it as one. */
export function Switch({ checked, onChange, disabled, label, hint, ariaLabel }: {
  checked: boolean; onChange: (v: boolean) => void; disabled?: boolean; label?: ReactNode; hint?: ReactNode; ariaLabel?: string;
}) {
  const box = <input type="checkbox" role="switch" className="switch" aria-label={ariaLabel} checked={checked} disabled={disabled}
    onChange={(e) => onChange(e.target.checked)} />;
  if (label == null) return box;
  return (
    <label className={`switchrow${disabled ? " off" : ""}`}>
      {box}
      <span>{label}{hint && <> <span className="muted">{hint}</span></>}</span>
    </label>
  );
}

/** A titled block of a form page (Settings, Account). One width for every page's fields, so they line up. */
export function Section({ id, title, hint, children }: { id?: string; title: string; hint?: string; children: ReactNode }) {
  return (
    <section id={id} className="formsec">
      <h2>{title}</h2>{hint && <p className="muted" style={{ margin: "2px 0 12px" }}>{hint}</p>}
      <div className="stack" style={{ marginTop: 12 }}>{children}</div>
    </section>
  );
}
