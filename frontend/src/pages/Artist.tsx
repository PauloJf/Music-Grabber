import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { AlbumTile } from "../components/albums";
import GetRest from "../components/GetRest";
import { Down } from "../components/icons";
import Menu, { MenuItem } from "../components/Menu";
import { ArtistInfo, ArtistRadio, ArtistTop, ItemStar, PlayButtons } from "../components/ServerActions";
import { TrackRow } from "../components/rows";
import { PreviewOnArt, Tile } from "../components/tiles";
import { BackLink, Cover, EntityHead, ErrorState, SectionHead, Skeleton, Strip, Tabs } from "../components/ui";
import { errorText, get, put } from "../lib/api";
import { fmtCount, hasLive, plural, useTitle } from "../lib/hooks";
import type { PlayTrack } from "../lib/music";
import { artistPath } from "../lib/paths";
import { useQueueing } from "../lib/queueing";
import { useToast } from "../lib/toast";
import type { ArtistPref, CatAlbum, CatArtist, CatTrack, LibArtistPage } from "../lib/types";

interface Page { artist: CatArtist; top: CatTrack[]; albums: CatAlbum[]; related: CatArtist[]; missing?: string[] }
const enc = encodeURIComponent;

/** Follow an artist, or keep them out of new releases and suggestions. */
function useArtistPrefs(id: string, name: string) {
  const qc = useQueryClient();
  const toast = useToast();
  const prefs = useQuery({ queryKey: ["artist-prefs"], queryFn: () => get<{ prefs: ArtistPref[] }>("/api/artist-prefs") });
  const set = useMutation({ mutationFn: (changes: object) => put(`/api/artist-prefs/${id}`, { name, ...changes }),
    onSuccess: () => { for (const k of ["artist-prefs", "releases", "suggest"]) qc.invalidateQueries({ queryKey: [k] }); },
    onError: (e) => toast.push({ kind: "err", text: errorText(e) }) });
  return { ready: !!prefs.data, mine: prefs.data?.prefs.find((p) => p.dz_artist_id === id), set: set.mutate };
}

/** An artist is one place with two pages: what you have of theirs, and everything they released. */
function ArtistTabs({ name, id }: { name: string; id: string | null }) {
  return id ? <Tabs label={name} items={[{ to: artistPath(name), name: "In your library" }, { to: `/artist/${id}`, name: "Everything released" }]} /> : null;
}
const playArtist = (name: string) => () => get<{ tracks: PlayTrack[] }>(`/api/player/artist?name=${enc(name)}`).then((r) => r.tracks);

/** An artist in the catalogue. */
export default function Artist() {
  const { id } = useParams();
  const { queueTracks, pending } = useQueueing();
  // The kind lives in the address (replacing it, so it adds no step to Back): coming back to the artist keeps it.
  const [params, setParams] = useSearchParams();
  const kind: "album" | "single" = params.get("tab") === "singles" ? "single" : "album";
  const setKind = (k: "album" | "single") => setParams((p) => { const n = new URLSearchParams(p); if (k === "single") n.set("tab", "singles"); else n.delete("tab"); return n; }, { replace: true });
  const q = useQuery({ queryKey: ["browse", "artist", id], queryFn: () => get<Page>(`/api/browse/artist/${id}`),
    refetchInterval: (query) => (hasLive(query.state.data?.top) ? 2000 : false) });
  const name = q.data?.artist.name ?? "";
  const lib = useQuery({ queryKey: ["lib-artist", name], enabled: !!name, retry: false, queryFn: () => get<LibArtistPage>(`/api/library/artist?name=${enc(name)}`) });
  const prefs = useArtistPrefs(q.data?.artist.dz_id ?? "", name);
  useTitle(name);
  if (q.isLoading) return <><BackLink /><Skeleton /></>;
  if (q.isError) return <><BackLink /><ErrorState error={q.error} retry={() => q.refetch()} /></>;
  const { artist, top, albums, related } = q.data!;
  const missing = top.filter((t) => t.state.kind === "none");
  const isAlbum = (a: CatAlbum) => ["album", "compile", "live"].includes(a.kind);
  const albumsOnly = albums.filter(isAlbum), singles = albums.filter((a) => !isAlbum(a));
  const shown = kind === "album" ? albumsOnly : singles;
  const { mine } = prefs;

  return (
    <>
      <BackLink />
      <EntityHead cover={artist.image_url} title={artist.name} round meta={[artist.fans ? `${fmtCount(artist.fans)} fans` : "", artist.album_count ? plural(artist.album_count, "release") : "", lib.data ? `${plural(lib.data.tracks, "song")} in your library` : ""]}>
        {prefs.ready && <PrefButtons name={artist.name} have={!!lib.data} follow={!!mine?.follow} onFollow={() => prefs.set({ follow: !mine?.follow })} extra={(close) => <>
          <MenuItem onClick={() => { close(); prefs.set({ hide_releases: !mine?.hide_releases }); }}>{mine?.hide_releases ? "Show in new releases" : "Hide from new releases"}</MenuItem>
          <MenuItem onClick={() => { close(); prefs.set({ hide_suggestions: !mine?.hide_suggestions }); }}>{mine?.hide_suggestions ? "Use for suggestions" : "Hide from suggestions"}</MenuItem></>} />}
      </EntityHead>
      {lib.data && <ArtistTabs name={lib.data.name} id={artist.dz_id} />}

      <section>
        <SectionHead title="Popular">{missing.length > 0 && <button className="btn sm dl" disabled={missing.some((t) => pending.has(t.dz_id))} onClick={() => queueTracks(missing, missing[0].title)}><Down />Download {missing.length} missing</button>}</SectionHead>
        {top.length ? <ul className="list">{top.map((t) => <TrackRow key={t.dz_id} track={t} list={top} hideArtist />)}</ul> : <p className="muted">No popular songs listed.</p>}
      </section>

      <section>
        <SectionHead title="Releases">
          <div className="seg" role="tablist" aria-label="Kind of release">
            <button role="tab" aria-selected={kind === "album"} onClick={() => setKind("album")}>Albums ({albumsOnly.length})</button>
            <button role="tab" aria-selected={kind === "single"} onClick={() => setKind("single")}>Singles and EPs ({singles.length})</button>
          </div>
        </SectionHead>
        {shown.length ? <div className="grid">{shown.map((a) => <Release key={a.dz_id} a={a} />)}</div>
          : q.data!.missing?.includes("albums")
            ? <p className="muted">The releases couldn't be read just now: MusicBrainz is busy. <button className="btn sm" disabled={q.isFetching} onClick={() => q.refetch()}>{q.isFetching ? "Trying…" : "Try again"}</button></p>
            : <p className="muted">Nothing here.</p>}
      </section>

      {related.length > 0 && <section><SectionHead title="Fans also like" /><Artists list={related} /></section>}
    </>
  );
}

export function Artists({ list }: { list: { dz_id: string; name: string; image_url: string }[] }) {
  return <div className="chips">{list.map((r) => <Link key={r.dz_id} className="chip" to={`/artist/${r.dz_id}`}><Cover src={r.image_url} name={r.name} round />{r.name}</Link>)}</div>;
}

function PrefButtons({ name, have, follow, onFollow, extra }: { name: string; have: boolean; follow: boolean; onFollow: () => void; extra: (close: () => void) => ReactNode }) {
  const button = <button className="btn line" aria-pressed={follow} title="New releases by artists you follow show up on Home" onClick={onFollow}>{follow ? "Following" : "Follow"}</button>;
  return have ? <PlayButtons label={name} load={playArtist(name)} extra={extra}>{button}</PlayButtons> : <>{button}<MoreOnly label={name} extra={extra} /></>;
}
function MoreOnly({ label, extra }: { label: string; extra: (close: () => void) => ReactNode }) {
  return <Menu label={`More for ${label}`} small={false}>{({ close }) => extra(close)}</Menu>;
}

/** A release with how much of it you have, from the server's match by title, and a way to get the rest. */
function Release({ a }: { a: CatAlbum }) {
  const n = a.owned ?? 0, total = a.owned_total ?? a.track_count;
  const some = n > 0 && !!a.own_state && a.own_state !== "none";
  const part = a.own_state === "partial" && !!total;
  return (
    <Tile to={`/album/${a.dz_id}`} cover={a.cover_url} title={a.title} onArt={<PreviewOnArt kind="album" id={a.dz_id} label={a.title} />}
      sub={<>{a.year}{some && <span style={{ color: "var(--have)" }}>{a.year ? ", " : ""}{a.own_state === "full" ? "all of it yours" : part ? `you have ${n} of ${total}` : `you have ${plural(n, "song")}`}</span>}</>}
      strip={some && total ? <Strip counts={{ have: a.own_state === "full" ? total : Math.min(n, total), total }} /> : undefined}>
      {part && <GetRest id={a.dz_id} title={a.title} missing={total - n} />}
    </Tile>
  );
}

/** An artist in your library. */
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
      <EntityHead cover={a.image_url} title={a.name} round meta={[plural(a.tracks, "song"), a.albums.length ? plural(a.albums.length, "album") : ""]}>
        <PlayButtons label={a.name} load={playArtist(a.name)}><ArtistRadio name={a.name} /><ItemStar kind="artist" artist={a.name} /></PlayButtons>
      </EntityHead>
      <ArtistTabs name={a.name} id={a.dz_artist_id} />
      {a.albums.length > 0 && <section><SectionHead title="Albums" /><div className="grid">{a.albums.map((x) => <AlbumTile key={x.title} lib={x} artist={false} />)}</div></section>}
      <ArtistTop name={a.name} />
      {a.appears_on.length > 0 && <section><SectionHead title="Appears on" /><div className="grid">{a.appears_on.map((x) => <AlbumTile key={`${x.artist}/${x.title}`} lib={x} />)}</div></section>}
      <ArtistInfo name={a.name} />
    </>
  );
}
