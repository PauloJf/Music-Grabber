import { keepPreviousData, useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Cover, Empty, Eq, ErrorState, Skeleton, Tile } from "../components/ui";
import { Plus, Play, Search, Shuffle } from "../components/icons";
import { errorText, get } from "../lib/api";
import { fmtDuration, usePlayerOn, useTitle, useUrlFilter } from "../lib/hooks";
import { useMusic, type PlayTrack } from "../lib/music";
import { useToast } from "../lib/toast";
import type { LibAlbum, LibAlbumPage, LibArtist, LibArtistPage } from "../lib/types";
import { AddToPlaylist, AlbumNotes, ArtistInfo, ItemStar, ShareButton } from "../components/ServerActions";
import { BackLink } from "./Artist";
import { LibraryTabs } from "./Owned";

const NO_ALBUM = "(no album)";
const STEP = 200;
const enc = encodeURIComponent;
export const artistPath = (name: string) => `/library/artists/${enc(name)}`;
export const albumPath = (artist: string, album: string) => `/library/albums/${enc(artist)}/${enc(album)}`;

function Filter({ label, value, onChange }: { label: string; value: string; onChange: (v: string) => void }) {
  return (
    <div className="search" style={{ margin: "14px 0 6px" }}>
      <Search />
      <input type="search" data-search aria-label={label} placeholder={label} value={value} onChange={(e) => onChange(e.target.value)} />
    </div>
  );
}

function Head({ title, children }: { title: string; children: string }) {
  return (
    <>
      <section className="hero" style={{ paddingBottom: 0 }}>
        <div className="eyebrow">Library</div><h1>{title}</h1>
        <p>{children}</p>
      </section>
      <LibraryTabs />
    </>
  );
}

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const albumSub = (a: LibAlbum, withArtist: boolean) =>
  [withArtist ? a.artist : "", a.year ? String(a.year) : "", plural(a.tracks, "track")].filter(Boolean).join(" · ");

function AlbumTile({ a, withArtist }: { a: LibAlbum; withArtist: boolean }) {
  return <Tile to={albumPath(a.artist, a.title)} cover={a.cover_url} title={a.title} sub={albumSub(a, withArtist)} />;
}

export function LibraryArtists() {
  const { text, setText, q } = useUrlFilter();
  const res = useQuery({ queryKey: ["lib-artists", q], placeholderData: keepPreviousData, queryFn: () => get<{ artists: LibArtist[]; total: number }>(`/api/library/artists${q ? `?q=${enc(q)}` : ""}`) });
  return (
    <>
      <Head title="Artists you own">Everyone with a track in your library, with the albums you have of theirs.</Head>
      <Filter label="Filter artists" value={text} onChange={setText} />
      {res.isLoading && <Skeleton rows={6} />}
      {res.isError && <ErrorState error={res.error} retry={() => res.refetch()} />}
      {res.isSuccess && res.data.total === 0 && <Empty title={q ? "No artist matches" : "The library index is empty"}>{q ? "Try fewer letters." : "Check that the music folder is mounted, then refresh the library."}</Empty>}
      {res.isSuccess && res.data.total > 0 && (
        <>
          <p className="muted mono" style={{ margin: "8px 0" }}>{plural(res.data.total, "artist")}{q ? ` matching “${q}”` : ""}</p>
          <div className="grid">{res.data.artists.map((a) => (
            <Tile key={a.key} to={artistPath(a.name)} cover={a.image_url} title={a.name} sub={`${plural(a.albums, "album")} · ${plural(a.tracks, "track")}`} round />))}</div>
        </>
      )}
    </>
  );
}

/** Play and Shuffle for a list of tracks fetched (or built) on demand; nothing shows while the player is off. */
export function PlayButtons({ load, label }: { load: () => Promise<PlayTrack[]>; label: string }) {
  const on = usePlayerOn();
  const m = useMusic();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  if (!on) return null;
  const go = (how: "play" | "shuffle" | "add") => {
    setBusy(true);
    load().then((ts) => { if (how === "add") m.add(ts); else m.play(ts, 0, { shuffle: how === "shuffle" }); })
      .catch((e) => toast.push({ kind: "err", text: errorText(e) }))
      .finally(() => setBusy(false));
  };
  return (
    <div className="row" style={{ margin: "6px 0 14px" }}>
      <button className="btn signal" disabled={busy} aria-label={`Play ${label}`} onClick={() => go("play")}><Play width={18} height={18} />Play</button>
      <button className="btn" disabled={busy} aria-label={`Shuffle ${label}`} onClick={() => go("shuffle")}><Shuffle width={18} height={18} />Shuffle</button>
      <button className="btn quiet" disabled={busy} aria-label={`Add ${label} to the queue`} onClick={() => go("add")}><Plus width={18} height={18} />Add to queue</button>
    </div>
  );
}

export function LibraryArtist() {
  const { name = "" } = useParams();
  const res = useQuery({ queryKey: ["lib-artist", name], queryFn: () => get<LibArtistPage>(`/api/library/artist?name=${enc(name)}`) });
  useTitle(name);
  if (res.isLoading) return <><BackLink /><Skeleton /></>;
  if (res.isError) return <><BackLink /><ErrorState error={res.error} retry={() => res.refetch()} /></>;
  const a = res.data!;
  return (
    <>
      <BackLink />
      <header className="row" style={{ flexWrap: "nowrap", gap: 16, margin: "6px 0 8px", alignItems: "flex-end" }}>
        <Cover src={a.image_url} name={a.name} size="lg" round />
        <div style={{ minWidth: 0 }}>
          <div className="eyebrow">In your library</div>
          <h1>{a.name}</h1>
          <div className="muted mono">{plural(a.tracks, "track")}</div>
        </div>
        <ItemStar kind="artist" artist={a.name} />
      </header>
      <PlayButtons label={`artist ${a.name}`} load={() => get<{ tracks: PlayTrack[] }>(`/api/player/artist?name=${enc(a.name)}`).then((r) => r.tracks)} />
      {a.dz_artist_id && <div style={{ margin: "6px 0 14px" }}><Link className="btn sm" to={`/artist/${a.dz_artist_id}`}>See everything they released</Link></div>}
      <ArtistInfo name={a.name} />
      {a.albums.length > 0 && (
        <section>
          <div className="sectionhead"><h2>Albums</h2></div>
          <div className="grid">{a.albums.map((x) => <AlbumTile key={x.title} a={x} withArtist={false} />)}</div>
        </section>
      )}
      {a.appears_on.length > 0 && (
        <section>
          <div className="sectionhead"><h2>Appears on</h2></div>
          <div className="grid">{a.appears_on.map((x) => <AlbumTile key={`${x.artist}/${x.title}`} a={x} withArtist />)}</div>
        </section>
      )}
    </>
  );
}

const SORTS: [string, string][] = [["title", "Title"], ["artist", "Artist"], ["newest", "Newest first"], ["oldest", "Oldest first"]];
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
      <Head title="Albums you own">Every album with at least one track in your library.</Head>
      <Filter label="Filter albums" value={text} onChange={setText} />
      {res.isLoading && <Skeleton rows={6} />}
      {res.isError && <ErrorState error={res.error} retry={() => res.refetch()} />}
      {res.isSuccess && total === 0 && <Empty title={q ? "No album matches" : "The library index is empty"}>{q ? "Try fewer letters." : "Check that the music folder is mounted, then refresh the library."}</Empty>}
      {total > 0 && (
        <>
          <div className="row" style={{ justifyContent: "space-between", margin: "8px 0" }}>
            <p className="muted mono" style={{ margin: 0 }}>{albums.length} of {total}{q ? ` matching “${q}”` : ""}</p>
            <select className="auto" aria-label="Sort albums" value={sort} onChange={(e) => setSort(e.target.value)}>
              {SORTS.map(([v, name]) => <option key={v} value={v}>{name}</option>)}
            </select>
          </div>
          <div className="grid">{albums.map((a) => <AlbumTile key={`${a.artist_key}/${a.album_key}`} a={a} withArtist />)}</div>
          {res.hasNextPage && (
            <div className="row" style={{ justifyContent: "center", margin: "14px 0" }}>
              <button className="btn" disabled={res.isFetchingNextPage} onClick={() => res.fetchNextPage()}>
                {res.isFetchingNextPage ? "Loading…" : `Show ${Math.min(STEP, total - albums.length)} more`}
              </button>
            </div>
          )}
        </>
      )}
    </>
  );
}

export function LibraryAlbum() {
  const { artist = "", album = "" } = useParams();
  const on = usePlayerOn();
  const m = useMusic();
  const res = useQuery({ queryKey: ["lib-album", artist, album], queryFn: () => get<LibAlbumPage>(`/api/library/album?artist=${enc(artist)}&album=${enc(album)}`) });
  useTitle(album);
  if (res.isLoading) return <><BackLink /><Skeleton /></>;
  if (res.isError) return <><BackLink /><ErrorState error={res.error} retry={() => res.refetch()} /></>;
  const a = res.data!;
  const total = a.tracks_list.reduce((n, t) => n + (t.duration_ms ?? 0), 0);
  const playable: PlayTrack[] = a.tracks_list.map((t) => ({ path: t.path, title: t.title, artist: t.artist || a.artist,
    album: a.title === NO_ALBUM ? "" : a.title, duration_ms: t.duration_ms, cover_url: a.cover_url }));
  const playing = m.current?.path;
  return (
    <>
      <BackLink />
      <header className="row" style={{ flexWrap: "nowrap", gap: 16, margin: "6px 0 8px", alignItems: "flex-end" }}>
        <Cover src={a.cover_url} name={a.title} size="lg" />
        <div style={{ minWidth: 0 }}>
          <div className="eyebrow">Album in your library</div>
          <h1>{a.title === NO_ALBUM ? "Tracks without an album" : a.title}</h1>
          <div><Link to={artistPath(a.artist)}>{a.artist}</Link></div>
          <div className="muted mono">{[a.year, plural(a.tracks, "track"), total ? fmtDuration(total) : "", a.discs > 1 ? plural(a.discs, "disc") : ""].filter(Boolean).join(" · ")}</div>
        </div>
        {a.title !== NO_ALBUM && <ItemStar kind="album" artist={a.artist} album={a.title} />}
      </header>
      <PlayButtons label={`album ${a.title}`} load={async () => playable} />
      {on && <div className="row tight" style={{ margin: "-6px 0 12px" }}>
        <AddToPlaylist paths={() => playable.map((t) => t.path)} label={`album ${a.title}`} />
        {a.title !== NO_ALBUM && <ShareButton body={{ kind: "album", artist: a.artist, album: a.title }} label={`album ${a.title}`} />}
      </div>}
      {a.title !== NO_ALBUM && <AlbumNotes artist={a.artist} album={a.title} />}
      {a.dz_album_id && <div style={{ margin: "6px 0 14px" }}><Link className="btn sm" to={`/album/${a.dz_album_id}`}>See the whole album and queue what's missing</Link></div>}
      <ul className="list">
        {a.tracks_list.map((t, i) => (
          <li key={t.path} className="item" style={{ gridTemplateColumns: "auto 1fr auto" }}>
            <span className="ord">{playing === t.path ? <Eq playing={m.playing} /> : t.track_no ?? ""}</span>
            {on ? (
              <button className="qjump" aria-label={`Play ${t.title}`} aria-current={playing === t.path ? "true" : undefined} onClick={() => m.play(playable, i)}>
                <span className="t wrap" style={playing === t.path ? { color: "var(--signal)" } : undefined}>{t.title}</span>
                {t.artist && t.artist !== a.artist && <span className="s wrap">{t.artist}</span>}
              </button>
            ) : (
              <div style={{ minWidth: 0 }}>
                <div className="t wrap">{t.title}</div>
                {t.artist && t.artist !== a.artist && <div className="s wrap">{t.artist}</div>}
              </div>
            )}
            <div className="row tight">
              <span className="muted mono">{fmtDuration(t.duration_ms)}</span>
              {on && <button className="btn quiet icon sm" aria-label={`Add ${t.title} to the queue`} onClick={() => m.add([playable[i]])}><Plus width={16} height={16} /></button>}
            </div>
          </li>
        ))}
      </ul>
    </>
  );
}
