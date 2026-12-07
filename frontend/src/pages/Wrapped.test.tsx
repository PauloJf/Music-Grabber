import { fireEvent, screen, waitFor } from "@testing-library/react";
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
};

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
});
