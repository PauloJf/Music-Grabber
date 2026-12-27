import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { AlbumTile } from "../components/albums";
import { OwnList, TrackRow } from "../components/rows";
import { PreviewOnArt, Tile } from "../components/tiles";
import { Empty, ErrorState, PageHead, SearchBox, SectionHead, Skeleton } from "../components/ui";
import { ApiError, get } from "../lib/api";
import { fmtCount, hasLive, plural, useStatus } from "../lib/hooks";
import { artistPath } from "../lib/paths";
import { playable } from "../lib/playable";
import type { CatAlbum, CatArtist, CatTrack, LibAlbum, LibArtist, OwnedPage } from "../lib/types";

type Kind = "track" | "artist" | "album";
const KINDS: { k: Kind; label: string }[] = [{ k: "track", label: "Songs" }, { k: "artist", label: "Artists" }, { k: "album", label: "Albums" }];
const RECENT = "mg.recent";
const enc = encodeURIComponent;

function recent(): string[] {
  try { return JSON.parse(localStorage.getItem(RECENT) ?? "[]"); } catch { return []; }
}
/** The latest search first. One that only went on typing the one before replaces it. */
function remember(q: string) {
  try { localStorage.setItem(RECENT, JSON.stringify([q, ...recent().filter((x, i) => x !== q && !(i === 0 && q.toLowerCase().startsWith(x.toLowerCase())))].slice(0, 8))); } catch { /* storage blocked */ }
}
/** Straight to typing, except where that would throw a keyboard over the page. */
const typing = () => typeof window.matchMedia === "function" && window.matchMedia("(hover: hover) and (pointer: fine)").matches;

/** What you already have of what you typed, first: to play, not to download again. */
function Mine({ kind, q }: { kind: Kind; q: string }) {
  const songs = useQuery({ queryKey: ["owned", "find", q], enabled: kind === "track", retry: false, placeholderData: (p) => p, queryFn: () => get<OwnedPage>(`/api/library?limit=4&q=${enc(q)}`) });
  const artists = useQuery({ queryKey: ["lib-artists", q], enabled: kind === "artist", retry: false, placeholderData: (p) => p, queryFn: () => get<{ artists: LibArtist[]; total: number }>(`/api/library/artists?q=${enc(q)}`) });
  const albums = useQuery({ queryKey: ["lib-albums", "find", q], enabled: kind === "album", retry: false, placeholderData: (p) => p, queryFn: () => get<{ albums: LibAlbum[]; total: number }>(`/api/library/albums?limit=12&q=${enc(q)}`) });
  const total = (kind === "track" ? songs : kind === "artist" ? artists : albums).data?.total ?? 0;
  if (!total) return null;
  const all = kind === "track" ? "songs" : kind === "artist" ? "artists" : "albums";
  return (
    <section>
      <SectionHead title="In your library">{total > (kind === "track" ? 4 : 12) && <Link className="btn quiet sm" to={`/library/${all}?q=${enc(q)}`}>All {total}</Link>}</SectionHead>
      {kind === "track" && <OwnList tracks={songs.data!.tracks.map(playable)} />}
      {kind === "artist" && <div className="shelf">{artists.data!.artists.slice(0, 12).map((a) => <Tile key={a.key} to={artistPath(a.name)} cover={a.image_url} title={a.name} sub={plural(a.tracks, "song")} round />)}</div>}
      {kind === "album" && <div className="shelf">{albums.data!.albums.map((a) => <AlbumTile key={`${a.artist_key}/${a.album_key}`} lib={a} />)}</div>}
    </section>
  );
}

export default function Discover() {
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const kind = (params.get("t") as Kind) || "track";
  const [text, setText] = useState(q);
  const [recents, setRecents] = useState(recent);

  // Search as you type (debounced); the URL is the state, so Back returns to the same results.
  useEffect(() => {
    if (text.trim() === q) return;
    const id = window.setTimeout(() => {
      const next = new URLSearchParams(params);
      text.trim() ? next.set("q", text.trim()) : next.delete("q");
      setParams(next, { replace: true });
    }, 350);
    return () => window.clearTimeout(id);
  }, [text, q, params, setParams]);
  useEffect(() => setText(q), [q]);
  const releases = !!useStatus().data?.releases_enabled;

  const res = useQuery({
    queryKey: ["browse", "search", kind, q],
    queryFn: async () => {
      const r = await get<{ results: (CatTrack | CatArtist | CatAlbum)[] }>(`/api/browse/search?q=${enc(q)}&type=${kind}`);
      remember(q); setRecents(recent());
      return r.results;
    },
    enabled: q.length > 0,
    placeholderData: (prev, was) => (was?.queryKey[2] === kind ? prev : undefined),      // keep the last results while typing
    refetchInterval: (query) => (kind === "track" && hasLive(query.state.data as CatTrack[] | undefined) ? 2000 : false),
  });

  const setKind = (k: Kind) => { const n = new URLSearchParams(params); n.set("t", k); setParams(n, { replace: true }); };
  const code = res.error instanceof ApiError ? res.error.code : "";
  const found = q && res.isSuccess && res.data.length > 0;

  return (
    <>
      <PageHead title="Search" actions={releases && <Link className="btn quiet sm" to="/releases">New releases</Link>} />
      <form role="search" onSubmit={(e) => { e.preventDefault(); const n = new URLSearchParams(params); text.trim() ? n.set("q", text.trim()) : n.delete("q"); setParams(n); }}>
        <SearchBox big label="Song, artist or album" value={text} onChange={setText} autoFocus={typing()} />
      </form>
      <div className="row" style={{ margin: "14px 0 0" }}>
        <div className="seg" role="tablist" aria-label="Search for">{KINDS.map((x) => <button key={x.k} role="tab" aria-selected={kind === x.k} onClick={() => setKind(x.k)}>{x.label}</button>)}</div>
        {res.isFetching && q && <span className="muted" role="status">Searching…</span>}
      </div>

      {!q && (recents.length > 0 ? (
        <section>
          <SectionHead title="Recent searches"><button className="btn quiet sm" onClick={() => { try { localStorage.removeItem(RECENT); } catch { /* ignore */ } setRecents([]); }}>Clear</button></SectionHead>
          <div className="chips">{recents.map((r) => <button key={r} className="chip text" onClick={() => setText(r)}>{r}</button>)}</div>
        </section>
      ) : <Empty title="Look for music">Songs you have play right here. The others you can hear for 30 seconds and download. Press <kbd>/</kbd> on any page to search.</Empty>)}

      {q && <Mine kind={kind} q={q} />}
      {q && res.isLoading && <Skeleton />}
      {q && res.isError && <ErrorState error={res.error} retry={() => res.refetch()} />}
      {q && res.isSuccess && !res.isPlaceholderData && res.data.length === 0 && <Empty title={`Nothing to download for “${q}”`}>Check the spelling, or look under {kind === "track" ? "Artists" : "Songs"}.</Empty>}
      {found && <section>
        <SectionHead title="All music" />
        {kind === "track" && <ul className="list">{(res.data as CatTrack[]).map((t) => <TrackRow key={t.dz_id} track={t} />)}</ul>}
        {kind === "artist" && <div className="grid">{(res.data as CatArtist[]).map((a) => <Tile key={a.dz_id} to={`/artist/${a.dz_id}`} cover={a.image_url} title={a.name} sub={a.fans ? `${fmtCount(a.fans)} fans` : a.note ?? ""} round onArt={<PreviewOnArt kind="artist" id={a.dz_id} label={a.name} />} />)}</div>}
        {kind === "album" && <div className="grid">{(res.data as CatAlbum[]).map((a) => <Tile key={a.dz_id} to={`/album/${a.dz_id}`} cover={a.cover_url} title={a.title} sub={`${a.artist}${a.year ? ` (${a.year})` : ""}`} onArt={<PreviewOnArt kind="album" id={a.dz_id} label={a.title} />} />)}</div>}
      </section>}
      {(code === "deezer_unreachable" || code === "catalog_unreachable") && <p className="muted">{code === "deezer_unreachable" ? "Deezer's public catalogue" : "MusicBrainz or iTunes"} is needed to search for new music. Try again in a moment. Downloads already on their way keep going.</p>}
    </>
  );
}
