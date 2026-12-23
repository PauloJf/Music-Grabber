import { keepPreviousData, useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, NavLink } from "react-router-dom";
import { Play, Plus, Search, Shuffle } from "../components/icons";
import { Cover, Empty, ErrorState, Skeleton, isDeezerId } from "../components/ui";
import { errorText, get } from "../lib/api";
import { fmtDuration, showActiveTab, usePlayerOn, useUrlFilter } from "../lib/hooks";
import { useMusic, type PlayTrack } from "../lib/music";
import { useToast } from "../lib/toast";
import type { OwnedPage, OwnedRelated, OwnedTrack } from "../lib/types";
import { albumPath, artistPath } from "./LibraryBrowse";

const PAGE = 100;

export function LibraryTabs() {
  return (
    <div className="libtabs">
      <LibraryNav />
      <ShuffleAll />
    </div>
  );
}

/** Shuffle the whole library (it keeps fetching more as it plays). Hidden while the player is off. */
function ShuffleAll() {
  const on = usePlayerOn();
  const m = useMusic();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  if (!on) return null;
  return (
    <button className="btn sm shuffleall" aria-label="Shuffle all" title="Shuffle all" disabled={busy} onClick={() => { setBusy(true); m.shuffleAll().catch((e) => toast.push({ kind: "err", text: errorText(e) })).finally(() => setBusy(false)); }}>
      <Shuffle width={16} height={16} /><span>Shuffle all</span>
    </button>
  );
}

function LibraryNav() {
  const on = usePlayerOn();          // Listening reads your music server, through the player's login
  return (
    <nav className="seg tabs" aria-label="Library" key={String(on)} ref={showActiveTab}>{/* keyed: Listening comes in late */}
      <NavLink to="/playlists" end className={({ isActive }) => (isActive ? "on" : "")}>Playlists</NavLink>
      <NavLink to="/library/artists" className={({ isActive }) => (isActive ? "on" : "")}>Artists</NavLink>
      <NavLink to="/library/albums" className={({ isActive }) => (isActive ? "on" : "")}>Albums</NavLink>
      <NavLink to="/playlists/owned" className={({ isActive }) => (isActive ? "on" : "")}>Tracks</NavLink>
      {on && <NavLink to="/library/server" className={({ isActive }) => (isActive ? "on" : "")}>Listening</NavLink>}
    </nav>
  );
}

/** What the catalogue knows around one owned track: its artist, album and track pages, and related artists. Looked up
 * only when the row is opened. */
function Related({ track }: { track: OwnedTrack }) {
  const q = useQuery({ queryKey: ["owned-related", track.path], queryFn: () => get<OwnedRelated>(`/api/library/related?path=${encodeURIComponent(track.path)}`), staleTime: 10 * 60_000 });
  if (q.isLoading) return <Skeleton rows={2} />;
  if (q.isError) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const d = q.data!;
  const owner = track.album_artist || track.artist || "";
  const local = owner && (
    <div className="row tight">
      <span className="muted" style={{ fontSize: 13 }}>In your library:</span>
      <Link className="btn quiet sm" to={artistPath(owner)}>{owner}</Link>
      {track.album && <Link className="btn quiet sm" to={albumPath(owner, track.album)}>{track.album}</Link>}
    </div>
  );
  if (!d.found) return <div className="stack" style={{ gap: 10, minWidth: 0 }}>{local}<p className="muted" style={{ margin: 0 }}>Can't find this artist with certainty, so there is nothing more to show.</p></div>;
  return (
    <div className="stack" style={{ gap: 10, minWidth: 0 }}>
      {local}
      <div className="row tight">
        {d.artist && <Link className="btn sm" to={`/artist/${d.artist.dz_id}`}>Artist: {d.artist.name}</Link>}
        {d.album && <Link className="btn sm" to={`/album/${d.album.dz_id}`}>Album: {d.album.title}</Link>}
        {d.track && (isDeezerId(d.track.dz_id)
          ? <a className="btn sm" href={`https://www.deezer.com/track/${d.track.dz_id}`} target="_blank" rel="noopener noreferrer">Track on Deezer</a>
          : <a className="btn sm" href={`https://musicbrainz.org/recording/${d.track.dz_id}`} target="_blank" rel="noopener noreferrer">Track on MusicBrainz</a>)}
      </div>
      {!d.album && <span className="muted" style={{ fontSize: 13 }}>No ISRC on this file, so only the artist could be matched.</span>}
      {d.related.length > 0 ? (
        <div style={{ minWidth: 0 }}>
          <div className="eyebrow" style={{ marginBottom: 6 }}>Fans also like</div>
          <div className="chips">{d.related.map((r) => <Link key={r.dz_id} className="chip" to={`/artist/${r.dz_id}`}><Cover src={r.image_url} name={r.name} round />{r.name}</Link>)}</div>
        </div>
      ) : <span className="muted" style={{ fontSize: 13 }}>No related artists listed.</span>}
    </div>
  );
}

export const playable = (t: OwnedTrack): PlayTrack => ({ path: t.path, title: t.title || t.path.split("/").pop() || t.path,
  artist: t.artist || t.album_artist || "", album: t.album || "", duration_ms: t.duration_ms });

function Row({ t, onPlay }: { t: OwnedTrack; onPlay?: () => void }) {
  const [open, setOpen] = useState(false);
  const m = useMusic();
  return (
    <li className="item" style={{ gridTemplateColumns: "minmax(0, 1fr) auto" }}>
      <div style={{ minWidth: 0 }}>
        <div className="t wrap">{t.title || t.path.split("/").pop()}</div>
        <div className="s wrap">{[t.artist || t.album_artist, t.album, t.year].filter(Boolean).join(" · ")}</div>
      </div>
      <div className="row tight">
        <span className="muted mono">{fmtDuration(t.duration_ms)}</span>
        {onPlay && <button className="btn quiet icon sm" aria-label={`Play ${t.title || t.path}`} onClick={onPlay}><Play width={16} height={16} /></button>}
        {onPlay && <button className="btn quiet icon sm" aria-label={`Add ${t.title || t.path} to the queue`} onClick={() => m.add([playable(t)])}><Plus width={16} height={16} /></button>}
        <button className="btn quiet sm" aria-expanded={open} aria-label={`Related to ${t.title || t.path}`} onClick={() => setOpen(!open)}>Related</button>
      </div>
      {open && <div style={{ gridColumn: "1 / -1", paddingTop: 6, minWidth: 0 }}><Related track={t} /></div>}
    </li>
  );
}

export default function Owned() {
  const on = usePlayerOn();
  const m = useMusic();
  const { text, setText, q } = useUrlFilter(300);
  const res = useInfiniteQuery({
    queryKey: ["owned", q], placeholderData: keepPreviousData,
    initialPageParam: 0,
    queryFn: ({ pageParam }) => get<OwnedPage>(`/api/library?limit=${PAGE}&offset=${pageParam}${q ? `&q=${encodeURIComponent(q)}` : ""}`),
    getNextPageParam: (last) => (last.offset + last.tracks.length < last.total ? last.offset + last.tracks.length : undefined),
  });
  const pages = res.data?.pages ?? [];
  const tracks = pages.flatMap((p) => p.tracks);
  const total = pages[0]?.total ?? 0;

  return (
    <>
      <section className="hero" style={{ paddingBottom: 0 }}>
        <div className="eyebrow">Library</div><h1>Tracks you already own</h1>
        <p>Everything the library index knows: what Discover and your playlists count as owned.</p>
      </section>
      <LibraryTabs />
      <div className="search" style={{ margin: "14px 0 6px" }}>
        <Search />
        <input type="search" data-search aria-label="Filter owned tracks" placeholder="Filter by title, artist, album or path" value={text} onChange={(e) => setText(e.target.value)} />
      </div>
      {res.isLoading && <Skeleton rows={6} />}
      {res.isError && <ErrorState error={res.error} retry={() => res.refetch()} />}
      {res.isSuccess && total === 0 && (
        <Empty title={q ? "No owned track matches" : "The library index is empty"}>
          {q ? "Try fewer words." : "Check that the music folder is mounted where LIBRARY_DIR points, then refresh the library."}
        </Empty>
      )}
      {tracks.length > 0 && (
        <>
          <p className="muted mono" style={{ margin: "8px 0" }}>{tracks.length} of {total}{q ? ` matching “${q}”` : ""}</p>
          <ul className="list">
            {tracks.map((t, i) => <Row key={t.path} t={t} onPlay={on ? () => m.play(tracks.map(playable), i) : undefined} />)}
          </ul>
          {res.hasNextPage && (
            <div className="row" style={{ justifyContent: "center", margin: "14px 0" }}>
              <button className="btn" disabled={res.isFetchingNextPage} onClick={() => res.fetchNextPage()}>
                {res.isFetchingNextPage ? "Loading…" : `Show ${Math.min(PAGE, total - tracks.length)} more`}
              </button>
            </div>
          )}
        </>
      )}
    </>
  );
}
