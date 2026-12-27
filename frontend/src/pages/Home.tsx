import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, Navigate } from "react-router-dom";
import { AlbumTile } from "../components/albums";
import GetRest from "../components/GetRest";
import Hidden from "../components/Hidden";
import Menu, { MenuItem } from "../components/Menu";
import { TrackRow } from "../components/rows";
import { PreviewOnArt, Tile } from "../components/tiles";
import { Empty, ErrorState, SectionHead, Strip, TileSkeleton } from "../components/ui";
import { del, errorText, get, post, put } from "../lib/api";
import { fmtCount, plural, useHome, useMe, usePlayerOn, useStatus } from "../lib/hooks";
import { useToast } from "../lib/toast";
import type { AlbumGap, ReleaseFeed, ServerAlbum, SuggestHidden, SuggestedSong, Suggestions, Why } from "../lib/types";

type Kind = "album" | "artist" | "song";
const WHY: Record<Why, string> = { play: "you play", like: "you like", own: "you have", follow: "you follow" };
const songWhy = (s: SuggestedSong) => (s.source === "listenbrainz" ? "ListenBrainz thinks you'd like it" : `Because ${WHY[s.source] ?? "you have"} ${s.because}`);
const SONGS = 8;

/** What the suggestions go by, and how to make them better when plays are missing. */
function BasedOn({ d }: { d: Suggestions }) {
  const session = useMe().data?.via === "session";
  const b = d.based_on;
  if (!b) return null;
  if (!b.plays) {
    return <p className="muted prose">Suggestions go by {b.likes ? "what you starred and the music you own" : "the music you own"}.{" "}
      {session && <><Link to="/account">Add your ListenBrainz name or Navidrome login</Link> to go by what you play, too.</>}</p>;
  }
  return <p className="muted prose">Suggestions go by your last 3 months{b.source === "listenbrainz" ? " on ListenBrainz" : " on your music server"}{b.top.length ? `, mostly ${b.top.join(", ")}` : ""}{b.likes ? ", what you starred" : ""} and the music you own.</p>;
}

/** Back to what you were playing. */
function PlayedLately() {
  const on = usePlayerOn();
  const q = useQuery({ queryKey: ["player-shelf", "recent"], enabled: on, retry: false, queryFn: () => get<{ albums: ServerAlbum[] }>("/api/player/shelf?type=recent&size=12") });
  if (!on || q.isError || (q.isSuccess && !q.data.albums.length)) return null;
  return (
    <section>
      <SectionHead title="Played lately"><Link className="btn quiet sm" to="/library/server">More</Link></SectionHead>
      {q.isLoading ? <TileSkeleton /> : <div className="shelf">{q.data!.albums.map((a) => <AlbumTile key={a.id} server={a} />)}</div>}
    </section>
  );
}

export default function HomePage() {
  const qc = useQueryClient();
  const toast = useToast();
  const home = useHome(), known = useStatus().isSuccess, player = usePlayerOn();
  const [showHidden, setShowHidden] = useState(false);
  const q = useQuery({ queryKey: ["suggest"], queryFn: () => get<Suggestions>("/api/suggest") });
  const feed = useQuery({ queryKey: ["releases"], queryFn: () => get<ReleaseFeed>("/api/releases"), enabled: !!q.data?.enabled });
  const hidden = useQuery({ queryKey: ["suggest", "hidden"], queryFn: () => get<SuggestHidden>("/api/suggest/hidden"), enabled: showHidden });
  const refresh = () => { qc.invalidateQueries({ queryKey: ["suggest"] }); qc.invalidateQueries({ queryKey: ["artist-prefs"] }); };
  const fail = (e: unknown) => toast.push({ kind: "err", text: errorText(e) });
  const dismiss = useMutation({ mutationFn: ({ kind, id, on }: { kind: Kind; id: string; on: boolean }) =>
    (on ? post(`/api/suggest/${kind}/${id}/dismiss`) : del(`/api/suggest/${kind}/${id}/dismiss`)), onError: fail,
    onSuccess: (_d, v) => { refresh(); if (v.on) toast.push({ kind: "ok", text: "Won't be suggested again", action: { label: "Undo", run: () => dismiss.mutate({ ...v, on: false }) } }); } });
  const hideArtist = useMutation({ mutationFn: ({ id, name, on }: { id: string; name: string; on: boolean }) => put(`/api/artist-prefs/${id}`, { hide_suggestions: on, name }),
    onSuccess: (_d, v) => { toast.push({ kind: "ok", text: v.on ? `No more suggestions for ${v.name}` : `${v.name} is back`, action: v.on ? { label: "Undo", run: () => hideArtist.mutate({ ...v, on: false }) } : undefined }); refresh(); }, onError: fail });

  const [allSongs, setAllSongs] = useState(false);
  const d = q.data;
  if (known && !home && (d ? !d.enabled : q.isError)) return <Navigate to="/discover" replace />;          // nothing to put here
  const nothing = d?.enabled && !d.gaps_enabled && !d.artists_enabled && !d.songs_enabled;
  const working = d?.status?.more_to_do ? " It is still working through your artists." : "";
  const notThis = (kind: Kind, id: string, name: string, artist?: { id: string; name: string }) => (
    <Menu label={`More for ${name}`}>{({ close }) => <>
      <MenuItem onClick={() => { close(); dismiss.mutate({ kind, id, on: true }); }}>Not interested</MenuItem>
      {artist && <MenuItem onClick={() => { close(); hideArtist.mutate({ id: artist.id, name: artist.name, on: true }); }}>No suggestions for {artist.name}</MenuItem>}</>}</Menu>);
  const gap = (g: AlbumGap) => (
    <Tile key={g.dz_album_id} to={`/album/${g.dz_album_id}`} cover={g.cover_url} title={g.title} sub={<>{g.artist_name}{g.release_date ? ` (${g.release_date.slice(0, 4)})` : ""}</>}
      onArt={<PreviewOnArt kind="album" id={g.dz_album_id} label={g.title} />} menu={notThis("album", g.dz_album_id, g.title, { id: g.dz_artist_id, name: g.artist_name })}
      strip={g.state === "partial" && g.track_count ? <Strip counts={{ have: g.owned, total: g.track_count }} /> : undefined}>
      <GetRest id={g.dz_album_id} title={g.title} missing={g.track_count ? Math.max(0, g.track_count - g.owned) : null} whole={g.state !== "partial"} />
    </Tile>);
  const partial = d?.gaps.filter((g) => g.state === "partial") ?? [], missing = d?.gaps.filter((g) => g.state !== "partial") ?? [];
  const artists = [
    ...(d?.played ?? []).map((a) => ({ ...a, sub: `You played them ${plural(a.plays, "time")} lately` })),
    ...(d?.artists_enabled ? d.artists : []).filter((a) => !d?.played?.some((p) => p.dz_id === a.dz_id)).map((a) => ({ ...a, sub: `Because ${WHY[a.why ?? "own"]} ${a.because.join(" and ")}${a.fans ? `. ${fmtCount(a.fans)} fans` : ""}` })),
  ];
  return (
    <>
      <h1 className="sr">Home</h1>
      <PlayedLately />
      {q.isLoading && <><SectionHead title="Finish these albums" /><TileSkeleton /></>}
      {q.isError && <ErrorState error={q.error} retry={() => q.refetch()} />}
      {nothing && <Empty title="Every suggestion is switched off">Choose which ones you want in Settings, under New releases and suggestions.</Empty>}
      {d && !d.enabled && player && <p className="muted" style={{ marginTop: 26 }}>Suggestions are off. An administrator can turn them on in Settings, under New releases and suggestions.</p>}

      {partial.length > 0 && <section><SectionHead title="Finish these albums" /><div className="shelf">{partial.map(gap)}</div></section>}

      {feed.data?.enabled && (
        <section>
          <SectionHead title="New from your artists"><Link className="btn quiet sm" to="/releases">All new releases</Link></SectionHead>
          {feed.data.releases.length === 0
            ? <p className="muted">Nothing new in the last {feed.data.days} days.{feed.data.status?.more_to_do ? " It is still working through your artists." : ""}</p>
            : <div className="shelf">{feed.data.releases.slice(0, 16).map((r) => (
              <Tile key={r.dz_album_id} to={`/album/${r.dz_album_id}`} cover={r.cover_url} title={r.title} sub={r.artist_name} onArt={<PreviewOnArt kind="album" id={r.dz_album_id} label={r.title} />} />))}</div>}
        </section>
      )}

      {d?.songs_enabled && (
        <section>
          <SectionHead title="Songs to try">{(d.songs?.length ?? 0) > SONGS && <button className="btn quiet sm" onClick={() => setAllSongs(!allSongs)}>{allSongs ? "Show fewer" : `Show all ${d.songs!.length}`}</button>}</SectionHead>
          {!d.songs?.length
            ? <p className="muted">Songs are picked once a day, after the first look at your artists.{working}</p>
            : <ul className="list cols">{(allSongs ? d.songs : d.songs.slice(0, SONGS)).map((t) => (
              <TrackRow key={t.dz_id} track={t} hideAlbum note={songWhy(t)} extra={(close) => <MenuItem onClick={() => { close(); dismiss.mutate({ kind: "song", id: t.dz_id, on: true }); }}>Not interested</MenuItem>} />))}</ul>}
        </section>
      )}

      {(artists.length > 0 || d?.artists_enabled) && (
        <section>
          <SectionHead title="Artists to try" />
          {artists.length === 0
            ? <p className="muted">These come after the first look at your top artists.{working}</p>
            : <div className="shelf">{artists.map((a) => (
              <Tile key={a.dz_id} to={`/artist/${a.dz_id}`} cover={a.image_url} title={a.name} sub={a.sub} round onArt={<PreviewOnArt kind="artist" id={a.dz_id} label={a.name} />} menu={notThis("artist", a.dz_id, a.name)} />))}</div>}
        </section>
      )}

      {d?.gaps_enabled && (missing.length > 0 || !partial.length) && (
        <section>
          <SectionHead title="Albums you don't have yet" note="By artists you already own" />
          {missing.length === 0
            ? <p className="muted">None found. They show up here once your artists' albums have been read from the catalogue.</p>
            : <div className="shelf">{missing.map(gap)}</div>}
        </section>
      )}

      {d?.enabled && (
        <div style={{ marginTop: 34 }}>
          <BasedOn d={d} />
          <Hidden open={showHidden} onToggle={() => setShowHidden(!showHidden)} name="Hidden suggestions" loading={hidden.isLoading} items={hidden.data && [
            ...hidden.data.artists.map((a) => ({ id: `a${a.dz_artist_id}`, name: a.name, to: `/artist/${a.dz_artist_id}`, show: () => ("hide_suggestions" in a && a.hide_suggestions
              ? hideArtist.mutate({ id: a.dz_artist_id, name: a.name, on: false }) : dismiss.mutate({ kind: "artist", id: a.dz_artist_id, on: false })) })),
            ...(hidden.data.songs ?? []).map((t) => ({ id: `s${t.dz_id}`, name: t.title, by: t.artist, show: () => dismiss.mutate({ kind: "song", id: t.dz_id, on: false }) })),
            ...hidden.data.albums.map((r) => ({ id: `b${r.dz_album_id}`, name: r.title, by: r.artist_name, to: `/album/${r.dz_album_id}`, show: () => dismiss.mutate({ kind: "album", id: r.dz_album_id, on: false }) }))]} />
        </div>
      )}
    </>
  );
}
