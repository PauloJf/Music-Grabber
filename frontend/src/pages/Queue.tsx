import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import { DownloadsHead } from "../components/heads";
import { Down, Retry, X } from "../components/icons";
import Menu, { MenuItem } from "../components/Menu";
import { Empty, ErrorState, Pill, SectionHead, Skeleton } from "../components/ui";
import { JOB_WORD, TERMINAL, del, errorText, get, post } from "../lib/api";
import { ago, plural, useRefreshJobs } from "../lib/hooks";
import { useToast } from "../lib/toast";
import type { Candidate, QueueEvent, QueueItem } from "../lib/types";

function Details({ id }: { id: number }) {
  const q = useQuery({ queryKey: ["queue-item", id], queryFn: () => get<{ item: QueueItem; candidates: Candidate[]; events: QueueEvent[] }>(`/api/queue/${id}`) });
  if (q.isLoading) return <p className="muted">Loading…</p>;
  if (q.isError) return <ErrorState error={q.error} />;
  const { item, events } = q.data!;
  return (
    <div className="stack">
      {item.error && <div className="banner err" style={{ margin: 0 }}>{item.error}</div>}
      {item.final_path && <div><span className="muted small">Saved as</span><div className="code wrap">{item.final_path}</div></div>}
      <dl className="kv small">{events.map((e) => <div key={e.id} style={{ display: "contents" }}><dt>{e.created_at ? new Date(e.created_at).toLocaleTimeString() : ""}</dt><dd className="wrap">{e.event}{e.detail ? `: ${e.detail}` : ""}</dd></div>)}</dl>
    </div>
  );
}

const SOURCE: Record<string, string> = { deezer: "Deezer", ytdlp: "YouTube" };
const RUNNING = ["searching", "downloading", "transcoding", "tagging", "placing"];

/** What is being downloaded, what waits, what went wrong and what came in. */
export default function Queue() {
  const qc = useQueryClient();
  const toast = useToast();
  const refresh = useRefreshJobs();
  const navigate = useNavigate();
  const [open, setOpen] = useState<number | null>(null);
  const all = useQuery({ queryKey: ["queue", "unfinished"], queryFn: () => get<{ items: QueueItem[] }>("/api/queue?status=unfinished"), refetchInterval: 2000 });
  const hist = useQuery({ queryKey: ["queue", "history"], queryFn: () => get<{ items: QueueItem[] }>("/api/queue/history"), refetchInterval: 6000 });

  const act = useMutation({
    mutationFn: ({ method, path, body }: { method: "post" | "del"; path: string; body?: unknown; ok?: string }) => (method === "post" ? post(path, body ?? {}) : del(path)),
    onSuccess: (_d, v) => { if (v.ok) toast.push({ kind: "ok", text: v.ok }); refresh(); qc.invalidateQueries({ queryKey: ["queue"] }); },
    onError: (e) => toast.push({ kind: "err", text: errorText(e) }),
  });
  const fail = (e: unknown) => toast.push({ kind: "err", text: errorText(e) });
  const run = (method: "post" | "del", path: string, ok?: string, body?: unknown) => act.mutate({ method, path, ok, body });
  // Not started yet: cancelling can be taken back (it gets its old place again).
  const cancel = (it: QueueItem) => { post(`/api/queue/${it.id}/cancel`).then(() => { refresh(); toast.push({ kind: "ok", text: `Cancelled ${it.title}`,
    action: { label: "Undo", run: () => run("post", `/api/queue/${it.id}/retry`, `${it.title} is waiting again`) } }); }).catch(fail); };
  const rematch = (it: QueueItem) => { post(`/api/queue/${it.id}/rematch`).then(() => { refresh(); navigate(`/inbox/${it.id}`); }).catch(fail); };
  const cancelAll = (n: number) => { if (window.confirm(`Cancel all ${n} waiting downloads?`)) post<{ cancelled: number }>("/api/queue/cancel-waiting")
    .then((r) => { refresh(); toast.push({ kind: "ok", text: `Cancelled ${plural(r.cancelled, "download")}` }); }).catch(fail); };

  const items = all.data?.items ?? [];
  const now = items.filter((i) => RUNNING.includes(i.status));
  const next = items.filter((i) => i.status === "pending").sort((a, b) => (b.priority ?? 0) - (a.priority ?? 0) || a.id - b.id);   // the order they will run in
  const review = items.filter((i) => i.status === "awaiting_user");
  const failed = items.filter((i) => i.status === "failed");
  const done = (hist.data?.items ?? []).filter((i) => i.status !== "failed" || !failed.some((f) => f.id === i.id)).slice(0, 25);

  const row = (it: QueueItem, actions: ReactNode, below?: ReactNode, menu?: (close: () => void) => ReactNode) => (
    <li key={it.id} className="song nolead">
      <div style={{ minWidth: 0 }}>
        <div className="t clamp2">{it.title}</div>
        <div className="s">{it.artist && <span>{it.artist}</span>}{it.album && <span>{it.album}</span>}{it.requested_by && <span>Asked for by {it.requested_by}{it.requested_for ? ` for ${it.requested_for}` : ""}</span>}</div>
        {below}
        {it.note && <div className="s"><span>{it.note}</span></div>}
      </div>
      <div className="end">{actions}
        <Menu label={`More for ${it.title}`}>{({ close }) => <>
          {menu?.(close)}
          <MenuItem onClick={() => { close(); setOpen(open === it.id ? null : it.id); }}>{open === it.id ? "Close details" : "Details"}</MenuItem>
          {TERMINAL.includes(it.status) && <MenuItem onClick={() => { close(); run("del", `/api/queue/${it.id}`); }}>Remove from this list</MenuItem>}</>}</Menu>
      </div>
      {open === it.id && <div className="open"><Details id={it.id} /></div>}
    </li>
  );
  const section = (title: string, list: QueueItem[], body: (it: QueueItem) => ReactNode, extra?: ReactNode) => list.length === 0 ? null : (
    <section><SectionHead title={<>{title} <span className="muted num" style={{ fontWeight: 500 }}>{list.length}</span></>}>{extra}</SectionHead><ul className="list">{list.map(body)}</ul></section>
  );

  return (
    <>
      <DownloadsHead review={review.length} />
      {all.isError && <ErrorState error={all.error} retry={() => all.refetch()} />}
      {all.isLoading && <Skeleton rows={4} />}
      {all.isSuccess && items.length === 0 && (hist.data?.items.length ?? 0) === 0 && (
        <Empty title="No downloads yet"><p>What you download shows up here while it is on its way.</p><Link className="btn have" to="/discover">Search for music</Link></Empty>
      )}
      {section("Downloading", now, (it) => row(it, <button className="btn sm" aria-label={`Cancel ${it.title}`} onClick={() => run("post", `/api/queue/${it.id}/cancel`, `Cancelled ${it.title}`)}>Cancel</button>,
        <div style={{ marginTop: 7, maxWidth: 420 }}><div className="row between small muted num"><span>{JOB_WORD[it.status] ?? it.status}{it.provider ? ` from ${SOURCE[it.provider] ?? it.provider}` : ""}</span><span>{Math.round((it.progress ?? 0) * 100)}%</span></div><div className="bar" style={{ marginTop: 4 }}><i style={{ width: `${Math.round((it.progress ?? 0) * 100)}%` }} /></div></div>))}
      {section("Waiting", next, (it) => row(it, <button className="btn quiet icon sm" aria-label={`Cancel ${it.title}`} title="Cancel" onClick={() => cancel(it)}><X /></button>, undefined,
        (close) => <MenuItem onClick={() => { close(); run("post", `/api/queue/${it.id}/priority`, `${it.title} is next`, { priority: "front" }); }}>Download first</MenuItem>),
        next.length > 1 && <button className="btn quiet sm" onClick={() => cancelAll(next.length)}>Cancel all</button>)}
      {section("Failed", failed, (it) => row(it, <button className="btn sm" aria-label={`Try ${it.title} again`} onClick={() => run("post", `/api/queue/${it.id}/retry`, `Trying ${it.title} again`)}><Retry />Try again</button>,
        <div className="s" style={{ color: "var(--err)" }}><span>{it.error || "Failed"}</span></div>, (close) => <MenuItem onClick={() => { close(); rematch(it); }}>Choose another version</MenuItem>),
        failed.length > 1 && <button className="btn quiet sm" onClick={() => run("post", "/api/queue/retry-failed", "Trying them all again")}>Try all again</button>)}
      {section("Finished", done, (it) => row(it,
        <>{it.status === "skipped" && <button className="btn sm" aria-label={`Download ${it.title}`} onClick={() => run("post", `/api/queue/${it.id}/retry`, `Downloading ${it.title}`)}><Down />Download</button>}
          {it.status !== "done" && <Pill kind={it.status === "failed" ? "err" : "mute"}>{JOB_WORD[it.status] ?? it.status}</Pill>}<span className="small">{ago(it.updated_at)}</span></>, undefined,
        (close) => it.status === "done" && <MenuItem onClick={() => { close(); rematch(it); }}>Wrong song? Choose another version</MenuItem>),
        <button className="btn quiet sm" onClick={() => run("post", "/api/queue/clear-completed", "List cleared")}>Clear list</button>)}
    </>
  );
}
