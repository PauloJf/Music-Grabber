import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { ACTIVITY, STATUS, mockApi, renderApp } from "../test-utils";

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });
const me = (lb?: string) => ({ user: { id: 1, username: "paulo", role: "user", prefs: lb ? { listenbrainz_user: lb } : {} }, via: "session" });
const base = { "GET /api/status": STATUS, "GET /api/activity": ACTIVITY };
const years = (over = {}) => ({ listenbrainz_user: "paulo_lb", years: [2026, 2025], current_year: 2026, current_open: true, current_opens: "2026-12-01", ...over });
const wrapped = {
  year: 2026, total_listens: 812, minutes: 2950, minutes_estimated: false, tracks: 300, artists: 120, albums: 90, days_listened: 101,
  first_day: "2026-08-15", last_day: "2026-12-06",
  top_artists: [{ name: "Dua Lipa", plays: 80, minutes: 260, image_url: "", dz_id: "9" }, { name: "Prince", plays: 40, minutes: 150, image_url: "", dz_id: "" }],
  top_tracks: [{ title: "Houdini", artist: "Dua Lipa", plays: 30, cover_url: "", grabbed: true }],
  top_albums: [{ title: "Radical Optimism", artist: "Dua Lipa", plays: 60, cover_url: "" }],
  months: [0, 0, 0, 0, 0, 0, 0, 120, 200, 210, 180, 102], weekdays: [1, 2, 3, 4, 5, 6, 7], hours: Array.from({ length: 24 }, (_, h) => (h === 21 ? 50 : 1)),
  peak_weekday: "Friday", peak_hour: 21, daypart: "evening", busiest_day: { date: "2026-10-03", plays: 44 },
  streak: { days: 12, start: "2026-09-01", end: "2026-09-12" }, on_repeat: { title: "Houdini", artist: "Dua Lipa", plays: 9, date: "2026-09-05" },
  first_listen: { title: "Levitating", artist: "Dua Lipa", at: "2026-08-15T09:00:00+01:00" },
  grabber: { filed: 140, plays: 210, tracks: 60, top_tracks: 1 },
  social: { fan: { name: "Dua Lipa", mbid: "m1", rank: 3, listeners: 5000, plays: 80, share: 0.01, range: "this_year" }, fans: [], range: "this_year",
    similar_users: [{ user_name: "twin_lb", similarity: 0.82 }], household: [{ account: "ana", similarity: 0.64, shared: ["Prince"], shared_count: 4 }] },
};
const media = { state: "ready", tracks: [{ title: "Houdini", artist: "Dua Lipa", preview_url: "https://cdnt-preview.dzcdn.net/x.mp3", cover_url: "", dz_id: "1" }], artists: [] };

describe("Wrapped", () => {
  it("asks for the ListenBrainz name and saves it on the account", async () => {
    const calls = mockApi({ ...base, "GET /api/me": me(), "GET /api/wrapped": years({ listenbrainz_user: "", years: [] }), "PATCH /api/me/prefs": { ok: true, prefs: {} } });
    renderApp(<App />, { route: "/wrapped" });
    const input = await screen.findByLabelText("ListenBrainz user name");
    fireEvent.change(input, { target: { value: "paulo_lb" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ listenbrainz_user: "paulo_lb" }));
  });

  it("shows the year's story and the other years", async () => {
    mockApi({ ...base, "GET /api/me": me("paulo_lb"), "GET /api/wrapped": years(),
      "GET /api/wrapped/2026": { status: 200, body: { year: 2026, listenbrainz_user: "paulo_lb", state: "ready", error: "", refreshing: false, updated_at: new Date().toISOString(), final: false, wrapped } } });
    renderApp(<App />, { route: "/wrapped" });
    await screen.findByText("2,950");
    expect(screen.getByRole("heading", { name: "Dua Lipa" })).toBeTruthy();
    expect(screen.getByText(/Counting from 15 August/)).toBeTruthy();
    expect(screen.getByText("grabbed")).toBeTruthy();
    expect(screen.getByText(/an evening listener/)).toBeTruthy();
    expect(screen.getByRole("link", { name: "2025" }).getAttribute("href")).toBe("/wrapped/2025");
    expect(screen.getAllByRole("link", { name: "Wrapped" }).length).toBe(2);         // the December tab
  });

  it("says it is still reading, and when this year opens", async () => {
    mockApi({ ...base, "GET /api/me": me("paulo_lb"), "GET /api/wrapped": years({ years: [2025], current_open: false }),
      "GET /api/wrapped/2025": { status: 202, body: { year: 2025, listenbrainz_user: "paulo_lb", state: "fetching", fetched: 3000, error: "" } } });
    renderApp(<App />, { route: "/wrapped" });
    await screen.findByText("Reading 2025 from ListenBrainz…");
    expect(screen.getByText(/3,000 plays so far/)).toBeTruthy();
    expect(screen.getByText("Your 2026 Wrapped opens on 1 December.")).toBeTruthy();
    expect(screen.queryAllByRole("link", { name: "Wrapped" })).toHaveLength(0);        // no tab before December
  });

  it("plays the story: intro, cards that advance on a tap, the fan and taste twin cards, and closes", async () => {
    const play = vi.fn().mockResolvedValue(undefined);
    vi.spyOn(HTMLMediaElement.prototype, "play").mockImplementation(play);
    vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => undefined);
    mockApi({ ...base, "GET /api/me": me("paulo_lb"), "GET /api/wrapped": years(), "GET /api/wrapped/2026/media": media,
      "GET /api/wrapped/2026": { status: 200, body: { year: 2026, listenbrainz_user: "paulo_lb", state: "ready", error: "", refreshing: false, updated_at: "", final: false, wrapped } } });
    renderApp(<App />, { route: "/wrapped/2026" });
    expect(await screen.findByText(/You were/)).toBeTruthy();                         // the fan card on the page too
    fireEvent.click(screen.getByRole("button", { name: /Play your 2026/ }));
    const dialog = await screen.findByRole("dialog", { name: "Your 2026 Wrapped" });
    fireEvent.click(await screen.findByRole("button", { name: "Play my 2026" }));
    expect(play).toHaveBeenCalled();                                                   // sound starts inside the tap
    await screen.findByText("You listened for");
    const tap = () => { fireEvent.pointerDown(dialog, { clientX: 300, clientY: 300 }); fireEvent.pointerUp(dialog, { clientX: 300, clientY: 300 }); };
    const seen: string[] = [];
    for (let k = 0; k < 14; k++) { seen.push(dialog.querySelector(".st-kicker")?.textContent ?? ""); tap(); }
    expect(seen).toContain("Biggest fan");
    expect(seen).toContain("Your taste twin");
    expect(seen).toContain("My 2026 in music");
    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("shows the extra cards: sonic age, genres, languages, places, discoveries, sessions and a soulmate song", async () => {
    const more = {
      enriching: false,
      sessions: { longest_minutes: 190, longest_plays: 48, longest_date: "2026-10-03", night_share: 0.08, weekend_share: 0.31 },
      discoveries: { new_artists: 42, share: 0.35, regulars: 7, top: [{ name: "Chappell Roan", plays: 25 }] },
      genres: { count: 23, top: [{ name: "pop", share: 0.4 }, { name: "funk", share: 0.2 }], effective: 6.1, type: "curious", coverage: 0.8 },
      sonic: { age: 27, median_year: 2017, decades: [{ name: "2010s", plays: 300, share: 0.5 }], oldest: 1971, coverage: 0.9 },
      places: { count: 9, top: [{ name: "United Kingdom", plays: 200, share: 0.45 }, { name: "United States", plays: 150, share: 0.3 }], coverage: 0.7 },
      languages: { count: 3, top: [{ code: "eng", name: "English", share: 0.8 }, { code: "por", name: "Portuguese", share: 0.1 }], instrumental_share: 0.06, coverage: 0.5 },
      soulmate: { user_name: "twin_lb", similarity: 0.82, title: "Pink Pony Club", artist: "Chappell Roan", plays: 31, recording_mbid: "r1" },
    };
    mockApi({ ...base, "GET /api/me": me("paulo_lb"), "GET /api/wrapped": years(),
      "GET /api/wrapped/2026": { status: 200, body: { year: 2026, listenbrainz_user: "paulo_lb", state: "ready", error: "", refreshing: false, updated_at: new Date().toISOString(), final: false, wrapped: { ...wrapped, more } } } });
    renderApp(<App />, { route: "/wrapped" });
    await screen.findByText("Sonic age");
    expect(screen.getByText("27")).toBeTruthy();
    expect(screen.getByText("Curious")).toBeTruthy();
    expect(screen.getByText(/and 6% with no words at all/)).toBeTruthy();
    expect(screen.getByRole("heading", { name: "United Kingdom" })).toBeTruthy();
    expect(screen.getByText("Chappell Roan", { exact: false, selector: "b" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Pink Pony Club" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Find it" }).getAttribute("href")).toBe("/discover?q=Chappell%20Roan%20Pink%20Pony%20Club");
    expect(screen.getByText("190")).toBeTruthy();
    expect(screen.getByText(/From the 50% of your plays/)).toBeTruthy();                  // languages cover half
  });

  it("says when the extra cards are still being looked up", async () => {
    const more = { enriching: true, sessions: null, discoveries: { pending: true, years_left: 2 }, genres: null, sonic: null, places: null, languages: null, soulmate: null };
    mockApi({ ...base, "GET /api/me": me("paulo_lb"), "GET /api/wrapped": years(),
      "GET /api/wrapped/2026": { status: 200, body: { year: 2026, listenbrainz_user: "paulo_lb", state: "ready", error: "", refreshing: false, updated_at: new Date().toISOString(), final: false, wrapped: { ...wrapped, more } } } });
    renderApp(<App />, { route: "/wrapped" });
    await screen.findByText(/Looking up genres, release years/);
    expect(screen.getByText(/\(2 to go\)/)).toBeTruthy();
  });

  it("refresh reads the year again", async () => {
    const ready = { year: 2025, listenbrainz_user: "paulo_lb", state: "ready", error: "", refreshing: false, updated_at: "", final: true, wrapped: { ...wrapped, year: 2025 } };
    const calls = mockApi({ ...base, "GET /api/me": me("paulo_lb"), "GET /api/wrapped": years(),
      "GET /api/wrapped/2025": { status: 200, body: ready }, "POST /api/wrapped/2025/refresh": { status: 200, body: { ...ready, refreshing: true } } });
    renderApp(<App />, { route: "/wrapped/2025" });
    await screen.findByText("2,950");
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path === "/api/wrapped/2025/refresh")).toBe(true));
    await screen.findByText("Updating from ListenBrainz…");
  });

  it("plays the year's top tracks from the library and lists the missing ones to find again", async () => {
    class FakeAudio extends EventTarget {
      static made: FakeAudio[] = [];
      src = ""; currentTime = 0; duration = 200; paused = true;
      constructor() { super(); FakeAudio.made.push(this); }
      play = vi.fn(async () => { this.paused = false; this.dispatchEvent(new Event("playing")); });
      pause = vi.fn(() => { this.paused = true; });
    }
    vi.stubGlobal("Audio", FakeAudio);
    const PATH = "Dua Lipa/RO/01 Houdini.flac";
    const top = { state: "ready", year: 2026, found: 1, missing: 1, tracks: [
      { rank: 1, title: "Houdini", artist: "Dua Lipa", plays: 30, cover_url: "", play: { path: PATH, title: "Houdini", artist: "Dua Lipa", album: "Radical Optimism", duration_ms: 185000 } },
      { rank: 2, title: "Purple Rain", artist: "Prince", plays: 12, cover_url: "", play: null }] };
    const calls = mockApi({ ...base, "GET /api/status": { ...STATUS, player: { enabled: true, server: "navidrome" } },
      "GET /api/me": me("paulo_lb"), "GET /api/wrapped": years(), "GET /api/wrapped/2026/top-tracks": top,
      "GET /api/wrapped/2026": { year: 2026, listenbrainz_user: "paulo_lb", state: "ready", error: "", refreshing: false, updated_at: new Date().toISOString(), final: false, wrapped },
      "POST /api/player/stream": { url: "/api/player/stream/id-1?exp=1&sig=s" }, "POST /api/player/scrobble": { ok: true } });
    renderApp(<App />, { route: "/wrapped" });
    await screen.findByText(/of your 2 most played 2026 tracks are in your library/);
    const missing = within(screen.getByRole("list", { name: "Missing from your library" }));
    expect(missing.getByText("Purple Rain")).toBeTruthy();
    expect(missing.getByRole("link", { name: "Find Purple Rain" }).getAttribute("href")).toBe("/discover?q=Prince%20Purple%20Rain");
    expect(calls.find((c) => c.path.startsWith("/api/wrapped/2026/top-tracks"))?.path).toBe("/api/wrapped/2026/top-tracks?n=50");
    fireEvent.click(screen.getByRole("button", { name: "Play your top 2 of 2026" }));
    await waitFor(() => expect(FakeAudio.made[0]?.src).toBe("/api/player/stream/id-1?exp=1&sig=s"));
    expect(calls.filter((c) => c.method === "POST" && c.path === "/api/player/stream").map((c) => c.body)).toEqual([{ path: PATH }]);
  });

  it("says playing needs Navidrome when no player is set up", async () => {
    mockApi({ ...base, "GET /api/me": me("paulo_lb"), "GET /api/wrapped": years(),
      "GET /api/wrapped/2026": { year: 2026, listenbrainz_user: "paulo_lb", state: "ready", error: "", refreshing: false, updated_at: new Date().toISOString(), final: false, wrapped },
      "GET /api/wrapped/2026/top-tracks": { state: "ready", year: 2026, found: 1, missing: 0, tracks: [
        { rank: 1, title: "Houdini", artist: "Dua Lipa", plays: 30, cover_url: "", play: { path: "x.flac", title: "Houdini", artist: "Dua Lipa", album: "", duration_ms: 1 } }] } });
    renderApp(<App />, { route: "/wrapped" });
    await screen.findByText(/All 1 of your most played 2026 tracks/);
    expect(screen.getByText(/needs a Navidrome server/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Play your top/ })).toBeNull();
  });
});
