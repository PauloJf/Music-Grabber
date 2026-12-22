import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { Cover, Empty, ErrorState, Pill, Skeleton, Switch } from "../components/ui";
import { LibraryTabs } from "./Owned";
import { del, errorText, get, patch, post } from "../lib/api";
import { ago, useMe, useRefreshJobs, useStatus } from "../lib/hooks";
import { useToast } from "../lib/toast";
import type { MirrorInfo, Playlist } from "../lib/types";

const MIRROR_TEXT: Record<MirrorInfo["state"], string> = {
  pending: "waiting for the next sync", off: "off", ok: "mirrored", empty: "nothing to mirror yet",
  name_taken: "name taken in Navidrome", deleted_remotely: "deleted in Navidrome", error: "error",
};

interface Mine { spotify_id: string; name: string; image_url: string; track_count?: number; watched: boolean }

/** Your own Spotify playlists, to watch one without hunting for its link (asked for when opened; administrators). */
function MyPlaylists({ onWatch, busy }: { onWatch: (id: string) => void; busy: boolean }) {
  const q = useQuery({ queryKey: ["playlists", "mine"], queryFn: () => get<{ playlists: Mine[] }>("/api/spotify/playlists"), staleTime: 60_000, retry: false });
  if (q.isLoading) return <Skeleton rows={3} />;
  if (q.isError) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  if (!q.data!.playlists.length) return <p className="muted">No playlists on this Spotify account.</p>;
  return (
    <ul className="list" style={{ margin: "8px 0 20px" }}>
      {q.data!.playlists.map((p) => (
        <li key={p.spotify_id} className="item" style={{ gridTemplateColumns: "auto 1fr auto" }}>
          <Cover src={p.image_url} name={p.name} />
          <div style={{ minWidth: 0 }}><div className="t clamp">{p.name}</div>{p.track_count != null && <div className="s">{p.track_count} tracks</div>}</div>
          {p.watched ? <Pill kind="ok">Watching</Pill> : <button className="btn sm" aria-label={`Watch ${p.name}`} disabled={busy} onClick={() => onWatch(p.spotify_id)}>Watch</button>}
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
    onSuccess: (r) => ok(r.enqueued ? `Queued ${r.enqueued} missing track${r.enqueued > 1 ? "s" : ""}` : "Nothing missing")() });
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
      <section className="hero" style={{ paddingBottom: 0 }}>
        <div className="eyebrow">Library</div><h1>Playlists you watch</h1>
        <p>Missing tracks from these Spotify playlists are queued automatically.</p>
      </section>
      <LibraryTabs />
      <form className="row" onSubmit={submit} style={{ margin: "14px 0 6px" }}>
        <div className="grow" style={{ minWidth: 220 }}><input aria-label="Spotify playlist URL" placeholder="Paste a Spotify playlist link" value={value} onChange={(e) => setValue(e.target.value)} /></div>
        <button className="btn primary" disabled={add.isPending || !value.trim()}>{add.isPending ? "Adding…" : "Watch playlist"}</button>
        <button type="button" className="btn" disabled={sync.isPending || lists.length === 0} onClick={() => sync.mutate(null)}>{sync.isPending ? "Syncing…" : "Sync all"}</button>
      </form>
      {isAdmin && sp?.connected && <button className="btn quiet sm" style={{ paddingLeft: 0 }} aria-expanded={picking} onClick={() => setPicking(!picking)}>{picking ? "Hide your Spotify playlists" : "Pick from your Spotify playlists"}</button>}
      {picking && <MyPlaylists busy={add.isPending} onWatch={(id) => add.mutate(id)} />}
      {sp?.configured && !sp.connected && <div className="banner warn row" role="status"><span className="grow">Spotify isn't connected, so playlists don't sync.{sp.last_error ? ` ${sp.last_error}` : ""}</span>{isAdmin && <Link className="btn sm" to="/settings#connections">Connect it</Link>}</div>}
      {sp?.connected && sp.last_error && <div className="banner warn" role="status">The last sync had a problem: {sp.last_error}</div>}
      {q.isLoading && <Skeleton rows={3} />}
      {q.isError && <ErrorState error={q.error} retry={() => q.refetch()} />}
      {q.isSuccess && lists.length === 0 && <Empty title="No playlists yet">Paste a Spotify playlist link above and its missing tracks will be queued.</Empty>}
      {lists.length > 0 && (
        <ul className="list" style={{ marginTop: 14 }}>
          {lists.map((p) => (
            <li key={p.id} className={`item ${p.enabled ? "" : "dim"}`} style={{ gridTemplateColumns: "auto 1fr", alignItems: "start" }}>
              <Switch ariaLabel={`Watch ${p.name}`} checked={!!p.enabled} onChange={(v) => toggle.mutate({ id: p.id, enabled: v })} />
              <div style={{ minWidth: 0 }}>
                <Link className="t" to={`/playlists/${p.id}`} style={{ fontSize: 17 }}>{p.name}</Link>
                <div className="row tight" style={{ margin: "5px 0 8px" }}>
                  <Pill kind="ok">{p.have_count} have</Pill><Pill kind="warn">{p.missing_count} missing</Pill><Pill kind="signal">{p.queued_count} queued</Pill>
                  {p.new_count > 0 && <Pill kind="mute">{p.new_count} new</Pill>}
                  <span className="muted" style={{ fontSize: 12 }}>{p.last_synced_at ? `synced ${ago(p.last_synced_at)}` : "never synced"}</span>
                </div>
                {p.mirror && (
                  <div className="row tight" style={{ margin: "0 0 8px" }}>
                    <label className="row tight muted" style={{ fontSize: 12 }}>
                      <Switch ariaLabel={`Mirror ${p.name} to Navidrome`} checked={p.mirror.state !== "off"}
                        onChange={(v) => mirror.mutate({ id: p.id, action: v ? "on" : "off" })} /> Navidrome playlist
                    </label>
                    <Pill kind={p.mirror.state === "ok" ? "ok" : p.mirror.state === "off" ? "mute" : "warn"}>{MIRROR_TEXT[p.mirror.state]}</Pill>
                    {p.mirror.state === "ok" && <span className="muted" style={{ fontSize: 12 }}>
                      {p.mirror.matched} track{p.mirror.matched === 1 ? "" : "s"}{p.mirror.unresolved ? `, ${p.mirror.unresolved} not in Navidrome yet` : ""}
                    </span>}
                    {(p.mirror.error || p.mirror.note) && <span className="muted" style={{ fontSize: 12 }}>{p.mirror.error || p.mirror.note}</span>}
                    {(p.mirror.state === "deleted_remotely" || p.mirror.state === "name_taken" || p.mirror.state === "error") &&
                      <button className="btn sm" disabled={mirror.isPending} onClick={() => mirror.mutate({ id: p.id, action: "reset" })}>Try again</button>}
                    {p.mirror.state !== "off" && <button className="btn sm quiet" disabled={mirror.isPending} onClick={() => mirror.mutate({ id: p.id, action: "now" })}>Mirror now</button>}
                  </div>
                )}
                <div className="row tight">
                  <button className="btn sm" disabled={sync.isPending} onClick={() => sync.mutate(p.id)}>Sync</button>
                  <button className="btn sm signal" disabled={p.missing_count === 0 || queueMissing.isPending} onClick={() => queueMissing.mutate(p.id)}>Queue missing</button>
                  <button className="btn sm quiet danger" onClick={() => { if (confirm(`Stop watching “${p.name}”? Downloaded files are not touched.`)) remove.mutate(p.id); }}>Remove</button>
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
