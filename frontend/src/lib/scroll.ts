import { useEffect, useLayoutEffect, useRef } from "react";
import { useLocation, useNavigationType } from "react-router-dom";

// Where each page was scrolled to, per step of the browser history: going Back lands where you left it, opening a
// new page starts at its top. Kept for this tab only (and across a reload) in sessionStorage.

const SAVED = "mg.scroll";
const KEEP = 60;
const WAIT_MS = 3000;                                    // how long to wait for a page's content to be tall enough

function load(): Map<string, number> {
  try {
    const raw = JSON.parse(sessionStorage.getItem(SAVED) ?? "[]") as [string, number][];
    return new Map(Array.isArray(raw) ? raw.filter((e) => typeof e[0] === "string" && Number.isFinite(e[1])) : []);
  } catch { return new Map(); }
}
function store(spots: Map<string, number>) {
  try { sessionStorage.setItem(SAVED, JSON.stringify([...spots].slice(-KEEP))); } catch { /* storage blocked: just not kept */ }
}
const scrollTop = (y: number) => { try { window.scrollTo(0, y); } catch { /* not supported here */ } };

export function useScrollMemory() {
  const loc = useLocation();
  const how = useNavigationType();
  const spots = useRef<Map<string, number> | null>(null);
  spots.current ??= load();
  const last = useRef({ key: loc.key, path: loc.pathname });

  useEffect(() => {
    if ("scrollRestoration" in window.history) window.history.scrollRestoration = "manual";
  }, []);

  // Remember the spot while the page is scrolled (not on leaving: by then the next page may already have shortened it).
  useEffect(() => {
    const key = loc.key;
    let frame = 0;
    const save = () => { const s = spots.current!; s.delete(key); s.set(key, window.scrollY); };
    const onScroll = () => { cancelAnimationFrame(frame); frame = requestAnimationFrame(save); };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => { cancelAnimationFrame(frame); window.removeEventListener("scroll", onScroll); store(spots.current!); };
  }, [loc.key]);

  useLayoutEffect(() => {
    const before = last.current;
    last.current = { key: loc.key, path: loc.pathname };
    if (before.key === loc.key) return;
    const s = spots.current!;
    if (how === "REPLACE" && before.path === loc.pathname) {          // same page, new address (a tab): same spot
      const y = s.get(before.key);
      if (y !== undefined) s.set(loc.key, y);
      return;
    }
    if (how !== "POP") { if (before.path !== loc.pathname) scrollTop(0); return; }
    const want = s.get(loc.key) ?? 0;
    // The page may still be loading: keep trying until it is tall enough, the time runs out, or you scroll yourself.
    const until = Date.now() + WAIT_MS;
    let frame = 0;
    const stop = () => { cancelAnimationFrame(frame); for (const e of ["wheel", "touchstart", "keydown", "pointerdown"]) window.removeEventListener(e, stop); };
    const tryNow = () => {
      scrollTop(want);
      if (Math.abs(window.scrollY - want) <= 2 || Date.now() > until) stop();
      else frame = requestAnimationFrame(tryNow);
    };
    for (const e of ["wheel", "touchstart", "keydown", "pointerdown"]) window.addEventListener(e, stop, { passive: true });
    tryNow();
    return stop;
  }, [loc.key, loc.pathname, how]);
}
