import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { get } from "./api";
import type { Activity, CatTrack, Me, Status } from "./types";

export const useStatus = () => useQuery({ queryKey: ["status"], queryFn: () => get<Status>("/api/status"), refetchInterval: 8000 });
/** Whether the library player can play (a Subsonic server is configured). */
export const usePlayerOn = () => !!useStatus().data?.player?.enabled;

/** Whether this account may change things there (favourites, ratings, playlists, shared links): not while it plays through
 *  the installation's own login. */
export const usePlayerEdit = () => { const p = useStatus().data?.player; return !!p?.enabled && p.can_edit !== false; };

/** Whether shared links can be made there: not every music server has them. */
export const usePlayerShare = () => { const edit = usePlayerEdit(), p = useStatus().data?.player; return edit && p?.can_share !== false; };

/** Whether there is a home page: it needs suggestions, or a player that knows what you played. */
export const useHome = () => { const d = useStatus().data; return !!d && (!!d.releases_enabled || !!d.player?.enabled); };

/** Live job feed: polls fast while anything is running, slowly otherwise. */
export function useActivity() {
  return useQuery({
    queryKey: ["activity"], queryFn: () => get<Activity>("/api/activity"),
    refetchInterval: (q) => ((q.state.data?.active.length ?? 0) > 0 ? 1500 : 6000),
  });
}

export const hasLive = (tracks?: CatTrack[]) => !!tracks?.some((t) => ["queued", "active"].includes(t.state.kind));

/** After an action: refresh everything that shows job state. */
export function useRefreshJobs() {
  const qc = useQueryClient();
  return useCallback(() => {
    for (const k of ["activity", "queue", "inbox", "status", "browse", "playlists", "playlist"]) qc.invalidateQueries({ queryKey: [k] });
  }, [qc]);
}

export const plural = (n: number, one: string, many = `${one}s`) => `${n.toLocaleString("en-GB")} ${n === 1 ? one : many}`;
/** A list's running time: "42 min", "1 h 5 min". */
export const fmtLong = (ms?: number | null) => {
  const m = Math.round((ms ?? 0) / 60000);
  return !m ? "" : m < 60 ? `${m} min` : `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ""}`;
};
export const fmtDuration = (ms?: number | null) => {
  if (!ms) return "";
  const s = Math.round(ms / 1000);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
};
export const fmtCount = (n?: number | null) => (n == null ? "" : n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${Math.round(n / 1e3)}k` : String(n));
export const ago = (iso?: string | null) => {
  if (!iso) return "";
  const s = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  return s < 60 ? "just now" : s < 3600 ? `${Math.floor(s / 60)} min ago` : s < 86400 ? `${Math.floor(s / 3600)} h ago` : `${Math.floor(s / 86400)} d ago`;
};

export const useMe = () => useQuery({ queryKey: ["me"], queryFn: () => get<Me>("/api/me"), staleTime: 60_000 });

/** The browser tab's title, for a page named after what it shows. Layout names the others. */
export function useTitle(title?: string | null) {
  useEffect(() => { if (title) document.title = `${title} - Music Grabber`; }, [title]);
}

/** Ref for a strip of tabs: where it is too narrow for all of them, scroll it (not the page) to the open one. */
export const showActiveTab = (nav: HTMLElement | null) => {
  const on = nav?.querySelector<HTMLElement>(".on, [aria-selected=true]");
  if (nav && on) nav.scrollLeft = on.offsetLeft - (nav.clientWidth - on.offsetWidth) / 2;
};

/** A filter box whose text lives in the address (?q=, replacing it), so Back returns to the filtered list. ``set``
 *  puts another choice there too. Changes build on each other even before the router has caught up with the last one. */
export function useUrlFilter(ms = 250) {
  const [params, setParams] = useSearchParams();
  const latest = useRef(params);
  useEffect(() => { latest.current = params; }, [params]);
  const go = useRef(setParams);
  go.current = setParams;
  const set = useCallback((key: string, value: string) => {
    const n = new URLSearchParams(latest.current);
    if (value) n.set(key, value); else n.delete(key);
    latest.current = n;
    go.current(n, { replace: true });
  }, []);
  const q = params.get("q") ?? "";
  const [text, setText] = useState(q);
  useEffect(() => {
    if (text.trim() === q) return;
    const id = window.setTimeout(() => set("q", text.trim()), ms);
    return () => window.clearTimeout(id);
  }, [text, q, ms, set]);
  return { text, setText, q, params, set };
}
