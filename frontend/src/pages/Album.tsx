import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { NO_ALBUM, albumTitle } from "../components/albums";
import { Down } from "../components/icons";
import { AlbumNotes, ItemStar, PlayButtons } from "../components/ServerActions";
import { OwnList, TrackRow } from "../components/rows";
import { albumTracks } from "../components/tiles";
import { BackLink, EntityHead, ErrorState, SectionHead, Skeleton, Strip, type Part } from "../components/ui";
import { MenuLink } from "../components/Menu";
import { get } from "../lib/api";
import { fmtLong, hasLive, plural, useTitle } from "../lib/hooks";
import type { PlayTrack } from "../lib/music";
import { artistPath } from "../lib/paths";
import { useQueueing } from "../lib/queueing";
import type { CatAlbum, CatTrack, LibAlbumPage } from "../lib/types";

const enc = encodeURIComponent;
const KIND: Record<string, string> = { single: "Single", ep: "EP", compile: "Compilation", live: "Live album" };
const PART: Record<CatTrack["state"]["kind"], Part> = { library: "have", queued: "busy", active: "busy", review: "busy", failed: "failed", none: "missing" };
interface CatPage { album: CatAlbum; tracks: CatTrack[] }

const useCatAlbum = (id?: string | null) => useQuery({ queryKey: ["browse", "album", id], enabled: !!id, queryFn: () => get<CatPage>(`/api/browse/album/${id}`),
  refetchInterval: (query) => (hasLive(query.state.data?.tracks) ? 2000 : false) });

/** An album is one page, whichever way you came: the songs you have play, the missing ones download, in their order.
 *  `lib` is what your library has of it, `cat` the whole of it from the catalogue; either can be missing. */
function AlbumView({ lib, cat, note }: { lib?: LibAlbumPage; cat?: CatPage; note?: string }) {
  const { queueTracks, pending } = useQueueing();
  const tracks = cat?.tracks ?? [];
  const missing = tracks.filter((t) => t.state.kind === "none");
  const fromCat = tracks.flatMap((t) => (t.state.kind === "library" && t.state.play ? [t.state.play] : []));
  const mine: PlayTrack[] = lib ? albumTracks(lib) : fromCat;
  const listed = new Set(fromCat.map((t) => t.path));
  const others = cat ? mine.filter((t) => !listed.has(t.path)) : mine;         // files the catalogue's edition does not list
  const have = tracks.filter((t) => t.state.kind === "library").length;
  const onWay = tracks.filter((t) => PART[t.state.kind] === "busy").length;
  const title = albumTitle(lib?.title ?? cat!.album.title), artist = lib?.artist ?? cat!.album.artist;
  const real = lib ? lib.title !== NO_ALBUM : mine.length > 0;
  const ms = (cat ? tracks : lib!.tracks_list).reduce((n, t) => n + (t.duration_ms ?? 0), 0);
  const total = cat ? tracks.length : mine.length;
  // The library files it under its own names, which may be spelled a little differently.
  const at = lib ? { artist: lib.artist, album: lib.title } : mine.length ? { artist: cat!.album.artist, album: mine[0].album } : null;
  const discs = [...new Set(tracks.map((t) => t.disc_no ?? 1))];
  const row = (t: CatTrack, i: number) => <TrackRow key={t.dz_id} track={t} list={tracks} ord={t.track_no ?? i + 1} hideAlbum hideArtist={t.artist === cat!.album.artist} />;
  const ords = new Map(lib?.tracks_list.map((t) => [t.path, t.track_no]));
  return (
    <>
      <BackLink />
      <EntityHead cover={lib?.cover_url || cat?.album.cover_url} title={title}
        by={lib ? <Link to={artistPath(artist)}>{artist}</Link> : cat!.album.artist_id ? <Link to={`/artist/${cat!.album.artist_id}`}>{artist}</Link> : artist}
        meta={[cat ? KIND[cat.album.kind] : "", lib?.year ?? cat?.album.year, plural(total, "song"), fmtLong(ms), cat && have ? (have === total ? "All in your library" : `${have} in your library`) : "", onWay ? `${onWay} on the way` : ""]}
        strip={cat && (have > 0 || onWay > 0) ? <Strip parts={tracks.map((t) => ({ is: PART[t.state.kind], ms: t.duration_ms }))} /> : undefined}>
        <PlayActions mine={mine} label={`album ${title}`} share={at && real ? { kind: "album", artist: at.artist, album: at.album } : undefined}
          extra={cat?.album.artist_id && lib ? (close) => <MenuLink to={`/artist/${cat.album.artist_id}`} onClick={close}>Everything {artist} released</MenuLink> : undefined}>
          {missing.length > 0 && <button className="btn get" disabled={missing.some((t) => pending.has(t.dz_id))} onClick={() => queueTracks(missing, missing.length === 1 ? missing[0].title : title)}>
            <Down />{missing.length === total ? "Download album" : `Download ${missing.length} missing`}</button>}
          {at && real && <ItemStar kind="album" artist={at.artist} album={at.album} />}
        </PlayActions>
      </EntityHead>
      {note && <p className="muted">{note}</p>}
      {discs.length > 1 ? discs.map((d) => <section key={d}><SectionHead title={`Disc ${d}`} /><ul className="list">{tracks.filter((t) => (t.disc_no ?? 1) === d).map(row)}</ul></section>)
        : tracks.length > 0 && <ul className="list">{tracks.map(row)}</ul>}
      {others.length > 0 && <section>{cat && <SectionHead title="Also in your folder" note="Songs of yours that this edition of the album doesn't list" />}
        <OwnList tracks={others} cover={false} ord={(i) => ords.get(others[i].path) ?? ""} sub={(t) => [t.artist !== artist ? t.artist : ""]} /></section>}
      {at && real && <AlbumNotes artist={at.artist} album={at.album} />}
    </>
  );
}

function PlayActions({ mine, children, ...rest }: { mine: PlayTrack[]; label: string } & Omit<Parameters<typeof PlayButtons>[0], "load">) {
  return mine.length ? <PlayButtons {...rest} load={async () => mine}>{children}</PlayButtons> : <>{children}</>;
}

/** An album found in the catalogue. */
export default function Album() {
  const { id } = useParams();
  const q = useCatAlbum(id);
  useTitle(q.data?.album.title);
  if (q.isLoading) return <><BackLink /><Skeleton /></>;
  if (q.isError) return <><BackLink /><ErrorState error={q.error} retry={() => q.refetch()} /></>;
  return <AlbumView cat={q.data!} />;
}

/** An album of yours, with the songs it still misses in their places. */
export function LibraryAlbum() {
  const { artist = "", album = "" } = useParams();
  const at = `artist=${enc(artist)}&album=${enc(album)}`;
  const res = useQuery({ queryKey: ["lib-album", artist, album], queryFn: () => get<LibAlbumPage>(`/api/library/album?${at}`) });
  const known = res.data?.dz_album_id;
  const find = useQuery({ queryKey: ["lib-album-catalogue", artist, album], enabled: res.isSuccess && !known && album !== NO_ALBUM, staleTime: 10 * 60_000, retry: false,
    queryFn: () => get<{ dz_album_id: string | null }>(`/api/library/album/catalogue?${at}`) });
  const id = known ?? find.data?.dz_album_id;
  const cat = useCatAlbum(id);
  useTitle(albumTitle(album));
  if (res.isLoading) return <><BackLink /><Skeleton /></>;
  if (res.isError) return <><BackLink /><ErrorState error={res.error} retry={() => res.refetch()} /></>;
  const note = album === NO_ALBUM || cat.data ? undefined
    : find.isError || cat.isError ? "The catalogue can't be reached just now, so songs you may be missing aren't shown."
    : find.isSuccess && !id ? "This album couldn't be found in the catalogue with certainty, so songs you may be missing aren't shown." : undefined;
  return <AlbumView lib={res.data!} cat={cat.data} note={note} />;
}
