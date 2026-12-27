import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { ACTIVITY, STATUS, mockApi, renderApp, track } from "../test-utils";

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });
const me = { user: { id: 1, username: "paulo", role: "admin", prefs: {} }, via: "session" };
const base = { "GET /api/status": STATUS, "GET /api/activity": ACTIVITY, "GET /api/me": me };

const ARTISTS = [
  { key: "dua lipa", name: "Dua Lipa", tracks: 6, albums: 3, image_url: "https://cdn/dua.jpg" },
  { key: "exito", name: "Éxito", tracks: 2, albums: 1, image_url: "" },
];
const alb = (over: object = {}) => ({ artist_key: "dua lipa", album_key: "future nostalgia", artist: "Dua Lipa", title: "Future Nostalgia", year: 2020, tracks: 3,
  cover_url: "https://cdn/fn.jpg", dz_album_id: "55", dz_artist_id: "7", ...over });

describe("library browser", () => {
  it("has its tabs and lists artists with their counts, filtering on the server", async () => {
    const calls = mockApi({ ...base, "GET /api/library/artists": (c: { path: string }) => {
      const q = new URL(c.path, "http://x").searchParams.get("q");
      const list = q ? ARTISTS.filter((a) => a.name.toLowerCase().includes(q)) : ARTISTS;
      return { artists: list, total: list.length };
    } });
    renderApp(<App />, { route: "/library/artists" });
    await screen.findByText("Dua Lipa");
    const tabs = within(screen.getByRole("navigation", { name: "Library" }));
    expect(tabs.getAllByRole("link").map((l) => l.textContent)).toEqual(["Albums", "Artists", "Songs"]);
    expect(screen.getByText("3 albums, 6 songs")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Find an artist you have"), { target: { value: "exi" } });
    await waitFor(() => expect(calls.some((c) => c.path.includes("q=exi"))).toBe(true));
    await waitFor(() => expect(screen.queryByText("Dua Lipa")).toBeNull());
  });

  it("an artist page shows their albums, where they appear, and a way over to Deezer", async () => {
    mockApi({ ...base, "GET /api/library/artist": { key: "dua lipa", name: "Dua Lipa", tracks: 6, image_url: "", dz_artist_id: "7",
      albums: [alb(), alb({ title: "(no album)", album_key: "", tracks: 1, cover_url: "", dz_album_id: null, year: null })],
      appears_on: [alb({ artist: "Various Artists", title: "Now 100", tracks: 1, cover_url: "", dz_album_id: null })] } });
    renderApp(<App />, { route: "/library/artists/Dua%20Lipa" });
    await screen.findByRole("heading", { name: "Dua Lipa" });
    expect(screen.getByRole("link", { name: "Everything released" }).getAttribute("href")).toBe("/artist/7");
    expect(screen.getByRole("link", { name: /Future Nostalgia/ }).getAttribute("href")).toBe("/library/albums/Dua%20Lipa/Future%20Nostalgia");
    expect(screen.getByRole("link", { name: /Now 100/ }).getAttribute("href")).toBe("/library/albums/Various%20Artists/Now%20100");
    expect(screen.getByText("Appears on")).toBeTruthy();
    expect(screen.getByRole("link", { name: /Songs without an album/ }).getAttribute("href")).toBe("/library/albums/Dua%20Lipa/(no%20album)");
  });

  const OWN = [{ path: "a/1.mp3", title: "Levitating", artist: "Dua Lipa", track_no: 1, disc_no: 1, duration_ms: 203000 },
    { path: "a/9.mp3", title: "Levitating (feat. DaBaby)", artist: "Dua Lipa feat. DaBaby", track_no: 9, disc_no: 1, duration_ms: 200000 }];
  const CAT = { album: { dz_id: "55", title: "Future Nostalgia", artist: "Dua Lipa", artist_id: "7", cover_url: "", year: 2020, track_count: 2, kind: "album", explicit: false },
    tracks: [track(1, "Levitating", { kind: "library", play: { path: "a/1.mp3", title: "Levitating", artist: "Dua Lipa", album: "Future Nostalgia", duration_ms: 203000 } }), track(2, "Physical")] };

  it("an album page has the whole album: yours to play, the rest to download, and files the catalogue doesn't list", async () => {
    const calls = mockApi({ ...base, "GET /api/library/album": { ...alb(), discs: 1, tracks_list: OWN }, "GET /api/browse/album/55": CAT, "POST /api/browse/queue": { ok: true, queued: 1, item_ids: [5], results: [] } });
    renderApp(<App />, { route: "/library/albums/Dua%20Lipa/Future%20Nostalgia" });
    await screen.findByText("Physical");
    expect(screen.getByRole("link", { name: "Dua Lipa" }).getAttribute("href")).toBe("/library/artists/Dua%20Lipa");
    expect(screen.getByRole("heading", { name: "Also in your folder" })).toBeTruthy();
    expect(screen.getByText("Dua Lipa feat. DaBaby")).toBeTruthy();        // only shown when it differs from the album artist
    expect(screen.getAllByText("Levitating")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Download 1 missing" }));
    await waitFor(() => expect((calls.find((c) => c.path === "/api/browse/queue")?.body as { tracks: { title: string }[] }).tracks.map((t) => t.title)).toEqual(["Physical"]));
  });

  it("looks the album up when it isn't known yet, and says so when it can't be found", async () => {
    const calls = mockApi({ ...base, "GET /api/library/album": { ...alb({ dz_album_id: null }), discs: 1, tracks_list: OWN }, "GET /api/library/album/catalogue": { dz_album_id: null } });
    renderApp(<App />, { route: "/library/albums/Dua%20Lipa/Future%20Nostalgia" });
    await screen.findByText(/couldn't be found in the catalogue/);
    expect(screen.getByText("Levitating")).toBeTruthy();
    expect(calls.some((c) => c.path === "/api/library/album/catalogue?artist=Dua%20Lipa&album=Future%20Nostalgia")).toBe(true);
    expect(screen.queryByRole("button", { name: /^download/i })).toBeNull();
  });

  it("the albums list fetches a big library a page at a time, in the order picked", async () => {
    const many = Array.from({ length: 450 }, (_, i) => alb({ album_key: `a${i}`, title: `Album ${String(i).padStart(3, "0")}`, cover_url: "" }));
    const calls = mockApi({ ...base, "GET /api/library/albums": (c: { path: string }) => {
      const p = new URL(c.path, "http://x").searchParams, from = Number(p.get("offset"));
      const list = p.get("sort") === "newest" ? [...many].reverse() : many;
      return { albums: list.slice(from, from + Number(p.get("limit"))), total: 450, offset: from };
    } });
    renderApp(<App />, { route: "/library/albums" });
    await screen.findByText("Album 000");
    expect(screen.getByText("450 albums")).toBeTruthy();
    expect(screen.queryByText("Album 250")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show 200 more" }));
    await screen.findByText("Album 250");
    expect(calls.filter((c) => c.path.startsWith("/api/library/albums")).map((c) => c.path)).toEqual([
      "/api/library/albums?limit=200&offset=0&sort=title", "/api/library/albums?limit=200&offset=200&sort=title"]);
    fireEvent.change(screen.getByLabelText("Sort albums"), { target: { value: "newest" } });
    await screen.findByText("Album 449");
    expect(screen.getByText("450 albums")).toBeTruthy();
  });

  it("says so when the index is empty or a page is gone", async () => {
    mockApi({ ...base, "GET /api/library/artists": { artists: [], total: 0 }, "GET /api/library/artist": { status: 404, body: { error: "not_found", message: "artist not found" } } });
    renderApp(<App />, { route: "/library/artists" });
    await screen.findByText("Your library is empty");
    renderApp(<App />, { route: "/library/artists/Nobody" });
    await screen.findByText("Artist not found");
  });
});
