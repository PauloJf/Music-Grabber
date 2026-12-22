import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, Navigate } from "react-router-dom";
import { Empty, ErrorState, Skeleton, TileCard, TilePreview, TrackRow } from "../components/ui";
import { del, errorText, get, post, put } from "../lib/api";
import { X } from "../components/icons";
import { fmtCount, useMe } from "../lib/hooks";
import { useToast } from "../lib/toast";
import type { ReleaseFeed, SuggestHidden, SuggestedSong, Suggestions, Why } from "../lib/types";

type Kind = "album" | "artist" | "song";
const WHY: Record<Why, string> = { play: "you play", like: "you like", own: "you have", follow: "you follow" };
const songWhy = (s: SuggestedSong) => (s.source === "listenbrainz" ? "ListenBrainz thinks you'd like it" : `Because ${WHY[s.source] ?? "you have"} ${s.because}`);
const SONGS = 10;

/** What the suggestions go by, and how to make them better when plays are missing. */
function BasedOn({ d }: { d: Suggestions }) {
  const session = useMe().data?.via === "session";
  const b = d.based_on;
  if (!b) return null;
  if (!b.plays) {
    return <p className="muted">Going by {b.likes ? "what you starred and the music you own" : "the music you own"}.{" "}
      {session && <><Link to="/account">Add your ListenBrainz name or Navidrome login</Link> to go by what you play, too.</>}</p>;
  }
  return <p className="muted">Going by your last 3 months{b.source === "listenbrainz" ? " on ListenBrainz" : " on your music server"}{b.top.length ? `, mostly ${b.top.join(", ")}` : ""}{b.likes ? ", what you starred" : ""} and the music you own.</p>;
}

export default function ForYou() {
  const qc = useQueryClient();
  const toast = useToast();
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

  const isAdmin = useMe().data?.user.role === "admin";
  const check = useMutation({ mutationFn: () => post("/api/releases/refresh"), onError: fail,
    onSuccess: () => toast.push({ kind: "ok", text: "Checking your artists. Come back in a few minutes." }) });
  const [allSongs, setAllSongs] = useState(false);
  const d = q.data;
  if (d && !d.enabled) return <Navigate to="/discover" replace />;          // the home page only exists while this is on
  const nothing = d?.enabled && !d.gaps_enabled && !d.artists_enabled && !d.songs_enabled;
  return (
    <>
      <section className="hero">
        <div className="eyebrow">For you</div>
        <h1>Based on what<br />you already play.</h1>
        <p>Songs to try, new artists, what your artists put out lately and albums you're missing. <Link to="/discover">Search Deezer</Link></p>
        {d && <BasedOn d={d} />}
      </section>
      {q.isLoading && <Skeleton />}
      {q.isError && <ErrorState error={q.error} retry={() => q.refetch()} />}
      {nothing && <Empty title="Every suggestion is switched off">Choose which ones you want under Settings, New releases and suggestions.</Empty>}

      {d?.songs_enabled && (
        <section>
          <div className="sectionhead"><h2>Songs to try</h2></div>
          {!d.songs?.length
            ? <Empty title="Nothing yet">
              {d.status?.last_error ? <>The last check had a problem: {d.status.last_error}. It tries again within the hour.</>
                : d.status?.more_to_do ? "Still working through your artists; songs come after that." : "Songs are picked in the background, after a check of all your artists."}
              {isAdmin && <div style={{ marginTop: 12 }}><button className="btn sm" disabled={check.isPending} onClick={() => check.mutate()}>Check now</button></div>}
            </Empty>
            : <ul className="list">{(allSongs ? d.songs : d.songs.slice(0, SONGS)).map((t) => (
              <TrackRow key={t.dz_id} track={t} note={songWhy(t)} actions={
                <button className="btn quiet icon sm" aria-label={`Not interested in ${t.title}`} title="Not interested" onClick={() => dismiss.mutate({ kind: "song", id: t.dz_id, on: true })}><X width={16} height={16} /></button>} />))}</ul>}
          {(d.songs?.length ?? 0) > SONGS && <button className="btn sm" style={{ marginTop: 12 }} onClick={() => setAllSongs(!allSongs)}>{allSongs ? "Show fewer" : `Show all ${d.songs!.length}`}</button>}
        </section>
      )}

      {!!d?.played?.length && (
        <section>
          <div className="sectionhead"><h2>You play them, but don't have them</h2></div>
          <div className="grid">{d.played.map((a) => (
            <TileCard key={a.dz_id} to={`/artist/${a.dz_id}`} cover={a.image_url} title={a.name} sub={`${a.plays} plays lately`} round>
              <button className="btn quiet sm" style={{ paddingLeft: 0 }} onClick={() => dismiss.mutate({ kind: "artist", id: a.dz_id, on: true })}>Not interested</button>
            </TileCard>))}</div>
        </section>
      )}

      {d?.artists_enabled && (
        <section>
          <div className="sectionhead"><h2>Artists you may like</h2></div>
          {d.artists.length === 0
            ? <Empty title="Nothing yet">It needs a pass over your top artists first{d.status?.more_to_do ? " (still working through them)" : ""}.</Empty>
            : <div className="grid">{d.artists.map((a) => (
              <TileCard key={a.dz_id} to={`/artist/${a.dz_id}`} cover={a.image_url} title={a.name} sub={`Because ${WHY[a.why ?? "own"]} ${a.because.join(" and ")}${a.fans ? ` · ${fmtCount(a.fans)} fans` : ""}`} round>
                  <TilePreview kind="artist" id={a.dz_id} />
                  <button className="btn quiet sm" style={{ paddingLeft: 0 }} onClick={() => dismiss.mutate({ kind: "artist", id: a.dz_id, on: true })}>Not interested</button>
                </TileCard>))}</div>}
        </section>
      )}

      {feed.data?.enabled && (
        <section>
          <div className="sectionhead"><h2>New releases</h2><Link className="btn quiet sm" to="/releases">See all and manage</Link></div>
          {feed.data.releases.length === 0
            ? <Empty title={`Nothing new in ${feed.data.days} days`}>Releases show up after the first pass has looked at your artists{feed.data.status?.more_to_do ? " (still working through them)" : ""}.</Empty>
            : <div className="grid">{feed.data.releases.slice(0, 8).map((r) => (
              <TileCard key={r.dz_album_id} to={`/album/${r.dz_album_id}`} cover={r.cover_url} title={r.title} sub={`${r.artist_name} · ${r.release_date}`}>
                <TilePreview kind="album" id={r.dz_album_id} />
              </TileCard>))}</div>}
        </section>
      )}

      {d?.gaps_enabled && (
        <section>
          <div className="sectionhead"><h2>Albums you're missing</h2></div>
          {d.gaps.length === 0
            ? <Empty title="No gaps found">Albums by artists you own show up here once they have been read from Deezer.</Empty>
            : <div className="grid">{d.gaps.map((g) => (
              <TileCard key={g.dz_album_id} to={`/album/${g.dz_album_id}`} cover={g.cover_url} title={g.title}
                  sub={`${g.artist_name}${g.release_date ? ` · ${g.release_date.slice(0, 4)}` : ""} · ${g.state === "partial" ? `you have ${g.owned} of ${g.track_count}` : "none of it"}`}>
                  <TilePreview kind="album" id={g.dz_album_id} />
                  <button className="btn quiet sm" style={{ paddingLeft: 0 }} onClick={() => dismiss.mutate({ kind: "album", id: g.dz_album_id, on: true })}>Not interested</button>
                  <button className="btn quiet sm" style={{ paddingLeft: 0 }} onClick={() => hideArtist.mutate({ id: g.dz_artist_id, name: g.artist_name, on: true })}>Hide artist</button>
                </TileCard>))}</div>}
        </section>
      )}

      {d?.enabled && (
        <div style={{ margin: "26px 0 70px" }}>
          <button className="btn quiet sm" aria-expanded={showHidden} onClick={() => setShowHidden(!showHidden)}>{showHidden ? "Hide the hidden list" : "Hidden suggestions"}</button>
          {showHidden && hidden.isLoading && <Skeleton rows={2} />}
          {showHidden && hidden.data && (
            <div className="stack" style={{ marginTop: 10, maxWidth: 560 }}>
              {hidden.data.artists.length === 0 && hidden.data.albums.length === 0 && !hidden.data.songs?.length && <p className="muted">Nothing hidden.</p>}
              {hidden.data.artists.map((a) => (
                <div key={a.dz_artist_id} className="row" style={{ justifyContent: "space-between" }}>
                  <Link to={`/artist/${a.dz_artist_id}`}>{a.name}</Link>
                  <button className="btn sm" onClick={() => ("hide_suggestions" in a && a.hide_suggestions
                    ? hideArtist.mutate({ id: a.dz_artist_id, name: a.name, on: false })
                    : dismiss.mutate({ kind: "artist", id: a.dz_artist_id, on: false }))}>Show again</button>
                </div>))}
              {(hidden.data.songs ?? []).map((t) => (
                <div key={t.dz_id} className="row" style={{ justifyContent: "space-between" }}>
                  <span>{t.title} <span className="muted">· {t.artist}</span></span>
                  <button className="btn sm" onClick={() => dismiss.mutate({ kind: "song", id: t.dz_id, on: false })}>Show again</button>
                </div>))}
              {hidden.data.albums.map((r) => (
                <div key={r.dz_album_id} className="row" style={{ justifyContent: "space-between" }}>
                  <span>{r.title} <span className="muted">· {r.artist_name}</span></span>
                  <button className="btn sm" onClick={() => dismiss.mutate({ kind: "album", id: r.dz_album_id, on: false })}>Show again</button>
                </div>))}
            </div>
          )}
        </div>
      )}
    </>
  );
}
