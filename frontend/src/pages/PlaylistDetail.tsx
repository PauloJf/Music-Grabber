import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useParams } from "react-router-dom";
import { Check, Down } from "../components/icons";
import { SongRow, useHearOwn } from "../components/rows";
import { PlayButtons, SongMenu } from "../components/ServerActions";
import { BackLink, EntityHead, ErrorState, Empty, Pill, Skeleton, Strip } from "../components/ui";
import { errorText, get, post } from "../lib/api";
import { ago, plural, useRefreshJobs, useTitle } from "../lib/hooks";
import type { PlayTrack } from "../lib/music";
import { useToast } from "../lib/toast";
import type { Playlist, PlaylistTrack } from "../lib/types";

type Filter = "" | "have" | "missing" | "queued" | "removed";
const FILTERS: [Filter, string][] = [["", "All"], ["have", "Yours"], ["missing", "Missing"], ["queued", "On the way"], ["removed", "Removed"]];
const WORD = Object.fromEntries(FILTERS);
const KIND = { have: "ok", missing: "warn", queued: "mute", removed: "mute" } as const;

/** A Spotify playlist you watch. */
export default function PlaylistDetail() {
  const { id } = useParams();
  const [filter, setFilter] = useState<Filter>("");
  const q = useQuery({ queryKey: ["playlist", id, filter], placeholderData: (p) => p, queryFn: () => get<{ playlist: Playlist; tracks: PlaylistTrack[] }>(`/api/playlists/${id}${filter ? `?status=${filter}` : ""}`), refetchInterval: 5000 });
  const toast = useToast();
  const refresh = useRefreshJobs();
  const hear = useHearOwn();
  useTitle(q.data?.playlist.name);
  const act = useMutation({ mutationFn: (what: "sync" | "enqueue-missing") => post<{ enqueued?: number }>(`/api/playlists/${id}/${what}`),
    onSuccess: (r, what) => { refresh(); toast.push({ kind: "ok", text: what === "sync" ? "Synced" : r.enqueued ? `Downloading ${plural(r.enqueued, "missing song")}` : "Nothing missing" }); },
    onError: (e) => toast.push({ kind: "err", text: errorText(e) }) });
  if (q.isError) return <><BackLink /><ErrorState error={q.error} retry={() => q.refetch()} /></>;
  if (!q.data) return <><BackLink /><Skeleton /></>;
  const { playlist: pl, tracks } = q.data;
  const total = pl.have_count + pl.missing_count + pl.queued_count;
  const own = (t: PlaylistTrack): PlayTrack | null => (t.matched_file_path && t.derived_status === "have" ? { path: t.matched_file_path, title: t.title, artist: t.artist, album: t.album, duration_ms: null } : null);
  const mine = tracks.flatMap((t) => own(t) ?? []);
  const get_ = pl.missing_count > 0 && <button className="btn get" disabled={act.isPending} onClick={() => act.mutate("enqueue-missing")}><Down />Download {pl.missing_count} missing</button>;
  const sync = <button className="btn" disabled={act.isPending} onClick={() => act.mutate("sync")}>Sync</button>;
  return (
    <>
      <BackLink />
      <EntityHead cover={pl.image_url ?? undefined} title={pl.name} strip={<Strip counts={{ have: pl.have_count, busy: pl.queued_count, total }} />}
        meta={["Spotify playlist", `${pl.have_count} of ${plural(total, "song")} yours`, pl.queued_count ? `${pl.queued_count} on the way` : "", pl.last_synced_at ? `synced ${ago(pl.last_synced_at)}` : "never synced"]}>
        {mine.length ? <PlayButtons label={`playlist ${pl.name}`} load={async () => mine}>{get_}{sync}</PlayButtons> : <>{get_}{sync}</>}
      </EntityHead>
      <div className="seg" role="tablist" aria-label="Show" style={{ marginBottom: 12 }}>
        {FILTERS.map(([f, name]) => <button key={name} role="tab" aria-selected={filter === f} onClick={() => setFilter(f)}>{name}</button>)}
      </div>
      {tracks.length === 0 && <Empty title="No songs here" />}
      <ul className="list">
        {tracks.map((t) => {
          const p = own(t);
          return <SongRow key={t.id} title={t.title} sub={[t.artist, t.album]} ord={t.position + 1} hear={p ? hear(mine, mine.findIndex((x) => x.path === p.path)) : undefined}
            actions={<>{t.derived_status === "have" ? <span className="owned" role="img" aria-label="In your library" title="In your library"><Check width={20} height={20} /></span> : <Pill kind={KIND[t.derived_status]}>{WORD[t.derived_status]}</Pill>}{p && <SongMenu track={p} />}</>} />;
        })}
      </ul>
    </>
  );
}
