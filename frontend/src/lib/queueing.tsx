import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";
import { errorText, post } from "./api";
import { useRefreshJobs } from "./hooks";
import { useToast } from "./toast";
import type { CatTrack, QueueResult } from "./types";

// Downloading from any page. Rows change the instant you press the button (before the server answers), a toast
// confirms with Undo, and the lists refresh so the real state takes over.
interface Q {
  pending: Set<string>;
  queueTracks: (tracks: CatTrack[], what?: string) => Promise<QueueResult | null>;
  queueAlbum: (albumId: string, title: string) => Promise<QueueResult | null>;
}
const BATCH = 100;
const Ctx = createContext<Q | null>(null);

export function QueueingProvider({ children }: { children: ReactNode }) {
  const toast = useToast();
  const refresh = useRefreshJobs();
  const qc = useQueryClient();
  const [pending, setPending] = useState<Set<string>>(new Set());

  const mark = useCallback((ids: string[], on: boolean) => setPending((cur) => {
    const n = new Set(cur);
    ids.forEach((i) => (on ? n.add(i) : n.delete(i)));
    return n;
  }), []);

  const finish = useCallback(async (r: QueueResult, what: string) => {
    const inLib = r.results.filter((x) => x.result === "in_library").length;
    const dup = r.results.filter((x) => x.result === "already_queued").length;
    if (r.queued > 0) {
      toast.push({
        kind: "ok", text: `Downloading ${r.queued === 1 ? what : `${r.queued} songs`}${inLib || dup ? `. ${inLib + dup} skipped: yours or on the way already` : ""}`,
        action: { label: "Undo", run: () => { post("/api/browse/undo", { item_ids: r.item_ids }).then(() => { refresh(); toast.push({ kind: "info", text: "Download cancelled" }); }).catch((e) => toast.push({ kind: "err", text: errorText(e) })); } },
      });
    } else {
      toast.push({ kind: "info", text: inLib ? "Already in your library" : dup ? "Already on its way" : "Nothing to download" });
    }
  }, [toast, refresh]);

  const run = useCallback(async (ids: string[], what: string, req: () => Promise<QueueResult>) => {
    mark(ids, true);
    try {
      const r = await req();
      await finish(r, what);
      await Promise.all(["activity", "queue", "inbox", "status", "browse", "suggest", "playlist", "playlists"].map((k) => qc.invalidateQueries({ queryKey: [k] })));
      return r;
    } catch (e) {
      toast.push({ kind: "err", text: `Couldn't download that: ${errorText(e)}` });
      return null;
    } finally {
      mark(ids, false);
    }
  }, [mark, finish, qc, toast]);

  const queueTracks = useCallback((tracks: CatTrack[], what = "1 song") =>
    run(tracks.map((t) => t.dz_id), what, async () => {
      const all: QueueResult = { ok: true, queued: 0, item_ids: [], results: [] };
      for (let i = 0; i < tracks.length; i += BATCH) {                  // a long album: the server takes 100 at a time
        const r = await post<QueueResult>("/api/browse/queue", { tracks: tracks.slice(i, i + BATCH) });
        all.queued += r.queued; all.item_ids.push(...r.item_ids); all.results.push(...r.results);
      }
      return all;
    }), [run]);
  const queueAlbum = useCallback((albumId: string, title: string) =>
    run([`album:${albumId}`], title, () => post<QueueResult>("/api/browse/queue", { album_id: albumId })), [run]);

  const value = useMemo(() => ({ pending, queueTracks, queueAlbum }), [pending, queueTracks, queueAlbum]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useQueueing(): Q {
  const v = useContext(Ctx);
  if (!v) throw new Error("useQueueing outside QueueingProvider");
  return v;
}
