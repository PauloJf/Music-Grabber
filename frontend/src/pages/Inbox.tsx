import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Empty, ErrorState, Meta, Skeleton } from "../components/ui";
import { Down, Pause, Play } from "../components/icons";
import { DownloadsHead } from "../components/heads";
import { errorText, get, post } from "../lib/api";
import { fmtDuration, useRefreshJobs } from "../lib/hooks";
import { usePlayer } from "../lib/player";
import { useToast } from "../lib/toast";
import type { InboxItem, InboxPreview } from "../lib/types";

const SOURCE: Record<string, string> = { deezer: "Deezer", ytdlp: "YouTube" };
const grade = (s: number | null) => (s == null ? "" : s >= 0.85 ? "hi" : s >= 0.55 ? "mid" : "lo");

function useAction<V>(fn: (v: V) => Promise<unknown>, ok: string) {
  const toast = useToast();
  const refresh = useRefreshJobs();
  return useMutation({ mutationFn: fn, onSuccess: () => { toast.push({ kind: "ok", text: ok }); refresh(); }, onError: (e) => toast.push({ kind: "err", text: errorText(e) }) });
}

// Play for a candidate (or, with no candidate, the original track): fetches the preview on demand (one
// lookup per press, not one per row), then plays it in the shared player. A YouTube candidate's clip is
// cut on the server and takes a few seconds; if that fails the button becomes a link that opens the
// video in a new tab, so there is always a way to listen.
function ClipButton({ itemId, candidateId, label, link }: { itemId: number; candidateId?: number; label: string; link?: string }) {
  const { playing, toggle, stop } = usePlayer();
  const toast = useToast();
  const [openUrl, setOpenUrl] = useState("");
  const key = `inbox-${itemId}-${candidateId ?? "source"}`;
  const on = playing === key;
  const load = useMutation({
    mutationFn: () => get<InboxPreview>(`/api/inbox/${itemId}/preview${candidateId ? `?candidate=${candidateId}` : ""}`),
    onSuccess: (r) => {
      if (r.url) { toggle(key, r.url); return; }
      toast.push({ kind: "info", text: r.reason || "No preview available" });
      const next = r.open_url || link || "";
      if (next.startsWith("https://")) setOpenUrl(next);
    },
    onError: (e) => { toast.push({ kind: "err", text: errorText(e) }); if (link?.startsWith("https://")) setOpenUrl(link); },
  });
  if (openUrl) return <a className="btn sm" href={openUrl} target="_blank" rel="noopener noreferrer" aria-label={`Open ${label} to listen`}>Open on YouTube</a>;
  return (
    <button className="btn icon" aria-label={`${on ? "Stop" : "Preview"} ${label}`} aria-pressed={on} aria-busy={load.isPending} disabled={load.isPending}
      title={load.isPending ? "Getting a 30-second clip…" : undefined} onClick={() => (on ? stop() : load.mutate())}>
      {load.isPending ? <span className="ring spin" style={{ width: 20, height: 20 }} /> : on ? <Pause /> : <Play />}
    </button>
  );
}

function ItemCard({ item }: { item: InboxItem }) {
  const [query, setQuery] = useState("");
  const choose = useAction((cid: number) => post(`/api/inbox/${item.id}/choose`, { candidate_id: cid }), "Downloading your choice");
  const search = useAction((q: string) => post(`/api/inbox/${item.id}/search`, { query: q }), "Searching again");
  const again = useAction<void>(() => post(`/api/inbox/${item.id}/research`), "Searching again");
  const toast = useToast();
  const refresh = useRefreshJobs();
  const fail = (e: unknown) => toast.push({ kind: "err", text: errorText(e) });
  const skip = useMutation({ mutationFn: () => post<{ kept?: boolean }>(`/api/inbox/${item.id}/skip`), onError: fail,
    onSuccess: (r) => {
      refresh();
      if (r.kept) toast.push({ kind: "ok", text: "Kept the version you have" });
      else toast.push({ kind: "ok", text: "Skipped", action: { label: "Undo", run: () => { post(`/api/queue/${item.id}/retry`).then(() => { refresh(); toast.push({ kind: "info", text: "Searching for it again" }); }).catch(fail); } } });
    } });
  const replacing = !!item.final_path;                          // already filed: sent here to be replaced
  const busy = choose.isPending || search.isPending || again.isPending || skip.isPending;
  return (
    <article className="review" aria-label={`${item.title} by ${item.artist}`}>
      <div className="row between nowrap">
        <div style={{ minWidth: 0 }}><h2 className="wrap">{item.title}</h2><Meta>{[item.artist, item.album, fmtDuration(item.duration_ms)]}</Meta></div>
        {item.isrc && <ClipButton itemId={item.id} label={`the original ${item.title}`} />}
      </div>
      {replacing ? <p className="ink2 prose">You already have a version of this. A new choice is saved next to it; delete the old file yourself if you don't want both. Keep leaves things as they are.</p>
        : item.note && <p className="ink2 prose">{item.note}</p>}
      {item.candidates.length === 0 ? <p className="muted">Nothing was found. Try other words below.</p> : (
        <ul className="list">
          {item.candidates.map((c) => (
            <li key={c.id} className="song">
              <span className={`score ${grade(c.score)}`} title="How well it matches" aria-label={`Matches ${Math.round((c.score ?? 0) * 100)}%`}>{c.score == null ? "" : `${Math.round(c.score * 100)}%`}</span>
              <div style={{ minWidth: 0 }}>
                <div className="t wrap">{c.title}</div>
                <div className="s">{[c.artist, c.album, fmtDuration(c.duration_ms), `${SOURCE[c.provider] ?? c.provider}${c.quality ? ` ${c.quality}` : ""}`].filter(Boolean).map((x, i) => <span key={i}>{x}</span>)}</div>
              </div>
              <div className="end">
                {c.provider === "deezer" || c.provider === "ytdlp"
                  ? <ClipButton itemId={item.id} candidateId={c.id} label={`${c.title} by ${c.artist}`} link={c.provider === "ytdlp" ? c.url ?? undefined : undefined} /> : null}
                <button className="btn icon dl" disabled={busy} aria-label={`Download ${c.title} by ${c.artist}`} onClick={() => choose.mutate(c.id)}><Down /><span className="word">Download</span></button>
              </div>
            </li>
          ))}
        </ul>
      )}
      <form className="row" style={{ marginTop: 12 }} onSubmit={(e) => { e.preventDefault(); if (query.trim()) search.mutate(query.trim()); else again.mutate(); }}>
        <div className="grow" style={{ minWidth: 200 }}><input aria-label={`Search again for ${item.title}`} placeholder="Other words to search for" value={query} onChange={(e) => setQuery(e.target.value)} /></div>
        <button className="btn" disabled={busy}>Search again</button>
        <button type="button" className="btn quiet" disabled={busy} onClick={() => skip.mutate()}>{replacing ? "Keep mine" : "Skip"}</button>
      </form>
    </article>
  );
}

/** Songs whose best match wasn't sure enough to download on its own: you choose. */
export default function Inbox() {
  const { id } = useParams();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["inbox"], queryFn: () => get<{ items: InboxItem[] }>("/api/inbox"), refetchInterval: 4000 });
  const all = useAction<void>(() => post("/api/inbox/research-all"), "Searching again for all");
  const every = q.data?.items ?? [];
  const items = every.filter((i) => !id || String(i.id) === id);
  return (
    <>
      <DownloadsHead review={every.length} />
      <div className="row between">
        <p className="ink2 prose" style={{ margin: 0 }}>The best match for these wasn't sure enough to download on its own. Listen, then pick the right one.</p>
        {id && every.length > 1 && <Link to="/inbox" className="btn sm">Show all {every.length}</Link>}
        {!id && items.length > 1 && <button className="btn sm" onClick={() => all.mutate(undefined, { onSuccess: () => qc.invalidateQueries({ queryKey: ["inbox"] }) })}>Search again for all</button>}
      </div>
      {q.isLoading && <Skeleton rows={3} />}
      {q.isError && <ErrorState error={q.error} retry={() => q.refetch()} />}
      {q.isSuccess && items.length === 0 && <Empty title={id ? "This one is settled" : "Nothing to review"}>When a download isn't a sure match, it waits here for you.</Empty>}
      {items.map((it) => <ItemCard key={it.id} item={it} />)}
    </>
  );
}
