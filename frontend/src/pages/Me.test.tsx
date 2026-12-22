import { fireEvent, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { ACTIVITY, STATUS, mockApi, renderApp } from "../test-utils";
import { weekName } from "./Me";

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });
const base = { "GET /api/status": STATUS, "GET /api/activity": ACTIVITY,
  "GET /api/me": { user: { id: 1, username: "paulo", role: "user", prefs: { listenbrainz_user: "lb" } }, via: "session" },
  "GET /api/wrapped": { listenbrainz_user: "lb", years: [2025], current_year: 2026, current_open: false, current_opens: "2026-12-01" } };
const line = (start: string, end: string, minutes: number) => ({ start, end, minutes, plays: 9, top_artist: "Bicep" });
const list = (over = {}) => ({ listenbrainz_user: "lb", state: "ready", current: "2026-11-16", reading: false, fetched: 0, error: "",
  updated_at: new Date().toISOString(), weeks: [line("2026-11-16", "2026-11-22", 120), line("2026-11-09", "2026-11-15", 240)], ...over });
const week = { start: "2026-11-16", end: "2026-11-22", in_progress: true, state: "ready", error: "", previous: { plays: 20, minutes: 80 },
  stats: { year: 2026, total_listens: 30, minutes: 120, tracks: 12, artists: 5, weekdays: [5, 20, 5, 0, 0, 0, 0], peak_weekday: "Tuesday", peak_hour: 21, daypart: "evening",
    top_artists: [{ name: "Bicep", plays: 10, minutes: 50, image_url: "", dz_id: "" }], top_albums: [], grabber: { filed: 0, plays: 0, tracks: 0 } },
  tracks: [{ rank: 1, title: "Glue", artist: "Bicep", plays: 6, cover_url: "", play: null }],
  new: { count: 1, since: "2025-01-01", top: [{ name: "Dauwd", plays: 2 }] } };

describe("Me", () => {
  it("shows this week against the last one, and the weeks before it", async () => {
    mockApi({ ...base, "GET /api/weeks": list(), "GET /api/weeks/2026-11-16": week });
    renderApp(<App />, { route: "/me" });
    expect(await screen.findByText(/50% more/)).toBeTruthy();
    expect(screen.getByText(/by this point last week/)).toBeTruthy();
    expect(screen.getByText(/you hadn't played before.*1 January 2025: Dauwd/)).toBeTruthy();
    expect(screen.getByRole("link", { name: "Find Glue" })).toBeTruthy();
    const before = within(screen.getByRole("region", { name: "Previous weeks" })).getAllByRole("link");
    expect(before.map((a) => a.getAttribute("href"))).toEqual(["/me/2026-11-09"]);
    expect(screen.getByRole("link", { name: "Earlier week" }).getAttribute("href")).toBe("/me/2026-11-09");
    expect(screen.getByRole("link", { name: /Look back at your 2025/ }).getAttribute("href")).toBe("/wrapped/2025");
    expect(screen.getByRole("link", { name: "Me" }).getAttribute("href")).toBe("/me");
    expect(screen.getByRole("link", { name: "Account settings" }).getAttribute("href")).toBe("/account");
  });

  it("reports a failed read, with a way to try again", async () => {
    const calls = mockApi({ ...base, "GET /api/weeks": { status: 202, body: list({ state: "error", error: "cannot reach ListenBrainz", weeks: [] }) },
      "POST /api/weeks/refresh": { status: 202, body: list({ state: "fetching", reading: true, weeks: [] }) } });
    renderApp(<App />, { route: "/me" });
    await screen.findByText(/cannot reach ListenBrainz/);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Reading your plays from ListenBrainz…")).toBeTruthy();
    expect(calls.some((c) => c.method === "POST")).toBe(true);
  });

  it("removes the photo", async () => {
    const me = base["GET /api/me"];
    const calls = mockApi({ ...base, "GET /api/me": { ...me, user: { ...me.user, avatar: "data:image/jpeg;base64,/9j/" } }, "GET /api/weeks": list(), "GET /api/weeks/2026-11-16": week,
      "PUT /api/me/avatar": { ok: true, avatar: "" } });
    renderApp(<App />, { route: "/me" });
    fireEvent.click(await screen.findByRole("button", { name: "Remove photo" }));
    await screen.findByText("Photo removed");
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ image: "" });
  });

  it("names weeks", () => {
    expect(weekName("2026-12-14", "2026-12-20", 2026)).toBe("14 to 20 December");
    expect(weekName("2025-12-29", "2026-01-04", 2026)).toBe("29 December to 4 January");
    expect(weekName("2025-06-02", "2025-06-08", 2026)).toBe("2 to 8 June 2025");
  });
});
