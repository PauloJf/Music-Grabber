import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { DownloadsHead } from "../components/heads";
import { Down } from "../components/icons";
import Menu, { MenuItem } from "../components/Menu";
import { Banner, Cover, Empty, ErrorState, Meta, Pill, Skeleton, Strip } from "../components/ui";
import { del, errorText, get, patch, post } from "../lib/api";
import { ago, plural, useActivity, useMe, useRefreshJobs, useStatus } from "../lib/hooks";
import { useToast } from "../lib/toast";
import type { MirrorInfo, Playlist } from "../lib/types";

const MIRROR_TEXT: Record<MirrorInfo["state"], string> = {
  pending: "waiting for the next sync", off: "off", ok: "up to date", empty: "nothing to copy yet",
  name_taken: "that name is taken in Navidrome", deleted_remotely: "it was deleted in Navidrome", error: "it went wrong",
};

interface Mine { spotify_id: string; name: string; image_url: string; track_count?: number; watched: boolean }

/** Your own Spotify playlists, to watch one without hunting for its link (asked for when opened; administrators). */
function MyPlaylists({ onWatch, busy }: { onWatch: (id: string) => void; busy: boolean }) {
  const q = useQuery({ queryKey: ["playlists", "mine"], queryFn: () => get<{ playlists: Mine[] }>("/api/spotify/playlists"), staleTime: 60_000, retry: false });
  if (q.isLoading) return <Skeleton rows={3} />;
  if (q.isError) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  if (!q.data!.playlists.length) return <p className="muted">No playlists on this Spotify account.</p>;
  return (
    <ul className="list">
      {q.data!.playlists.map((p) => (
        <li key={p.spotify_id} className="song">
          <Cover src={p.image_url} name={p.name} />
          <div style={{ minWidth: 0 }}><div className="t clamp2">{p.name}</div>{p.track_count != null && <div className="s">{plural(p.track_count, "song")}</div>}</div>
          <div className="end">{p.watched ? <Pill kind="ok">Watching</Pill> : <button className="btn sm" aria-label={`Watch ${p.name}`} disabled={busy} onClick={() => onWatch(p.spotify_id)}>Watch</button>}</div>
        </li>))}
    </ul>
  );
}

export default function Playlists() {
  const qc = useQueryClient();
  const toast = useToast();
  const refresh = useRefreshJobs();
  const [value, setValue] = useState("");
  const q = useQuery({ queryKey: ["playlists"], queryFn: () => get<{ playlists: Playlist[] }>("/api/playlists"), refetchInterval: 6000 });
  const ok = (text: string) => () => { toast.push({ kind: "ok", text }); refresh(); qc.invalidateQueries({ queryKey: ["playlists"] }); };
  const fail = (e: unknown) => toast.push({ kind: "err", text: errorText(e) });
  const add = useMutation({ mutationFn: (v: string) => post<{ connected: boolean }>("/api/playlists", { value: v }), onError: fail,
    onSuccess: (r) => { setValue(""); ok(r.connected ? "Playlist added, syncing" : "Added. Connect Spotify to sync it")(); } });
  const sync = useMutation({ mutationFn: (id: number | null) => post<{ error?: string }>(id == null ? "/api/sync" : `/api/playlists/${id}/sync`), onError: fail,
    onSuccess: (r) => { if (r.error) { refresh(); fail(new Error(`Some playlists didn't sync. ${r.error}`)); } else ok("Synced")(); } });
  const toggle = useMutation({ mutationFn: ({ id, enabled }: { id: number; enabled: boolean }) => patch(`/api/playlists/${id}`, { enabled }), onSuccess: ok("Updated"), onError: fail });
  const queueMissing = useMutation({ mutationFn: (id: number) => post<{ enqueued: number }>(`/api/playlists/${id}/enqueue-missing`), onError: fail,
    onSuccess: (r) => ok(r.enqueued ? `Downloading ${plural(r.enqueued, "missing song")}` : "Nothing missing")() });
  const mirror = useMutation({ mutationFn: ({ id, action }: { id: number; action: "now" | "on" | "off" | "reset" }) => post(`/api/playlists/${id}/mirror`, { action }),
    onSuccess: ok("Updated"), onError: fail });
  const remove = useMutation({ mutationFn: (id: number) => del(`/api/playlists/${id}`), onSuccess: ok("Removed"), onError: fail });
  const submit = (e: FormEvent) => { e.preventDefault(); if (value.trim()) add.mutate(value.trim()); };
  const [picking, setPicking] = useState(false);
  const isAdmin = useMe().data?.user.role === "admin";
  const sp = useStatus().data?.spotify;
  const lists = q.data?.playlists ?? [];

  return (
    <>
      <DownloadsHead review={useActivity().data?.inbox ?? 0} actions={lists.length > 0 && <button className="btn" disabled={sync.isPending} onClick={() => sync.mutate(null)}>{sync.isPending ? "Syncing…" : "Sync all"}</button>} />
      <p className="ink2 prose" style={{ marginTop: 0 }}>Watch a Spotify playlist and the songs you don't have are downloaded as they are added to it.</p>
      <form className="row" onSubmit={submit}>
        <div className="grow" style={{ minWidth: 200 }}><input aria-label="Spotify playlist link" placeholder="Paste a Spotify playlist link" value={value} onChange={(e) => setValue(e.target.value)} /></div>
        <button className="btn have" disabled={add.isPending || !value.trim()}>{add.isPending ? "Adding…" : "Watch playlist"}</button>
      </form>
      {isAdmin && sp?.connected && <button className="btn quiet sm back" aria-expanded={picking} onClick={() => setPicking(!picking)}>{picking ? "Close your Spotify playlists" : "Pick from your Spotify playlists"}</button>}
      {picking && <MyPlaylists busy={add.isPending} onWatch={(id) => add.mutate(id)} />}
      {sp?.configured && !sp.connected && <Banner kind="warn" action={isAdmin && <Link className="btn sm" to="/settings#connections">Connect it</Link>}>Spotify isn't connected, so playlists don't sync.{sp.last_error ? ` ${sp.last_error}` : ""}</Banner>}
      {sp?.connected && sp.last_error && <Banner kind="warn">The last sync had a problem: {sp.last_error}</Banner>}
      {q.isLoading && <Skeleton rows={3} />}
      {q.isError && <ErrorState error={q.error} retry={() => q.refetch()} />}
      {q.isSuccess && lists.length === 0 && <Empty title="No playlists watched yet">Paste a playlist link above to start.</Empty>}
      <ul className="list lines" style={{ marginTop: 14 }}>{lists.map((p) => <Watched key={p.id} p={p} busy={sync.isPending} getting={queueMissing.isPending} onSync={() => sync.mutate(p.id)} onGet={() => queueMissing.mutate(p.id)}
        onWatch={(v) => toggle.mutate({ id: p.id, enabled: v })} onMirror={(action) => mirror.mutate({ id: p.id, action })} onRemove={() => { if (confirm(`Stop watching “${p.name}”? Downloaded files are not touched.`)) remove.mutate(p.id); }} />)}</ul>
    </>
  );
}

function Watched({ p, busy, getting, onSync, onGet, onWatch, onMirror, onRemove }: {
  p: Playlist; busy: boolean; getting: boolean; onSync: () => void; onGet: () => void; onWatch: (v: boolean) => void; onMirror: (a: "now" | "on" | "off" | "reset") => void; onRemove: () => void;
}) {
  const m = p.mirror, total = p.have_count + p.missing_count + p.queued_count;
  const stuck = m && ["deleted_remotely", "name_taken", "error"].includes(m.state);
  return (
    <li>
      <div className="row nowrap" style={{ alignItems: "flex-start", gap: 14 }}>
        <Cover src={p.image_url ?? undefined} name={p.name} />
        <div className="grow">
          <Link className="wrap" style={{ fontWeight: 700, fontSize: 17, textDecoration: "none" }} to={`/playlists/${p.id}`}>{p.name}</Link>
          <Meta>{[p.enabled ? "" : "Not watching", `${p.have_count} of ${plural(total, "song")}`, p.queued_count ? `${p.queued_count} on the way` : "", p.new_count ? `${p.new_count} new` : "", p.last_synced_at ? `synced ${ago(p.last_synced_at)}` : "never synced"]}</Meta>
          <div style={{ margin: "9px 0", maxWidth: 420 }}><Strip counts={{ have: p.have_count, busy: p.queued_count, total }} /></div>
          {m && m.state !== "off" && <p className="small muted" style={{ margin: "0 0 8px" }}>Navidrome playlist: {MIRROR_TEXT[m.state]}{m.state === "ok" ? `, ${plural(m.matched, "song")}${m.unresolved ? ` (${m.unresolved} not in Navidrome yet)` : ""}` : ""}. {m.error || m.note}
            {stuck && <> <button className="btn link small" onClick={() => onMirror("reset")}>Try again</button></>}</p>}
          <div className="row tight">
            {p.missing_count > 0 && <button className="btn sm dl" aria-label={`Download the ${p.missing_count} missing songs of ${p.name}`} disabled={getting} onClick={onGet}><Down />Download {p.missing_count} missing</button>}
            <button className="btn sm" aria-label={`Sync ${p.name}`} disabled={busy} onClick={onSync}>Sync</button>
          </div>
        </div>
        <Menu label={`More for ${p.name}`}>{({ close }) => <>
          <MenuItem onClick={() => { close(); onWatch(!p.enabled); }}>{p.enabled ? "Pause watching" : "Watch again"}</MenuItem>
          {m && <MenuItem onClick={() => { close(); onMirror(m.state === "off" ? "on" : "off"); }}>{m.state === "off" ? "Copy to a Navidrome playlist" : "Stop copying to Navidrome"}</MenuItem>}
          {m && m.state !== "off" && <MenuItem onClick={() => { close(); onMirror("now"); }}>Copy to Navidrome now</MenuItem>}
          <MenuItem danger onClick={() => { close(); onRemove(); }}>Remove from this list</MenuItem></>}</Menu>
      </div>
    </li>
  );
}
