import { keepPreviousData, useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { LibraryHead } from "../components/heads";
import { MenuItem } from "../components/Menu";
import { SongMenu } from "../components/ServerActions";
import { SongRow, useHearOwn } from "../components/rows";
import { ErrorState, MoreButton, SearchBox, Skeleton, isDeezerId } from "../components/ui";
import { get } from "../lib/api";
import { plural, useUrlFilter } from "../lib/hooks";
import type { PlayTrack } from "../lib/music";
import { playable } from "../lib/playable";
import type { OwnedPage, OwnedRelated, OwnedTrack } from "../lib/types";
import { Artists } from "./Artist";
import { Nothing } from "./LibraryBrowse";

const PAGE = 100;

/** What the catalogue knows around one song of yours: its artist, album and own pages, and related artists. Looked up
 * only when the row is opened. */
function Related({ track }: { track: OwnedTrack }) {
  const q = useQuery({ queryKey: ["owned-related", track.path], queryFn: () => get<OwnedRelated>(`/api/library/related?path=${encodeURIComponent(track.path)}`), staleTime: 10 * 60_000 });
  if (q.isLoading) return <Skeleton rows={2} />;
  if (q.isError) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const d = q.data!;
  if (!d.found) return <p className="muted">Can't find this artist in the catalogue with certainty, so there is nothing more to show.</p>;
  return (
    <div className="stack">
      <div className="row tight">
        {d.artist && <Link className="btn sm" to={`/artist/${d.artist.dz_id}`}>Everything by {d.artist.name}</Link>}
        {d.album && <Link className="btn sm" to={`/album/${d.album.dz_id}`}>The whole of {d.album.title}</Link>}
        {d.track && (isDeezerId(d.track.dz_id)
          ? <a className="btn sm" href={`https://www.deezer.com/track/${d.track.dz_id}`} target="_blank" rel="noopener noreferrer">Open on Deezer</a>
          : <a className="btn sm" href={`https://musicbrainz.org/recording/${d.track.dz_id}`} target="_blank" rel="noopener noreferrer">Open on MusicBrainz</a>)}
      </div>
      {!d.album && <span className="muted small">This file has no ISRC, so only the artist could be matched.</span>}
      {d.related.length > 0 ? <div><h3 style={{ marginBottom: 8 }}>Fans also like</h3><Artists list={d.related} /></div> : <span className="muted small">No related artists listed.</span>}
    </div>
  );
}

function Row({ t, all, i }: { t: OwnedTrack; all: PlayTrack[]; i: number }) {
  const [open, setOpen] = useState(false);
  const hear = useHearOwn();
  const p = all[i];
  return (
    <SongRow title={p.title} sub={[p.artist, t.album]} time={t.duration_ms} cover={t.cover_url ?? ""} coverName={t.album || p.title} hear={hear(all, i)} open={open && <Related track={t} />}
      actions={<SongMenu track={p} extra={(close) => <MenuItem onClick={() => { close(); setOpen(!open); }}>{open ? "Close related music" : "Related music"}</MenuItem>} />} />
  );
}

/** Every song in the library. */
export default function Songs() {
  const { text, setText, q } = useUrlFilter(300);
  const res = useInfiniteQuery({
    queryKey: ["owned", q], placeholderData: keepPreviousData,
    initialPageParam: 0,
    queryFn: ({ pageParam }) => get<OwnedPage>(`/api/library?limit=${PAGE}&offset=${pageParam}${q ? `&q=${encodeURIComponent(q)}` : ""}`),
    getNextPageParam: (last) => (last.offset + last.tracks.length < last.total ? last.offset + last.tracks.length : undefined),
  });
  const pages = res.data?.pages ?? [];
  const tracks = pages.flatMap((p) => p.tracks);
  const all = tracks.map(playable);
  const total = pages[0]?.total ?? 0;
  return (
    <>
      <LibraryHead />
      <SearchBox label="Find a song you have" value={text} onChange={setText} />
      {res.isLoading && <Skeleton rows={6} />}
      {res.isError && <ErrorState error={res.error} retry={() => res.refetch()} />}
      {res.isSuccess && total === 0 && <Nothing q={q} />}
      {tracks.length > 0 && (
        <>
          <p className="muted num">{plural(total, "song")}</p>
          <ul className="list">{tracks.map((t, i) => <Row key={t.path} t={t} all={all} i={i} />)}</ul>
          {res.hasNextPage && <MoreButton busy={res.isFetchingNextPage} n={Math.min(PAGE, total - tracks.length)} onClick={() => res.fetchNextPage()} />}
        </>
      )}
    </>
  );
}
