import { keepPreviousData, useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { AlbumTile } from "../components/albums";
import { LibraryHead } from "../components/heads";
import { PlayOnArt, Tile } from "../components/tiles";
import { Empty, ErrorState, MoreButton, SearchBox, Skeleton } from "../components/ui";
import { get } from "../lib/api";
import { plural, useUrlFilter } from "../lib/hooks";
import type { PlayTrack } from "../lib/music";
import { artistPath } from "../lib/paths";
import type { LibAlbum, LibArtist } from "../lib/types";

const STEP = 200;
const enc = encodeURIComponent;

export function Nothing({ q }: { q: string }) {
  return q ? <Empty title={`Nothing in your library matches “${q}”`}>Try fewer letters.</Empty>
    : <Empty title="Your library is empty">Check that the music folder is mounted, then refresh the library.</Empty>;
}

export function LibraryArtists() {
  const { text, setText, q } = useUrlFilter();
  const res = useQuery({ queryKey: ["lib-artists", q], placeholderData: keepPreviousData, queryFn: () => get<{ artists: LibArtist[]; total: number }>(`/api/library/artists${q ? `?q=${enc(q)}` : ""}`) });
  return (
    <>
      <LibraryHead />
      <SearchBox label="Find an artist you have" value={text} onChange={setText} />
      {res.isLoading && <Skeleton rows={6} />}
      {res.isError && <ErrorState error={res.error} retry={() => res.refetch()} />}
      {res.isSuccess && res.data.total === 0 && <Nothing q={q} />}
      {res.isSuccess && res.data.total > 0 && (
        <>
          <p className="muted num">{plural(res.data.total, "artist")}</p>
          <div className="grid">{res.data.artists.map((a) => (
            <Tile key={a.key} to={artistPath(a.name)} cover={a.image_url} title={a.name} sub={`${a.albums ? `${plural(a.albums, "album")}, ` : ""}${plural(a.tracks, "song")}`} round
              onArt={<PlayOnArt label={a.name} load={() => get<{ tracks: PlayTrack[] }>(`/api/player/artist?name=${enc(a.name)}`).then((r) => r.tracks)} />} />))}</div>
        </>
      )}
    </>
  );
}

const SORTS: [string, string][] = [["title", "By title"], ["artist", "By artist"], ["newest", "Newest first"], ["oldest", "Oldest first"]];
interface AlbumsPage { albums: LibAlbum[]; total: number; offset: number }

export function LibraryAlbums() {
  const { text, setText, q, params, set } = useUrlFilter();
  const sort = SORTS.some(([v]) => v === params.get("sort")) ? params.get("sort")! : "title";
  const setSort = (v: string) => set("sort", v === "title" ? "" : v);
  const res = useInfiniteQuery({
    queryKey: ["lib-albums", q, sort], initialPageParam: 0, placeholderData: keepPreviousData,
    queryFn: ({ pageParam }) => get<AlbumsPage>(`/api/library/albums?limit=${STEP}&offset=${pageParam}&sort=${sort}${q ? `&q=${enc(q)}` : ""}`),
    getNextPageParam: (last) => (last.albums.length && last.offset + last.albums.length < last.total ? last.offset + last.albums.length : undefined),
  });
  const albums = res.data?.pages.flatMap((p) => p.albums) ?? [];
  const total = res.data?.pages[0]?.total ?? 0;
  return (
    <>
      <LibraryHead />
      <SearchBox label="Find an album you have" value={text} onChange={setText} />
      {res.isLoading && <Skeleton rows={6} />}
      {res.isError && <ErrorState error={res.error} retry={() => res.refetch()} />}
      {res.isSuccess && total === 0 && <Nothing q={q} />}
      {total > 0 && (
        <>
          <div className="row between" style={{ margin: "12px 0" }}>
            <span className="muted num">{plural(total, "album")}</span>
            <select className="auto" aria-label="Sort albums" value={sort} onChange={(e) => setSort(e.target.value)}>
              {SORTS.map(([v, name]) => <option key={v} value={v}>{name}</option>)}
            </select>
          </div>
          <div className="grid">{albums.map((a) => <AlbumTile key={`${a.artist_key}/${a.album_key}`} lib={a} />)}</div>
          {res.hasNextPage && <MoreButton busy={res.isFetchingNextPage} n={Math.min(STEP, total - albums.length)} onClick={() => res.fetchNextPage()} />}
        </>
      )}
    </>
  );
}
