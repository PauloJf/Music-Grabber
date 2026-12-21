import { useEffect, useState } from "react";
import { get } from "./api";

// Covers of your own albums are signed links that expire (the server keeps them short-lived). A queue kept in the
// browser, or a page left open for hours, outlives them: those are signed again (once per album, while fresh).

const LINK = /^\/api\/library\/cover\/([^/?#]+)\?(.*)$/;
const MARGIN_MS = 60_000;                                 // a link about to expire counts as expired
const fresh = new Map<string, Promise<string>>();

/** The album part of a library cover link, or "" for any other picture (Deezer's, an artist's photo...). */
export function coverName(src: string): string {
  return LINK.exec(src)?.[1] ?? "";
}

/** A library cover link past (or about to pass) its expiry. */
export function coverExpired(src: string, now = Date.now()): boolean {
  const m = LINK.exec(src);
  if (!m) return false;
  const exp = Number(new URLSearchParams(m[2]).get("exp"));
  return !exp || exp * 1000 - MARGIN_MS <= now;
}

/** A freshly signed link for a library cover (shared while it stays fresh); rejects when it can't be had. */
export function resignCover(src: string, force = false): Promise<string> {
  const name = coverName(src);
  if (!name) return Promise.reject(new Error("not a library cover"));
  const known = fresh.get(name);
  if (known && !force) return known.then((u) => (coverExpired(u) ? resignCover(src, true) : u));
  const p = get<{ cover_url: string }>(`/api/library/cover-link/${name}`).then((r) => r.cover_url);
  fresh.set(name, p);
  p.catch(() => { if (fresh.get(name) === p) fresh.delete(name); });
  return p;
}

/** ``src``, or a freshly signed one when it is an expired library cover link: undefined while that is fetched, "" when it can't be. */
export function useFreshCover(src?: string): string | undefined {
  const stale = !!src && coverExpired(src);
  const [got, setGot] = useState<{ from: string; to: string } | null>(null);
  useEffect(() => {
    if (!src || !stale) return;
    let live = true;
    resignCover(src).then((to) => live && setGot({ from: src, to }), () => live && setGot({ from: src, to: "" }));
    return () => { live = false; };
  }, [src, stale]);
  if (!stale) return src;
  return got?.from === src ? got.to : undefined;
}

/** For tests: forget the links signed so far. */
export function forgetCovers() { fresh.clear(); }
