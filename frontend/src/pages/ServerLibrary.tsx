import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, NavLink, useNavigate, useParams } from "react-router-dom";
import { Cover, Empty, Eq, ErrorState, Pill, Skeleton, Tile } from "../components/ui";
import { Pause, Play, Plus, X } from "../components/icons";
import { ShareButton } from "../components/ServerActions";
import { del, errorText, get, patch } from "../lib/api";
import { ago, fmtDuration, showActiveTab, usePlayerOn } from "../lib/hooks";
import { usePlayer } from "../lib/player";
import { useMusic, type PlayTrack } from "../lib/music";
import { useToast } from "../lib/toast";
import type { Genre, NowPlayingEntry, ServerAlbum, ServerInfo, ServerPlaylist, ServerShare, ServerTrack, Starred, Station } from "../lib/types";
import { BackLink } from "./Artist";
import { PlayButtons, albumPath, artistPath } from "./LibraryBrowse";
import { LibraryTabs } from "./Owned";

// The Library's Listening pages: what your music server knows about your listening (recently added, played, most
// played, top rated), your favourites, its genres and its playlists. The tracks play from your library as usual.

const enc = encodeURIComponent;
const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
export const serverAlbumPath = (a: ServerAlbum) => (a.local ? albumPath(a.artist, a.title) : `/library/server/albums/${enc(a.id)}`);

function ServerNav() {
  const cls = ({ isActive }: { isActive: boolean }) => (isActive ? "on" : "");
  return (
    <nav className="seg tabs" ref={showActiveTab} aria-label="Listening" style={{ margin: "12px 0 4px" }}>
      <NavLink to="/library/server" end className={cls}>Shelves</NavLink>
      <NavLink to="/library/server/starred" className={cls}>Favourites</NavLink>
      <NavLink to="/library/server/genres" className={cls}>Genres</NavLink>
      <NavLink to="/library/server/playlists" className={cls}>Playlists</NavLink>
      <NavLink to="/library/server/radio" className={cls}>Radio</NavLink>
      <NavLink to="/library/server/shares" className={cls}>Shares</NavLink>
    </nav>
  );
}

function Head({ title, children }: { title: string; children: string }) {
  return (
    <>
      <section className="hero" style={{ paddingBottom: 0 }}>
        <div className="eyebrow">Library · your music server</div><h1>{title}</h1>
        <p>{children}</p>
      </section>
      <LibraryTabs />
      <ServerNav />
    </>
  );
}

/** The pages need the player (a Subsonic login): say how to turn it on instead of failing on every list. */
function NeedsPlayer({ children }: { children: React.ReactNode }) {
  const on = usePlayerOn();
  if (!on) return <Empty title="Connect your music server">Add your Navidrome login in Account (or set NAVIDROME_URL, NAVIDROME_USER and NAVIDROME_PASS) to see your listening here.</Empty>;
  return <>{children}</>;
}

const albumSub = (a: ServerAlbum) => [a.artist, a.year ? String(a.year) : "", a.play_count ? plural(a.play_count, "play") : ""].filter(Boolean).join(" · ");
const AlbumTile = ({ a }: { a: ServerAlbum }) => (
  <Tile to={serverAlbumPath(a)} cover={a.cover_url} title={a.title} sub={albumSub(a)} note={a.local ? undefined : <Pill kind="mute">not in the index</Pill>} />
);

const SHELVES: [string, string][] = [["recent", "Played lately"], ["newest", "Recently added"], ["frequent", "Most played"], ["highest", "Top rated"], ["random", "Something random"]];

function Shelf({ type, title }: { type: string; title: string }) {
  const res = useQuery({ queryKey: ["player-shelf", type], queryFn: () => get<{ albums: ServerAlbum[] }>(`/api/player/shelf?type=${type}&size=12`) });
  if (res.isSuccess && !res.data.albums.length) return null;
  return (
    <section>
      <div className="sectionhead"><h2>{title}</h2></div>
      {res.isLoading && <Skeleton rows={2} />}
      {res.isError && <ErrorState error={res.error} retry={() => res.refetch()} />}
      {res.isSuccess && <div className="grid">{res.data.albums.map((a) => <AlbumTile key={a.id} a={a} />)}</div>}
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
    <p className="muted" style={{ margin: "10px 0 0", fontSize: 13 }} aria-live="polite">
      {sc.scanning ? `Your music server is scanning the library${sc.count != null ? `: ${sc.count} files so far` : "…"}`
        : sc.last_scan ? `Library last scanned ${ago(sc.last_scan)}${sc.count != null ? ` · ${sc.count} files` : ""}` : null}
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
      <div className="sectionhead"><h2>Listening now</h2></div>
      <ul className="list nowlist">
        {list.map((e, i) => (
          <li key={`${e.user}:${i}`} className="item">
            <Cover src={e.cover_url} name={e.album || e.title} />
            <div style={{ minWidth: 0 }}>
              <div className="t wrap">{e.title}</div>
              <div className="s wrap">{[e.artist, e.album].filter(Boolean).join(" · ")}</div>
              <div className="muted" style={{ fontSize: 12 }}>{e.user}{e.player ? ` on ${e.player}` : ""}{e.minutes_ago ? `, ${e.minutes_ago} min ago` : ", now"}</div>
            </div>
            {e.path ? <button className="btn quiet icon sm" aria-label={`Play ${e.title}`}
              onClick={() => m.play([{ path: e.path!, title: e.title, artist: e.artist, album: e.album, duration_ms: null, cover_url: e.cover_url }])}><Play width={16} height={16} /></button> : <span />}
          </li>
        ))}
      </ul>
    </section>
  );
}

export function ServerShelves() {
  return (
    <>
      <Head title="Listening">Your albums as your music server sees them: what you played lately, added, play most and rate highest.</Head>
      <NeedsPlayer>
        <ScanLine />
        <NowListening />
        {SHELVES.map(([type, title]) => <Shelf key={type} type={type} title={title} />)}
      </NeedsPlayer>
    </>
  );
}

/** A list of library tracks from the server: each plays the list from there, or joins the queue. */
function Tracks({ tracks, missing, onRemove }: { tracks: ServerTrack[]; missing: number; onRemove?: (t: ServerTrack) => void }) {
  const m = useMusic();
  const playing = m.current?.path;
  const plain: PlayTrack[] = tracks.map(({ pos: _pos, ...t }) => t);
  return (
    <>
      {missing > 0 && <p className="muted" style={{ margin: "4px 0 10px" }}>{plural(missing, "track")} here {missing === 1 ? "isn't" : "aren't"} in your library index, so {missing === 1 ? "it's" : "they're"} left out.</p>}
      <ul className="list">
        {tracks.map((t, i) => (
          <li key={`${t.pos}:${t.path}`} className="item" style={{ gridTemplateColumns: "auto 1fr auto" }}>
            <span className="ord">{playing === t.path ? <Eq playing={m.playing} /> : i + 1}</span>
            <button className="qjump" aria-label={`Play ${t.title}`} aria-current={playing === t.path ? "true" : undefined} onClick={() => m.play(plain, i)}>
              <span className="t wrap" style={playing === t.path ? { color: "var(--signal)" } : undefined}>{t.title}</span>
              <span className="s wrap">{[t.artist, t.album].filter(Boolean).join(" · ")}</span>
            </button>
            <div className="row tight">
              <span className="muted mono">{fmtDuration(t.duration_ms)}</span>
              <button className="btn quiet icon sm" aria-label={`Add ${t.title} to the queue`} onClick={() => m.add([plain[i]])}><Plus width={16} height={16} /></button>
              {onRemove && <button className="btn quiet icon sm" aria-label={`Remove ${t.title} from the playlist`} onClick={() => onRemove(t)}><X width={16} height={16} /></button>}
            </div>
          </li>
        ))}
      </ul>
    </>
  );
}

const strip = (ts: ServerTrack[]): PlayTrack[] => ts.map(({ pos: _pos, ...t }) => t);

export function ServerAlbumPage() {
  const { id = "" } = useParams();
  const res = useQuery({ queryKey: ["player-server-album", id], queryFn: () => get<{ album: ServerAlbum; tracks: ServerTrack[]; missing: number }>(`/api/player/server-album?id=${enc(id)}`) });
  if (res.isLoading) return <><BackLink /><Skeleton /></>;
  if (res.isError) return <><BackLink /><ErrorState error={res.error} retry={() => res.refetch()} /></>;
  const { album: a, tracks, missing } = res.data!;
  return (
    <>
      <BackLink />
      <header className="row" style={{ flexWrap: "nowrap", gap: 16, margin: "6px 0 8px", alignItems: "flex-end" }}>
        <Cover src={a.cover_url} name={a.title} size="lg" />
        <div style={{ minWidth: 0 }}>
          <div className="eyebrow">Album on your music server</div>
          <h1>{a.title}</h1>
          <div><Link to={artistPath(a.artist)}>{a.artist}</Link></div>
          <div className="muted mono">{[a.year, a.songs != null ? plural(a.songs, "track") : ""].filter(Boolean).join(" · ")}</div>
        </div>
      </header>
      {tracks.length > 0 && <PlayButtons label={`album ${a.title}`} load={async () => strip(tracks)} />}
      {tracks.length ? <Tracks tracks={tracks} missing={missing} />
        : <Empty title="None of these tracks is in your library index">Refresh the library index once the files are in the music folder.</Empty>}
    </>
  );
}

export function ServerStarred() {
  const res = useQuery({ queryKey: ["player-starred"], queryFn: () => get<Starred>("/api/player/starred") });
  const d = res.data;
  return (
    <>
      <Head title="Favourites">The songs, albums and artists you starred on your music server.</Head>
      <NeedsPlayer>
        {res.isLoading && <Skeleton rows={6} />}
        {res.isError && <ErrorState error={res.error} retry={() => res.refetch()} />}
        {d && !d.tracks.length && !d.albums.length && !d.artists.length && !d.missing &&
          <Empty title="No favourites yet">Press the heart in the full-screen player, or on an album or artist page.</Empty>}
        {d && d.artists.length > 0 && (
          <section>
            <div className="sectionhead"><h2>Artists</h2></div>
            <div className="grid">{d.artists.map((a) => <Tile key={a.id} to={artistPath(a.name)} cover={a.cover_url} title={a.name} sub={a.albums != null ? plural(a.albums, "album") : undefined} round />)}</div>
          </section>
        )}
        {d && d.albums.length > 0 && (
          <section>
            <div className="sectionhead"><h2>Albums</h2></div>
            <div className="grid">{d.albums.map((a) => <AlbumTile key={a.id} a={a} />)}</div>
          </section>
        )}
        {d && (d.tracks.length > 0 || d.missing > 0) && (
          <section>
            <div className="sectionhead"><h2>Songs</h2></div>
            {d.tracks.length > 0 && <PlayButtons label="your favourite songs" load={async () => strip(d.tracks)} />}
            <Tracks tracks={d.tracks} missing={d.missing} />
          </section>
        )}
      </NeedsPlayer>
    </>
  );
}

export function ServerGenres() {
  const res = useQuery({ queryKey: ["player-genres"], queryFn: () => get<{ genres: Genre[] }>("/api/player/genres") });
  return (
    <>
      <Head title="Genres">Every genre your music server found in your tags, biggest first.</Head>
      <NeedsPlayer>
        {res.isLoading && <Skeleton rows={6} />}
        {res.isError && <ErrorState error={res.error} retry={() => res.refetch()} />}
        {res.isSuccess && !res.data.genres.length && <Empty title="No genres">Your files have no genre tags yet.</Empty>}
        {res.isSuccess && res.data.genres.length > 0 && (
          <ul className="list" style={{ marginTop: 10 }}>
            {res.data.genres.map((g) => (
              <li key={g.name} className="item" style={{ gridTemplateColumns: "1fr auto" }}>
                <Link className="t" to={`/library/server/genres/${enc(g.name)}`}>{g.name}</Link>
                <span className="muted mono">{plural(g.songs, "song")} · {plural(g.albums, "album")}</span>
              </li>
            ))}
          </ul>
        )}
      </NeedsPlayer>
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
      <section className="hero" style={{ paddingBottom: 0 }}><div className="eyebrow">Genre</div><h1>{name}</h1></section>
      {res.isLoading && <Skeleton rows={6} />}
      {res.isError && <ErrorState error={res.error} retry={() => res.refetch()} />}
      {res.isSuccess && res.data.tracks.length > 0 && <PlayButtons label={`genre ${name}`} load={async () => strip(res.data.tracks)} />}
      {albums.isSuccess && albums.data.albums.length > 0 && (
        <section>
          <div className="sectionhead"><h2>Albums</h2></div>
          <div className="grid">{albums.data.albums.map((a) => <AlbumTile key={a.id} a={a} />)}</div>
        </section>
      )}
      {res.isSuccess && (
        <section>
          <div className="sectionhead"><h2>Songs</h2></div>
          <Tracks tracks={res.data.tracks} missing={res.data.missing} />
        </section>
      )}
    </>
  );
}

const playlistSub = (p: ServerPlaylist) => [plural(p.songs, "track"), p.duration_s ? fmtDuration(p.duration_s * 1000) : "", p.mine ? "" : `by ${p.owner}`].filter(Boolean).join(" · ");

export function ServerPlaylists() {
  const res = useQuery({ queryKey: ["player-playlists"], queryFn: () => get<{ playlists: ServerPlaylist[] }>("/api/player/playlists") });
  return (
    <>
      <Head title="Your server's playlists">The playlists on your music server: yours, the ones others share, and the ones mirrored from Spotify.</Head>
      <NeedsPlayer>
        {res.isLoading && <Skeleton rows={6} />}
        {res.isError && <ErrorState error={res.error} retry={() => res.refetch()} />}
        {res.isSuccess && !res.data.playlists.length && <Empty title="No playlists yet">Use “Add to playlist” on an album, or in the full-screen player, to start one.</Empty>}
        {res.isSuccess && res.data.playlists.length > 0 && (
          <div className="grid" style={{ marginTop: 10 }}>
            {res.data.playlists.map((p) => (
              <Tile key={p.id} to={`/library/server/playlists/${enc(p.id)}`} cover={p.cover_url} title={p.name} sub={playlistSub(p)}
                note={p.managed ? <Pill kind="mute">from Spotify</Pill> : undefined} />
            ))}
          </div>
        )}
      </NeedsPlayer>
    </>
  );
}

export function ServerPlaylistPage() {
  const { id = "" } = useParams();
  const qc = useQueryClient();
  const toast = useToast();
  const nav = useNavigate();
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
  const editable = p.mine && !p.managed;
  return (
    <>
      <BackLink />
      <header className="row" style={{ flexWrap: "nowrap", gap: 16, margin: "6px 0 8px", alignItems: "flex-end" }}>
        <Cover src={p.cover_url} name={p.name} size="lg" />
        <div style={{ minWidth: 0 }}>
          <div className="eyebrow">Playlist on your music server</div>
          {renaming == null ? <h1>{p.name}</h1> : (
            <form className="row tight" onSubmit={(e) => { e.preventDefault(); if (renaming.trim()) rename.mutate(renaming.trim()); }}>
              <input aria-label="Playlist name" value={renaming} onChange={(e) => setRenaming(e.target.value)} autoFocus />
              <button className="btn sm primary" disabled={rename.isPending || !renaming.trim()}>Save</button>
              <button type="button" className="btn sm quiet" onClick={() => setRenaming(null)}>Cancel</button>
            </form>
          )}
          <div className="muted mono">{playlistSub(p)}</div>
          {p.comment && <p className="muted">{p.comment}</p>}
          {p.managed && <p className="muted">Mirrored from a Spotify playlist you watch: change it on Spotify.</p>}
        </div>
      </header>
      {tracks.length > 0 && <PlayButtons label={`playlist ${p.name}`} load={async () => strip(tracks)} />}
      <div className="row tight" style={{ margin: "0 0 12px" }}>
        <ShareButton body={{ kind: "playlist", playlist_id: p.id }} label={`playlist ${p.name}`} />
      </div>
      {editable && (
        <div className="row tight" style={{ margin: "0 0 12px" }}>
          {renaming == null && <button className="btn sm" onClick={() => setRenaming(p.name)}>Rename</button>}
          <button className="btn sm quiet danger" disabled={drop.isPending} onClick={() => { if (confirm(`Delete the playlist “${p.name}” from your music server? The songs stay in your library.`)) drop.mutate(); }}>Delete playlist</button>
        </div>
      )}
      {tracks.length || missing ? <Tracks tracks={tracks} missing={missing} onRemove={editable && !remove.isPending ? (t) => remove.mutate(t) : undefined} />
        : <Empty title="This playlist is empty">Use “Add to playlist” on an album, or in the full-screen player.</Empty>}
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
      <Head title="Radio">The internet radio stations on your music server.</Head>
      <NeedsPlayer>
        {res.isLoading && <Skeleton rows={4} />}
        {res.isError && <ErrorState error={res.error} retry={() => res.refetch()} />}
        {res.isSuccess && !res.data.stations.length && <Empty title="No stations">Add internet radio stations in your music server (in Navidrome, as an admin) and they show up here.</Empty>}
        {res.isSuccess && res.data.stations.length > 0 && (
          <ul className="list" style={{ marginTop: 10 }}>
            {res.data.stations.map((r) => {
              const on = p.playing === `radio:${r.id}`;
              const blocked = window.location.protocol === "https:" && r.stream_url.startsWith("http:");
              return (
                <li key={r.id} className="item" style={{ gridTemplateColumns: "auto 1fr auto" }}>
                  <button className={`btn icon ${on ? "signal" : ""}`} aria-label={on ? `Stop ${r.name}` : `Play ${r.name}`} disabled={blocked}
                    onClick={() => p.toggle(`radio:${r.id}`, r.stream_url)}>{on ? <Pause /> : <Play />}</button>
                  <div style={{ minWidth: 0 }}>
                    <div className="t wrap">{r.name}</div>
                    {blocked && <div className="muted" style={{ fontSize: 12 }}>Its stream isn't https, so this page can't play it.</div>}
                  </div>
                  {r.homepage ? <a className="btn quiet sm" href={r.homepage} target="_blank" rel="noreferrer">Website</a> : <span />}
                </li>
              );
            })}
          </ul>
        )}
      </NeedsPlayer>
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
      <Head title="Shares">Public links to your music, made with Share on a track, an album or a playlist. Anyone with a link can listen until it expires.</Head>
      <NeedsPlayer>
        {res.isLoading && <Skeleton rows={4} />}
        {res.isError && <ErrorState error={res.error} retry={() => res.refetch()} />}
        {res.isSuccess && !res.data.shares.length && <Empty title="No shared links">Use Share in the full-screen player, or on an album or playlist page. Your music server must allow sharing.</Empty>}
        {res.isSuccess && res.data.shares.length > 0 && (
          <ul className="list" style={{ marginTop: 10 }}>
            {res.data.shares.map((sh) => (
              <li key={sh.id} className="item" style={{ gridTemplateColumns: "1fr auto" }}>
                <div style={{ minWidth: 0 }}>
                  <div className="t wrap">{sh.description || sh.title || sh.url}</div>
                  <div className="s wrap"><a href={sh.url} target="_blank" rel="noreferrer">{sh.url}</a></div>
                  <div className="muted" style={{ fontSize: 12 }}>
                    {[plural(sh.items, "track"), plural(sh.visits, "visit"), sh.expires ? `expires ${new Date(sh.expires).toLocaleDateString()}` : "never expires"].join(" · ")}
                  </div>
                </div>
                <div className="row tight">
                  <button className="btn quiet sm" onClick={() => copy(sh.url)}>Copy</button>
                  <button className="btn quiet sm danger" disabled={drop.isPending} onClick={() => { if (confirm("Take this link down? Anyone who has it can no longer listen.")) drop.mutate(sh.id); }}>Take down</button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </NeedsPlayer>
    </>
  );
}
