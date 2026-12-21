import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// Node 25+ ships its own Web Storage global, and without --localstorage-file its `localStorage` is unusable,
// which hides jsdom's. Swap in an in-memory Storage when that happens (CI's Node 22 never hits this).
function memoryStorage(): Storage {
  const m = new Map<string, string>();
  return {
    get length() { return m.size; },
    clear: () => m.clear(),
    getItem: (k) => (m.has(k) ? m.get(k)! : null),
    key: (i) => [...m.keys()][i] ?? null,
    removeItem: (k) => { m.delete(k); },
    setItem: (k, v) => { m.set(k, String(v)); },
  };
}
for (const name of ["localStorage", "sessionStorage"] as const) {
  let ok = false;
  try { ok = typeof globalThis[name]?.getItem === "function"; } catch { /* a throwing getter counts as unusable */ }
  if (!ok) {
    const store = memoryStorage();
    Object.defineProperty(globalThis, name, { value: store, configurable: true, writable: true });
    if (typeof window !== "undefined") Object.defineProperty(window, name, { value: store, configurable: true, writable: true });
  }
}

// jsdom can't scroll and says so on every call; the layout scrolls to the top of each new page.
if (typeof window !== "undefined") window.scrollTo = () => {};

afterEach(() => {
  cleanup();
  sessionStorage.clear();
  localStorage.removeItem("mg.token");      // a signed-in token outlives the tab now: not the test
});
