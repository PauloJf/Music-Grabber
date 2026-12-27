import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import GetRest from "../components/GetRest";
import Hidden from "../components/Hidden";
import Menu, { MenuItem } from "../components/Menu";
import { PreviewOnArt, Tile } from "../components/tiles";
import { BackLink, Empty, ErrorState, PageHead, Skeleton } from "../components/ui";
import { del, errorText, get, post, put } from "../lib/api";
import { ago, useMe } from "../lib/hooks";
import { useToast } from "../lib/toast";
import type { ReleaseFeed, ReleasesHidden } from "../lib/types";

const KIND: Record<string, string> = { single: "Single", ep: "EP", compile: "Compilation" };
const when = (iso: string) => (/^\d{4}-\d\d-\d\d/.test(iso) ? new Date(`${iso.slice(0, 10)}T12:00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "short" }) : iso);

export default function Releases() {
  const qc = useQueryClient();
  const toast = useToast();
  const [showHidden, setShowHidden] = useState(false);
  const feed = useQuery({ queryKey: ["releases"], queryFn: () => get<ReleaseFeed>("/api/releases") });
  const hidden = useQuery({ queryKey: ["releases", "hidden"], queryFn: () => get<ReleasesHidden>("/api/releases/hidden"), enabled: showHidden });
  const refresh = () => { qc.invalidateQueries({ queryKey: ["releases"] }); qc.invalidateQueries({ queryKey: ["artist-prefs"] }); };
  const fail = (e: unknown) => toast.push({ kind: "err", text: errorText(e) });
  const hideArtist = useMutation({ mutationFn: ({ id, name, on }: { id: string; name: string; on: boolean }) => put(`/api/artist-prefs/${id}`, { hide_releases: on, name }),
    onSuccess: (_d, v) => { toast.push({ kind: "ok", text: v.on ? `Hiding ${v.name}` : `Showing ${v.name} again`, action: v.on ? { label: "Undo", run: () => hideArtist.mutate({ ...v, on: false }) } : undefined }); refresh(); }, onError: fail });
  const dismiss = useMutation({ mutationFn: ({ id, on }: { id: string; on: boolean }) => (on ? post(`/api/releases/${id}/dismiss`) : del(`/api/releases/${id}/dismiss`)),
    onSuccess: (_d, v) => { refresh(); if (v.on) toast.push({ kind: "ok", text: "Hidden", action: { label: "Undo", run: () => dismiss.mutate({ id: v.id, on: false }) } }); }, onError: fail });
  const scan = useMutation({ mutationFn: () => post("/api/releases/refresh"), onSuccess: () => toast.push({ kind: "ok", text: "Checking for new releases" }), onError: fail });

  const isAdmin = useMe().data?.user.role === "admin";
  const d = feed.data, st = d?.status;
  return (
    <>
      <BackLink />
      <PageHead title="New releases" actions={d?.enabled && isAdmin && <button className="btn" onClick={() => scan.mutate()} disabled={scan.isPending}>Check now</button>}>
        By artists you own a few songs of, artists on your watched playlists, and ones you follow.</PageHead>
      {feed.isLoading && <Skeleton />}
      {feed.isError && <ErrorState error={feed.error} retry={() => feed.refetch()} />}
      {d && !d.enabled && <Empty title="New releases are off">{isAdmin ? <><Link to="/settings#discovery">Turn them on in Settings</Link>. </> : "An administrator can turn them on in Settings. "}It reads the public catalogue in the background, a few dozen artists at a time.</Empty>}
      {d?.enabled && (
        <>
          {st?.last_error && <p className="muted">The last check failed: {st.last_error}. What is shown may be out of date.</p>}
          {d.releases.length === 0
            ? <Empty title={`Nothing new in ${d.days} days`}>Releases show up here after the first look at your artists. Follow an artist from their page to include one you don't own.</Empty>
            : <div className="grid">{d.releases.map((r) => (
              <Tile key={r.dz_album_id} to={`/album/${r.dz_album_id}`} cover={r.cover_url} title={r.title} sub={r.artist_name} note={<span className="small muted">{[KIND[r.kind], when(r.release_date)].filter(Boolean).join(", ")}</span>}
                onArt={<PreviewOnArt kind="album" id={r.dz_album_id} label={r.title} />}
                menu={<Menu label={`More for ${r.title}`}>{({ close }) => <>
                  <MenuItem onClick={() => { close(); dismiss.mutate({ id: r.dz_album_id, on: true }); }}>Not interested</MenuItem>
                  <MenuItem onClick={() => { close(); hideArtist.mutate({ id: r.dz_artist_id, name: r.artist_name, on: true }); }}>Hide {r.artist_name}</MenuItem></>}</Menu>}>
                <GetRest id={r.dz_album_id} title={r.title} missing={null} whole />
              </Tile>))}</div>}
          <div style={{ marginTop: 34 }}>
            {st && <p className="muted small">{st.mapped} of {st.artists} artists matched, {st.last_checked ? `last checked ${ago(st.last_checked)}` : "not checked yet"}{st.more_to_do ? ", still working through your library" : ""}.
              {!!st.library_artists && ` Photos and covers for your library: ${st.library_matched} of ${st.library_artists} artists matched, ${st.library_photos} with a photo.`}</p>}
            <Hidden open={showHidden} onToggle={() => setShowHidden(!showHidden)} name="Hidden artists and releases" loading={hidden.isLoading} items={hidden.data && [
              ...hidden.data.artists.map((a) => ({ id: `a${a.dz_artist_id}`, name: a.name, to: `/artist/${a.dz_artist_id}`, show: () => hideArtist.mutate({ id: a.dz_artist_id, name: a.name, on: false }) })),
              ...hidden.data.releases.map((r) => ({ id: `r${r.dz_album_id}`, name: r.title, by: r.artist_name, to: `/album/${r.dz_album_id}`, show: () => dismiss.mutate({ id: r.dz_album_id, on: false }) }))]} />
          </div>
        </>
      )}
    </>
  );
}
