import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { AlbumTile } from "../components/albums";
import { LibraryHead } from "../components/heads";
import { Pause, Play } from "../components/icons";
import Menu, { MenuItem } from "../components/Menu";
import { OwnList, SongRow } from "../components/rows";
import { PlayButtons } from "../components/ServerActions";
import { PlayOnArt, Tile } from "../components/tiles";
import { BackLink, Empty, EntityHead, ErrorState, PageHead, SectionHead, Skeleton, TileSkeleton } from "../components/ui";
import { del, errorText, get, patch } from "../lib/api";
import { ago, fmtLong, plural, usePlayerEdit, usePlayerOn, useTitle } from "../lib/hooks";
import { useMusic, type PlayTrack } from "../lib/music";
import { artistPath } from "../lib/paths";
import { usePlayer } from "../lib/player";
import { useToast } from "../lib/toast";
import type { Genre, NowPlayingEntry, ServerAlbum, ServerInfo, ServerPlaylist, ServerShare, ServerTrack, Starred, Station } from "../lib/types";

// The Library's pages that come from your music server: what you played, added and rated, your favourites, its genres,
// playlists, radio stations and shared links. The songs play from your library as usual.

const enc = encodeURIComponent;
const strip = (ts: ServerTrack[]): PlayTrack[] => ts.map(({ pos: _pos, ...t }) => t);

/** The pages need the player (a Subsonic login): say how to turn it on instead of failing on every list. */
function Head({ children }: { children: ReactNode }) {
  const on = usePlayerOn();
  return <><LibraryHead />{on ? children : <Empty title="Connect your music server">Add yours in <Link to="/account">Account</Link>: Navidrome, BPM Tagger, Browsy or another Subsonic server (or set NAVIDROME_URL, NAVIDROME_USER and NAVIDROME_PASS) to see this.</Empty>}</>;
}

const SHELVES: [string, string][] = [["recent", "Played lately"], ["newest", "Added lately"], ["frequent", "Most played"], ["highest", "Top rated"], ["random", "Something random"]];

function Shelf({ type, title }: { type: string; title: string }) {
  const res = useQuery({ queryKey: ["player-shelf", type], queryFn: () => get<{ albums: ServerAlbum[] }>(`/api/player/shelf?type=${type}&size=12`) });
  if (res.isSuccess && !res.data.albums.length) return null;
  return (
    <section>
      <SectionHead title={title} />
      {res.isLoading && <TileSkeleton />}
      {res.isError && <ErrorState error={res.error} retry={() => res.refetch()} />}
      {res.isSuccess && <div className="shelf">{res.data.albums.map((a) => <AlbumTile key={a.id} server={a} />)}</div>}
    </section>
  );
}

/** The server's library scan: running now (and how far), or when it last ran. */
function ScanLine() {
  const q = useQuery({ queryKey: ["player-server"], queryFn: () => get<ServerInfo>("/api/player/server"),
    refetchInterval: (query) => (query.state.data?.scan?.scanning ? 5000 : 60_000) });
  const sc = q.data?.scan;
  if (!sc) return null;
  return (
    <p className="muted small" style={{ marginTop: 34 }} aria-live="polite">
      {sc.scanning ? `Your music server is scanning the library${sc.count != null ? `: ${sc.count} files so far` : "…"}`
        : sc.last_scan ? `Your music server last scanned the library ${ago(sc.last_scan)}${sc.count != null ? ` and found ${sc.count} files` : ""}.` : null}
    </p>
  );
}

/** Who is listening on the server right now (every account, every app); yours play from the library. */
function NowListening() {
  const m = useMusic();
  const q = useQuery({ queryKey: ["player-now-playing"], queryFn: () => get<{ playing: NowPlayingEntry[] }>("/api/player/now-playing"), refetchInterval: 30_000 });
  const list = q.data?.playing ?? [];
  if (!list.length) return null;
  return (
    <section>
      <SectionHead title="Listening now" />
      <ul className="list">
        {list.map((e, i) => (
          <SongRow key={`${e.user}:${i}`} title={e.title} cover={e.cover_url ?? ""} coverName={e.album || e.title} sub={[e.artist, e.album]}
            note={`${e.user}${e.player ? ` on ${e.player}` : ""}, ${e.minutes_ago ? `${e.minutes_ago} min ago` : "now"}`}
            hear={e.path ? { label: `Play ${e.title}`, run: () => m.play([{ path: e.path!, title: e.title, artist: e.artist, album: e.album, duration_ms: null, cover_url: e.cover_url }]) } : undefined} />
        ))}
      </ul>
    </section>
  );
}

export function ServerShelves() {
  return <Head><NowListening />{SHELVES.map(([type, title]) => <Shelf key={type} type={type} title={title} />)}<ScanLine /></Head>;
}

/** Songs of yours the server lists. The ones the library index doesn't know can't be played from here: say how many. */
function Tracks({ tracks, missing, onRemove }: { tracks: ServerTrack[]; missing: number; onRemove?: (t: ServerTrack) => void }) {
  return (
    <>
      {missing > 0 && <p className="muted">{plural(missing, "song")} here {missing === 1 ? "isn't" : "aren't"} in your library index, so {missing === 1 ? "it's" : "they're"} left out.</p>}
      <OwnList tracks={strip(tracks)} extra={onRemove && ((_t, i, close) => <MenuItem danger onClick={() => { close(); onRemove(tracks[i]); }}>Remove from this playlist</MenuItem>)} />
    </>
  );
}

export function ServerAlbumPage() {
  const { id = "" } = useParams();
  const res = useQuery({ queryKey: ["player-server-album", id], queryFn: () => get<{ album: ServerAlbum; tracks: ServerTrack[]; missing: number }>(`/api/player/server-album?id=${enc(id)}`) });
  useTitle(res.data?.album.title);
  if (res.isLoading) return <><BackLink /><Skeleton /></>;
  if (res.isError) return <><BackLink /><ErrorState error={res.error} retry={() => res.refetch()} /></>;
  const { album: a, tracks, missing } = res.data!;
  return (
    <>
      <BackLink />
      <EntityHead cover={a.cover_url} title={a.title} by={<Link to={artistPath(a.artist)}>{a.artist}</Link>} meta={[a.year, a.songs != null ? plural(a.songs, "song") : ""]}>
        {tracks.length > 0 && <PlayButtons label={`album ${a.title}`} load={async () => strip(tracks)} />}
      </EntityHead>
      {tracks.length ? <Tracks tracks={tracks} missing={missing} />
        : <Empty title="None of these songs is in your library index">Refresh the library once the files are in the music folder.</Empty>}
    </>
  );
}

export function ServerStarred() {
  const res = useQuery({ queryKey: ["player-starred"], queryFn: () => get<Starred>("/api/player/starred") });
  const d = res.data;
  return (
    <>
      <Head>
        {res.isLoading && <Skeleton rows={6} />}
        {res.isError && <ErrorState error={res.error} retry={() => res.refetch()} />}
        {d && !d.tracks.length && !d.albums.length && !d.artists.length && !d.missing &&
          <Empty title="No favourites yet">Press the heart in the full-screen player, or on an album or artist page.</Empty>}
        {d && d.artists.length > 0 && (
          <section>
            <SectionHead title="Artists" />
            <div className="grid">{d.artists.map((a) => <Tile key={a.id} to={artistPath(a.name)} cover={a.cover_url} title={a.name} sub={a.albums != null ? plural(a.albums, "album") : undefined} round />)}</div>
          </section>
        )}
        {d && d.albums.length > 0 && (
          <section>
            <SectionHead title="Albums" />
            <div className="grid">{d.albums.map((a) => <AlbumTile key={a.id} server={a} />)}</div>
          </section>
        )}
        {d && (d.tracks.length > 0 || d.missing > 0) && (
          <section>
            <SectionHead title="Songs" />
            {d.tracks.length > 0 && <div className="row tight" style={{ marginBottom: 10 }}><PlayButtons label="your favourite songs" load={async () => strip(d.tracks)} /></div>}
            <Tracks tracks={d.tracks} missing={d.missing} />
          </section>
        )}
      </Head>
    </>
  );
}

export function ServerGenres() {
  const res = useQuery({ queryKey: ["player-genres"], queryFn: () => get<{ genres: Genre[] }>("/api/player/genres") });
  return (
    <>
      <Head>
        {res.isLoading && <Skeleton rows={6} />}
        {res.isError && <ErrorState error={res.error} retry={() => res.refetch()} />}
        {res.isSuccess && !res.data.genres.length && <Empty title="No genres">Your files have no genre tags yet.</Empty>}
        {res.isSuccess && res.data.genres.length > 0 && (
          <ul className="list cols">{res.data.genres.map((g) => (
            <li key={g.name}><Link className="rowlink" to={`/library/server/genres/${enc(g.name)}`}><span className="wrap">{g.name}</span><span className="muted small num">{plural(g.songs, "song")}</span></Link></li>))}</ul>
        )}
      </Head>
    </>
  );
}

export function ServerGenre() {
  const { name = "" } = useParams();
  const res = useQuery({ queryKey: ["player-genre", name], queryFn: () => get<{ tracks: ServerTrack[]; missing: number }>(`/api/player/genre?name=${enc(name)}&n=500`) });
  const albums = useQuery({ queryKey: ["player-shelf", "byGenre", name], queryFn: () => get<{ albums: ServerAlbum[] }>(`/api/player/shelf?type=byGenre&genre=${enc(name)}&size=24`) });
  return (
    <>
      <BackLink />
      <PageHead title={name} actions={res.isSuccess && res.data.tracks.length > 0 && <PlayButtons label={name} load={async () => strip(res.data.tracks)} />} />
      {res.isLoading && <Skeleton rows={6} />}
      {res.isError && <ErrorState error={res.error} retry={() => res.refetch()} />}
      {albums.isSuccess && albums.data.albums.length > 0 && (
        <section>
          <SectionHead title="Albums" />
          <div className="grid">{albums.data.albums.map((a) => <AlbumTile key={a.id} server={a} />)}</div>
        </section>
      )}
      {res.isSuccess && (
        <section>
          <SectionHead title="Songs" />
          <Tracks tracks={res.data.tracks} missing={res.data.missing} />
        </section>
      )}
    </>
  );
}


export function ServerPlaylists() {
  const res = useQuery({ queryKey: ["player-playlists"], queryFn: () => get<{ playlists: ServerPlaylist[] }>("/api/player/playlists") });
  return (
    <>
      <Head>
        {res.isLoading && <Skeleton rows={6} />}
        {res.isError && <ErrorState error={res.error} retry={() => res.refetch()} />}
        {res.isSuccess && !res.data.playlists.length && <Empty title="No playlists yet">Use “Add to playlist” on an album, or in the full-screen player, to start one.</Empty>}
        {res.isSuccess && res.data.playlists.length > 0 && (
          <div className="grid">
            {res.data.playlists.map((p) => (
              <Tile key={p.id} to={`/library/server/playlists/${enc(p.id)}`} cover={p.cover_url} title={p.name} sub={plural(p.songs, "song")}
                note={p.managed || !p.mine ? <span className="small muted">{p.managed ? "From Spotify" : `By ${p.owner}`}</span> : undefined}
                onArt={<PlayOnArt label={p.name} load={() => get<{ tracks: ServerTrack[] }>(`/api/player/playlists/${enc(p.id)}`).then((r) => strip(r.tracks))} />} />
            ))}
          </div>
        )}
      </Head>
    </>
  );
}

export function ServerPlaylistPage() {
  const { id = "" } = useParams();
  const qc = useQueryClient();
  const toast = useToast();
  const nav = useNavigate();
  const canEdit = usePlayerEdit();
  const [renaming, setRenaming] = useState<string | null>(null);
  const key = ["player-playlist", id];
  const res = useQuery({ queryKey: key, queryFn: () => get<{ playlist: ServerPlaylist; tracks: ServerTrack[]; missing: number }>(`/api/player/playlists/${enc(id)}`) });
  const fail = (e: unknown) => toast.push({ kind: "err", text: errorText(e) });
  const changed = () => { qc.invalidateQueries({ queryKey: key }); qc.invalidateQueries({ queryKey: ["player-playlists"] }); };
  const remove = useMutation({ mutationFn: (t: ServerTrack) => patch(`/api/player/playlists/${enc(id)}`, { remove: [t.pos] }), onSuccess: changed, onError: fail });
  const rename = useMutation({ mutationFn: (name: string) => patch(`/api/player/playlists/${enc(id)}`, { name }), onSuccess: () => { setRenaming(null); changed(); }, onError: fail });
  const drop = useMutation({ mutationFn: () => del(`/api/player/playlists/${enc(id)}`), onError: fail,
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["player-playlists"] }); toast.push({ kind: "ok", text: "Playlist deleted" }); nav("/library/server/playlists"); } });
  if (res.isLoading) return <><BackLink /><Skeleton /></>;
  if (res.isError) return <><BackLink /><ErrorState error={res.error} retry={() => res.refetch()} /></>;
  const { playlist: p, tracks, missing } = res.data!;
  const edit = canEdit && p.mine && !p.managed;
  const items = (close: () => void) => <>
    <MenuItem onClick={() => { close(); setRenaming(p.name); }}>Rename</MenuItem>
    <MenuItem danger disabled={drop.isPending} onClick={() => { close(); if (confirm(`Delete the playlist “${p.name}” from your music server? The songs stay in your library.`)) drop.mutate(); }}>Delete playlist</MenuItem></>;
  return (
    <>
      <BackLink />
      <EntityHead cover={p.cover_url} title={p.name} meta={[plural(p.songs, "song"), fmtLong((p.duration_s ?? 0) * 1000), p.managed ? "From Spotify" : p.mine ? "" : `By ${p.owner}`]}>
        {tracks.length > 0 ? <PlayButtons label={`playlist ${p.name}`} load={async () => strip(tracks)} share={{ kind: "playlist", playlist_id: p.id }} extra={edit ? items : undefined} />
          : edit && <Menu label={`More for ${p.name}`} small={false}>{({ close }) => items(close)}</Menu>}
      </EntityHead>
      {renaming != null && (
        <form className="row form" onSubmit={(e) => { e.preventDefault(); if (renaming.trim()) rename.mutate(renaming.trim()); }}>
          <div className="grow"><input aria-label="Playlist name" value={renaming} onChange={(e) => setRenaming(e.target.value)} autoFocus /></div>
          <button className="btn have" disabled={rename.isPending || !renaming.trim()}>Save</button>
          <button type="button" className="btn quiet" onClick={() => setRenaming(null)}>Cancel</button>
        </form>
      )}
      {p.comment && <p className="ink2 prose">{p.comment}</p>}
      {p.managed && <p className="muted">This is a copy of a Spotify playlist you watch: change it on Spotify.</p>}
      {tracks.length || missing ? <Tracks tracks={tracks} missing={missing} onRemove={edit && !remove.isPending ? (t) => remove.mutate(t) : undefined} />
        : <Empty title="This playlist is empty">Choose “Add to playlist” in the menu of a song or an album.</Empty>}
    </>
  );
}

/** The internet radio stations set up on the music server. They play straight from the station (a page served over
 *  https can't play an http stream: the browser blocks it). */
export function ServerStations() {
  const res = useQuery({ queryKey: ["player-stations"], queryFn: () => get<{ stations: Station[] }>("/api/player/stations") });
  const p = usePlayer();
  return (
    <>
      <Head>
        {res.isLoading && <Skeleton rows={4} />}
        {res.isError && <ErrorState error={res.error} retry={() => res.refetch()} />}
        {res.isSuccess && !res.data.stations.length && <Empty title="No stations">Add internet radio stations in your music server (in Navidrome, as an admin) and they show up here.</Empty>}
        {res.isSuccess && res.data.stations.length > 0 && (
          <ul className="list">
            {res.data.stations.map((r) => {
              const on = p.playing === `radio:${r.id}`;
              const blocked = window.location.protocol === "https:" && r.stream_url.startsWith("http:");
              return (
                <li key={r.id} className="song">
                  <button className={`btn icon ${on ? "have" : ""}`} aria-label={on ? `Stop ${r.name}` : `Play ${r.name}`} disabled={blocked}
                    onClick={() => p.toggle(`radio:${r.id}`, r.stream_url)}>{on ? <Pause /> : <Play />}</button>
                  <div className="wrap"><div className="t">{r.name}</div>{blocked && <div className="s">Its stream isn't https, so this page can't play it.</div>}</div>
                  <div className="end">{r.homepage && <a className="btn quiet sm" href={r.homepage} target="_blank" rel="noreferrer">Website</a>}</div>
                </li>
              );
            })}
          </ul>
        )}
      </Head>
    </>
  );
}

/** The public links you made on the music server, how often they were opened, and a way to take them down. */
export function ServerShares() {
  const qc = useQueryClient();
  const toast = useToast();
  const res = useQuery({ queryKey: ["player-shares"], queryFn: () => get<{ shares: ServerShare[] }>("/api/player/shares") });
  const drop = useMutation({ mutationFn: (id: string) => del(`/api/player/shares/${enc(id)}`),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["player-shares"] }); toast.push({ kind: "ok", text: "Link taken down" }); },
    onError: (e) => toast.push({ kind: "err", text: errorText(e) }) });
  const copy = (url: string) => navigator.clipboard?.writeText(url).then(() => toast.push({ kind: "ok", text: "Link copied" }), () => undefined);
  return (
    <>
      <Head>
        {res.isLoading && <Skeleton rows={4} />}
        {res.isError && <ErrorState error={res.error} retry={() => res.refetch()} />}
        {res.isSuccess && !res.data.shares.length && <Empty title="No shared links">Choose “Share a link” in the menu of a song, an album or a playlist. Your music server must allow sharing.</Empty>}
        {res.isSuccess && res.data.shares.length > 0 && (
          <ul className="list">
            {res.data.shares.map((sh) => (
              <li key={sh.id} className="song nolead">
                <div className="wrap">
                  <div className="t">{sh.description || sh.title || sh.url}</div>
                  <div className="s"><a href={sh.url} target="_blank" rel="noreferrer">{sh.url}</a></div>
                  <div className="s"><span>{plural(sh.items, "song")}</span><span>{plural(sh.visits, "visit")}</span><span>{sh.expires ? `Expires ${new Date(sh.expires).toLocaleDateString()}` : "Never expires"}</span></div>
                </div>
                <div className="end">
                  <button className="btn sm" onClick={() => copy(sh.url)}>Copy</button>
                  {sh.mine !== false && <button className="btn quiet sm danger" disabled={drop.isPending} onClick={() => { if (confirm("Take this link down? Anyone who has it can no longer listen.")) drop.mutate(sh.id); }}>Take down</button>}
                </div>
              </li>
            ))}
          </ul>
        )}
      </Head>
    </>
  );
}
