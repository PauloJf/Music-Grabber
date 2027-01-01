import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { errorText, get, post, patch } from "../lib/api";
import { plural, usePlayerEdit, usePlayerShare, usePlayerOn } from "../lib/hooks";
import { useMusic, type PlayTrack } from "../lib/music";
import { albumPath, artistPath } from "../lib/paths";
import { useToast } from "../lib/toast";
import type { ServerPlaylist } from "../lib/types";
import { Heart, Play, Radio, Shuffle } from "./icons";
import Menu, { MenuItem, MenuLink, type MenuApi } from "./Menu";
import { OwnList } from "./rows";
import { SectionHead } from "./ui";

const enc = encodeURIComponent;

/** A heart for an album or an artist, kept on your music server. Hidden while the player is off, and for an album or
 * artist the server does not have (yet). */
export function ItemStar({ kind, artist, album = "" }: { kind: "album" | "artist"; artist: string; album?: string }) {
  const on = usePlayerEdit();
  const qc = useQueryClient();
  const toast = useToast();
  const key = ["player-item", kind, artist, album];
  const q = useQuery({ queryKey: key, enabled: on, retry: false, staleTime: 60_000,
    queryFn: () => get<{ id: string; starred: boolean }>(`/api/player/item?kind=${kind}&artist=${enc(artist)}${kind === "album" ? `&album=${enc(album)}` : ""}`) });
  if (!on || !q.data) return null;
  const d = q.data;
  const toggle = () => {
    qc.setQueryData(key, { ...d, starred: !d.starred });                  // at once; undone if the server says no
    post("/api/player/item/star", { kind, artist, album, starred: !d.starred })
      .then(() => qc.invalidateQueries({ queryKey: ["player-starred"] }))
      .catch((e) => { qc.setQueryData(key, d); toast.push({ kind: "err", text: errorText(e) }); });
  };
  const what = kind === "album" ? album : artist;
  return (
    <button className={`btn quiet icon heart ${d.starred ? "on" : ""}`} aria-pressed={d.starred} onClick={toggle}
      aria-label={d.starred ? `Remove ${what} from favourites` : `Add ${what} to favourites`} title={d.starred ? "In your favourites" : "Add to favourites"}>
      <Heart />
    </button>
  );
}

/** Pick one of your playlists on the music server for some songs, or name a new one (shown inside a menu). */
export function PlaylistPicker({ paths, onDone }: { paths: () => Promise<string[]> | string[]; onDone: () => void }) {
  const [name, setName] = useState("");
  const qc = useQueryClient();
  const toast = useToast();
  const lists = useQuery({ queryKey: ["player-playlists"], queryFn: () => get<{ playlists: ServerPlaylist[] }>("/api/player/playlists") });
  const done = (r: { added: number; missing: number }, where: string) => {
    onDone();
    qc.invalidateQueries({ queryKey: ["player-playlists"] });
    qc.invalidateQueries({ queryKey: ["player-playlist"] });
    const skipped = r.missing ? ` (${r.missing} not on the server yet)` : "";
    toast.push({ kind: r.added ? "ok" : "info", text: `${r.added ? `Added ${plural(r.added, "song")} to` : "Nothing added to"} “${where}”${skipped}` });
  };
  const fail = (e: unknown) => toast.push({ kind: "err", text: errorText(e) });
  const addTo = useMutation({ mutationFn: async (p: ServerPlaylist) => patch<{ added: number; missing: number }>(`/api/player/playlists/${enc(p.id)}`, { add: await paths() }),
    onSuccess: (r, p) => done(r, p.name), onError: fail });
  const create = useMutation({ mutationFn: async (n: string) => post<{ added: number; missing: number }>("/api/player/playlists", { name: n, paths: await paths() }),
    onSuccess: (r, n) => done(r, n), onError: fail });
  const busy = addTo.isPending || create.isPending;
  const mine = (lists.data?.playlists ?? []).filter((p) => p.mine && !p.managed);
  const submit = (e: FormEvent) => { e.preventDefault(); if (name.trim()) create.mutate(name.trim()); };
  return (
    <>
      <form onSubmit={submit}>
        <input aria-label="New playlist name" placeholder="New playlist" value={name} onChange={(e) => setName(e.target.value)} />
        <button className="btn have" disabled={busy || !name.trim()}>Create</button>
      </form>
      {lists.isLoading && <p className="muted">Loading…</p>}
      {lists.isError && <p className="muted">{errorText(lists.error)}</p>}
      {mine.map((p) => <MenuItem key={p.id} disabled={busy} onClick={() => addTo.mutate(p)}><span className="wrap">{p.name}</span><span className="muted num">{p.songs}</span></MenuItem>)}
      {lists.isSuccess && mine.length === 0 && <p className="muted">No playlists of yours yet.</p>}
    </>
  );
}

/** Make a public link on the music server (it must allow sharing) and copy it. */
export function useShare() {
  const qc = useQueryClient();
  const toast = useToast();
  return (body: Record<string, unknown>) => post<{ share: { url: string } }>("/api/player/shares", body).then(async ({ share }) => {
    qc.invalidateQueries({ queryKey: ["player-shares"] });
    let copied = false;
    try { await navigator.clipboard?.writeText(share.url); copied = !!navigator.clipboard; } catch { /* not allowed here */ }
    toast.push({ kind: "ok", text: copied ? `Link copied: ${share.url}` : `Share link: ${share.url}` });
  }).catch((e) => { toast.push({ kind: "err", text: errorText(e) }); qc.invalidateQueries({ queryKey: ["status"] }); });
}

/** Save a song's original file from the music server to this device. */
function useSaveFile() {
  const toast = useToast();
  return (path: string) => post<{ url: string }>("/api/player/download", { path })
    .then(({ url }) => { const a = document.createElement("a"); a.href = url; a.download = ""; document.body.appendChild(a); a.click(); a.remove(); })
    .catch((e) => toast.push({ kind: "err", text: errorText(e) }));
}

/** What the dots on a song of yours offer. `links` adds its album and artist pages, for lists that don't show them. */
export function SongMenu({ track, label, extra, links = true, queue = true }: { track?: PlayTrack; label?: string; extra?: (close: () => void) => ReactNode; links?: boolean; queue?: boolean }) {
  const on = usePlayerOn(), edit = usePlayerEdit(), sharing = usePlayerShare(), m = useMusic(), share = useShare(), save = useSaveFile();
  if (!extra && !(track && (on || links))) return null;
  const then = (close: () => void, fn: () => void) => () => { close(); fn(); };
  return (
    <Menu label={`More for ${track?.title ?? label ?? "this song"}`}>{({ close, show }: MenuApi) => <>
      {track && on && queue && <MenuItem onClick={then(close, () => m.playNext([track]))}>Play next</MenuItem>}
      {track && on && queue && <MenuItem onClick={then(close, () => m.add([track]))}>Add to play queue</MenuItem>}
      {track && edit && <MenuItem onClick={() => show(<PlaylistPicker paths={() => [track.path]} onDone={close} />)}>Add to playlist</MenuItem>}
      {track && links && track.artist && track.album && <MenuLink to={albumPath(track.artist, track.album)} onClick={close}>Go to album</MenuLink>}
      {track && links && track.artist && <MenuLink to={artistPath(track.artist)} onClick={close}>Go to artist</MenuLink>}
      {track && sharing && <MenuItem onClick={then(close, () => { share({ kind: "track", path: track.path }); })}>Share a link</MenuItem>}
      {track && on && <MenuItem onClick={then(close, () => { save(track.path); })}>Save file to this device</MenuItem>}
      {extra?.(close)}
    </>}</Menu>
  );
}

/** Play, Shuffle and the dots for a whole album, artist or playlist, its songs fetched (or built) on demand. `children`
 *  goes between them and the dots; `share` and `extra` are more menu items. Nothing plays while the player is off. */
export function PlayButtons({ load, label, share: shared, extra, children }: {
  load: () => Promise<PlayTrack[]>; label: string; share?: Record<string, unknown>; extra?: (close: () => void) => ReactNode; children?: ReactNode;
}) {
  const on = usePlayerOn(), edit = usePlayerEdit(), sharing = usePlayerShare();
  const m = useMusic();
  const toast = useToast();
  const share = useShare();
  const [busy, setBusy] = useState(false);
  const go = (fn: (ts: PlayTrack[]) => void) => () => {
    setBusy(true);
    load().then((ts) => (ts.length ? fn(ts) : toast.push({ kind: "info", text: "None of these songs is in your library" }))).catch((e) => toast.push({ kind: "err", text: errorText(e) })).finally(() => setBusy(false));
  };
  return (
    <>
      {on && <button className="btn have" disabled={busy} aria-label={`Play ${label}`} onClick={go((ts) => m.play(ts))}><Play />Play</button>}
      {children}
      {on && <button className="btn quiet icon phone-off" disabled={busy} aria-label={`Shuffle ${label}`} title="Shuffle" onClick={go((ts) => m.play(ts, 0, { shuffle: true }))}><Shuffle /></button>}
      {(on || extra) && <Menu label={`More for ${label}`} small={false}>{({ close, show }: MenuApi) => <>
        {on && <MenuItem className="phone-only" onClick={() => { close(); go((ts) => m.play(ts, 0, { shuffle: true }))(); }}>Shuffle</MenuItem>}
        {on && <MenuItem onClick={() => { close(); go((ts) => m.playNext(ts))(); }}>Play next</MenuItem>}
        {on && <MenuItem onClick={() => { close(); go((ts) => m.add(ts))(); }}>Add to play queue</MenuItem>}
        {edit && <MenuItem onClick={() => show(<PlaylistPicker paths={() => load().then((ts) => ts.map((t) => t.path))} onDone={close} />)}>Add to playlist</MenuItem>}
        {sharing && shared && <MenuItem onClick={() => { close(); share(shared); }}>Share a link</MenuItem>}
        {extra?.(close)}
      </>}</Menu>}
    </>
  );
}

interface ArtistInfoData {
  id: string; name: string; bio: string; lastfm_url: string; similar: { id: string; name: string; local: boolean }[];
  top: PlayTrack[]; top_missing: number;
}
const useArtistInfo = (name: string) => useQuery({ queryKey: ["player-artist-info", name], enabled: usePlayerOn(), retry: false, staleTime: 10 * 60_000,
  queryFn: () => get<ArtistInfoData>(`/api/player/artist-info?name=${enc(name)}`) });

/** Songs like this artist's that you have, chosen by the music server. */
export function ArtistRadio({ name }: { name: string }) {
  const q = useArtistInfo(name), m = useMusic(), toast = useToast();
  if (!q.data) return null;
  const radio = () => get<{ tracks: PlayTrack[] }>(`/api/player/radio?artist=${enc(name)}`)
    .then(({ tracks }) => (tracks.length ? m.play(tracks) : toast.push({ kind: "info", text: "Your music server knows no songs like these that you have" })))
    .catch((e) => toast.push({ kind: "err", text: errorText(e) }));
  return <button className="btn" onClick={radio}><Radio />Artist radio</button>;
}

/** The songs of theirs you have that are played most (Last.fm, through the music server). */
export function ArtistTop({ name }: { name: string }) {
  const q = useArtistInfo(name);
  if (!q.data?.top.length) return null;
  return <section><SectionHead title="Most played" /><OwnList tracks={q.data.top} cover={!!q.data.top[0].cover_url} ord={(i) => i + 1} sub={(t) => [t.album]} /></section>;
}

/** A biography and artists like them, from the music server. Nothing shows when it has nothing. */
export function ArtistInfo({ name }: { name: string }) {
  const q = useArtistInfo(name);
  if (!q.data) return null;
  const d = q.data;
  return (
    <>
      {d.similar.length > 0 && (
        <section>
          <SectionHead title="Similar artists" />
          <div className="chips">{d.similar.map((a) => a.local
            ? <Link key={a.id || a.name} className="chip text" to={artistPath(a.name)}>{a.name}</Link>
            : <Link key={a.id || a.name} className="chip text muted" to={`/discover?q=${enc(a.name)}&t=artist`} title="Not in your library: look for it">{a.name}</Link>)}</div>
        </section>
      )}
      {d.bio && <section><SectionHead title={`About ${name}`} /><Notes text={d.bio} link={d.lastfm_url} /></section>}
    </>
  );
}

function Notes({ text, link }: { text: string; link?: string }) {
  const [more, setMore] = useState(false);
  return (
    <div className="prose ink2">
      <p className={more ? "" : "clamp3"} style={{ margin: "0 0 6px" }}>{text}</p>
      <div className="row"><button className="btn link small" onClick={() => setMore(!more)}>{more ? "Show less" : "Read more"}</button>
        {link && <a className="btn link small" href={link} target="_blank" rel="noreferrer">Last.fm</a>}</div>
    </div>
  );
}

/** An album's notes from the music server (Last.fm's description, through it), when it has any. */
export function AlbumNotes({ artist, album }: { artist: string; album: string }) {
  const on = usePlayerOn();
  const q = useQuery({ queryKey: ["player-album-info", artist, album], enabled: on, retry: false, staleTime: 10 * 60_000,
    queryFn: () => get<{ notes: string; lastfm_url: string }>(`/api/player/album-info?artist=${enc(artist)}&album=${enc(album)}`) });
  if (!on || !q.data?.notes) return null;
  return <section><SectionHead title="About this album" /><Notes text={q.data.notes} /></section>;
}
