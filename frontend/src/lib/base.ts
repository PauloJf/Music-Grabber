// The public path prefix when a reverse proxy serves the app below one (UI_BASE_PATH, e.g.
// "/grabber"). The server writes it into a meta tag; without one the app lives at the root.

function readBase(): string {
  if (typeof document === "undefined") return "";
  const raw = document.querySelector('meta[name="mg-base"]')?.getAttribute("content") ?? "";
  return /^(\/[A-Za-z0-9_-]+)+$/.test(raw) ? raw : "";
}

export const BASE = readBase();

/** Prefix a root-relative path of this app ("/api/…", "/queue") with the base path. */
export function withBase(path: string, base: string = BASE): string {
  return base && path.startsWith("/") && !path.startsWith("//") ? base + path : path;
}
