import { useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { errorText, get } from "../lib/api";
import { usePlayerOn } from "../lib/hooks";
import { useMusic, type PlayTrack } from "../lib/music";
import { usePlayer } from "../lib/player";
import { useToast } from "../lib/toast";
import type { CatAlbum, CatTrack, LibAlbumPage } from "../lib/types";
import { Pause, Play } from "./icons";
import { Cover, isDeezerId } from "./ui";

/** A cover with its name. `onArt` is the button on the cover (Play for yours, a preview for the rest), `strip` says how
 *  much of it you have, `menu` holds what is seldom needed, `children` the one action the page is about. */
export function Tile({ to, cover, title, sub, round, onArt, strip, note, menu, children }: {
  to: string; cover?: string; title: string; sub?: ReactNode; round?: boolean; onArt?: ReactNode; strip?: ReactNode; note?: ReactNode; menu?: ReactNode; children?: ReactNode;
}) {
  return (
    <div className="tile">
      <div className="art"><Link to={to} aria-hidden tabIndex={-1}><Cover src={cover} name={title} size="xl" round={round} /></Link>{onArt}</div>
      <div className="txt"><div className="grow"><Link className="tn clamp2" style={{ textDecoration: "none" }} to={to}>{title}</Link>{sub && <div className="ts clamp2">{sub}</div>}</div>{menu}</div>
      {strip}{note && <div className="note">{note}</div>}{children && <div className="acts">{children}</div>}
    </div>
  );
}

/** The songs of an album in your library, as the player wants them. */
export const albumTracks = (a: LibAlbumPage): PlayTrack[] => a.tracks_list.map((t) => ({ path: t.path, title: t.title, artist: t.artist || a.artist,
  album: a.title === "(no album)" ? "" : a.title, duration_ms: t.duration_ms, cover_url: a.cover_url }));
export const loadAlbum = (artist: string, album: string) => get<LibAlbumPage>(`/api/library/album?artist=${encodeURIComponent(artist)}&album=${encodeURIComponent(album)}`).then(albumTracks);

/** Play on a cover of yours. Nothing while the player is off. */
export function PlayOnArt({ label, load }: { label: string; load: () => Promise<PlayTrack[]> }) {
  const on = usePlayerOn(), m = useMusic(), toast = useToast();
  const [busy, setBusy] = useState(false);
  if (!on) return null;
  const go = () => { setBusy(true); load().then((ts) => (ts.length ? m.play(ts) : toast.push({ kind: "info", text: "None of these songs is in your library" }))).catch((e) => toast.push({ kind: "err", text: errorText(e) })).finally(() => setBusy(false)); };
  return <button className="btn have icon onart" aria-label={`Play ${label}`} disabled={busy} onClick={go}><Play /></button>;
}

/** A 30-second preview on a cover: an artist plays its most popular song, an album its first. The list is fetched when
 *  you press it (and cached under the same keys the artist and album pages use). */
export function PreviewOnArt({ kind, id, label }: { kind: "artist" | "album"; id: string; label: string }) {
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
  return <button className={`btn icon onart ${on ? "on" : ""}`} aria-label={`${on ? "Stop" : "Preview"} ${label}`} aria-pressed={on} title="Hear 30 seconds" disabled={busy} onClick={go}>{on ? <Pause /> : <Play />}</button>;
}
