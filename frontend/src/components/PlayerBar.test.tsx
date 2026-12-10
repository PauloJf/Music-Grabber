import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { scrobbleAt, shuffled } from "../lib/music";
import { activeLine, clock } from "./NowPlaying";
import { ACTIVITY, STATUS, mockApi, renderApp, type Call } from "../test-utils";

/** A stand-in <audio>: records what it was asked to play and lets a test fire its events. */
class FakeAudio extends EventTarget {
  static made: FakeAudio[] = [];
  src = ""; currentTime = 0; duration = 200; paused = true;
  constructor() { super(); FakeAudio.made.push(this); }
  play = vi.fn(async () => { this.paused = false; this.dispatchEvent(new Event("playing")); });
  pause = vi.fn(() => { this.paused = true; this.dispatchEvent(new Event("pause")); });
  fire(ev: string) { act(() => { this.dispatchEvent(new Event(ev)); }); }
}
const audio = () => FakeAudio.made[0];

const me = { user: { id: 1, username: "paulo", role: "admin", prefs: {} }, via: "session" };
const ON = { ...STATUS, player: { enabled: true, server: "navidrome" } };
const PATHS = ["Dua Lipa/FN/01 - Future Nostalgia.mp3", "Dua Lipa/FN/02 - Don't Start Now.mp3", "Dua Lipa/FN/03 - Cool.mp3"];
const ALBUM = {
  artist_key: "dua lipa", album_key: "future nostalgia", artist: "Dua Lipa", title: "Future Nostalgia", year: 2020, tracks: 3,
  cover_url: "/api/library/cover/x?exp=1&sig=s", dz_album_id: null, dz_artist_id: null, discs: 1,
  tracks_list: PATHS.map((path, i) => ({ path, title: ["Future Nostalgia", "Don't Start Now", "Cool"][i], artist: "Dua Lipa", track_no: i + 1, disc_no: 1, duration_ms: 200000 })),
};
const streamUrl = (c: Call) => ({ url: `/api/player/stream/id-${PATHS.indexOf((c.body as { path: string }).path)}?exp=1&sig=s` });
const routes = (over: object = {}) => ({
  "GET /api/status": ON, "GET /api/activity": ACTIVITY, "GET /api/me": me, "GET /api/library/album": ALBUM,
  "POST /api/player/stream": streamUrl, "POST /api/player/scrobble": { ok: true }, ...over,
});
const openAlbum = async (over: object = {}) => {
  const calls = mockApi(routes(over));
  renderApp(<App />, { route: "/library/albums/Dua%20Lipa/Future%20Nostalgia" });
  await screen.findByRole("heading", { name: "Future Nostalgia" });
  return calls;
};
const bar = () => within(screen.getByRole("region", { name: "Player" }));
const posted = (calls: Call[], path: string) => calls.filter((c) => c.method === "POST" && c.path === path).map((c) => c.body);

beforeEach(() => { FakeAudio.made = []; vi.stubGlobal("Audio", FakeAudio); });
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe("library player", () => {
  it("offers nothing to play while no Subsonic server is configured", async () => {
    mockApi({ ...routes(), "GET /api/status": STATUS });
    renderApp(<App />, { route: "/library/albums/Dua%20Lipa/Future%20Nostalgia" });
    await screen.findByRole("heading", { name: "Future Nostalgia" });
    expect(screen.queryByRole("button", { name: "Play album Future Nostalgia" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Shuffle all" })).toBeNull();
    expect(FakeAudio.made).toHaveLength(0);
  });

  it("plays an album through a signed stream link and says so in Navidrome", async () => {
    const calls = await openAlbum();
    fireEvent.click(await screen.findByRole("button", { name: "Play album Future Nostalgia" }));
    await waitFor(() => expect(audio()?.src).toBe("/api/player/stream/id-0?exp=1&sig=s"));
    expect(posted(calls, "/api/player/stream")).toEqual([{ path: PATHS[0] }]);
    expect(bar().getByText("Future Nostalgia")).toBeTruthy();
    expect(bar().getByRole("button", { name: "Pause" })).toBeTruthy();
    await waitFor(() => expect(posted(calls, "/api/player/scrobble")).toEqual([{ path: PATHS[0], submission: false }]));
    audio().currentTime = 101;                                                     // past half of 200 s
    audio().fire("timeupdate");
    audio().fire("timeupdate");
    await waitFor(() => expect(posted(calls, "/api/player/scrobble")).toContainEqual({ path: PATHS[0], submission: true }));
    expect(posted(calls, "/api/player/scrobble").filter((b) => (b as { submission: boolean }).submission)).toHaveLength(1);
    audio().fire("ended");                                                          // on to the next track
    await waitFor(() => expect(audio().src).toBe("/api/player/stream/id-1?exp=1&sig=s"));
  });

  it("starts from the tapped track, queues more, and edits the queue without restarting", async () => {
    const calls = await openAlbum();
    fireEvent.click(await screen.findByRole("button", { name: "Play Don't Start Now" }));
    await waitFor(() => expect(audio()?.src).toContain("id-1"));
    fireEvent.click(screen.getByRole("button", { name: "Add Future Nostalgia to the queue" }));         // the track's own button
    fireEvent.click(bar().getByRole("button", { name: "Queue" }));
    const sheet = within(screen.getByRole("dialog", { name: "Play queue" }));
    expect(sheet.getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      expect.stringContaining("Future Nostalgia"), expect.stringContaining("Don't Start Now"), expect.stringContaining("Cool"), expect.stringContaining("Future Nostalgia")]);
    fireEvent.click(sheet.getAllByRole("button", { name: "Remove Future Nostalgia from the queue" })[0]);
    expect(sheet.getAllByRole("listitem")).toHaveLength(3);
    expect(posted(calls, "/api/player/stream")).toHaveLength(1);                   // still the same track, not restarted
    fireEvent.click(sheet.getByRole("button", { name: "Play Cool" }));
    await waitFor(() => expect(audio().src).toContain("id-2"));
    fireEvent.click(sheet.getByRole("button", { name: "Clear" }));
    await waitFor(() => expect(screen.queryByRole("region", { name: "Player" })).toBeNull());
  });

  it("skips a track the server doesn't have and tells you", async () => {
    await openAlbum({ "POST /api/player/stream": (c: Call) => (c.body as { path: string }).path === PATHS[0]
      ? { status: 404, body: { error: "not_on_server", message: "no song" } } : streamUrl(c) });
    fireEvent.click(await screen.findByRole("button", { name: "Play album Future Nostalgia" }));
    expect(await screen.findByText("“Future Nostalgia” isn't in Navidrome yet")).toBeTruthy();
    await waitFor(() => expect(audio()?.src).toContain("id-1"));
  });

  it("pauses when a preview starts", async () => {
    await openAlbum();
    fireEvent.click(await screen.findByRole("button", { name: "Play album Future Nostalgia" }));
    await waitFor(() => expect(audio()?.paused).toBe(false));
    act(() => { window.dispatchEvent(new CustomEvent("mg:audio", { detail: "preview" })); });
    expect(audio().paused).toBe(true);
    expect(bar().getByRole("button", { name: "Play" })).toBeTruthy();
  });

  it("shuffles the whole library from the Library tabs", async () => {
    const calls = mockApi({ ...routes(), "GET /api/library/artists": { artists: [], total: 0 },
      "GET /api/player/random": { tracks: [{ path: PATHS[2], title: "Cool", artist: "Dua Lipa", album: "FN", duration_ms: 1 }] } });
    renderApp(<App />, { route: "/library/artists" });
    fireEvent.click(await screen.findByRole("button", { name: "Shuffle all" }));
    await waitFor(() => expect(audio()?.src).toContain("id-2"));
    expect(calls.some((c) => c.path === "/api/player/random?n=100")).toBe(true);
    expect(bar().getByRole("button", { name: "Shuffle" }).getAttribute("aria-pressed")).toBe("true");
  });
});

const DETAILS = {
  path: PATHS[0], title: "Future Nostalgia", artist: "Dua Lipa", album: "Future Nostalgia", album_artist: "Dua Lipa", duration_ms: 200000,
  year: 2020, track_no: 1, disc_no: 1, artists: ["Dua Lipa", "Guest Star"],
  lyrics: { synced: true, source: "server", lines: [{ t: 1, text: "first line" }, { t: 5, text: "second line" }, { t: 9, text: "third line" }] },
};

describe("full-screen player", () => {
  const openFull = async (details: object = DETAILS) => {
    const calls = await openAlbum({ "GET /api/player/track": details });
    fireEvent.click(await screen.findByRole("button", { name: "Play album Future Nostalgia" }));
    await waitFor(() => expect(audio()?.paused).toBe(false));
    fireEvent.click(bar().getByRole("button", { name: "Open the full-screen player" }));
    return { calls, np: within(await screen.findByRole("dialog", { name: "Now playing" })) };
  };

  it("shows the cover, every artist, the album and synced lyrics that follow the song", async () => {
    const { calls, np } = await openFull();
    expect(calls.some((c) => c.path === `/api/player/track?path=${encodeURIComponent(PATHS[0])}`)).toBe(true);
    expect(np.getByRole("heading", { name: "Future Nostalgia" })).toBeTruthy();
    expect((await np.findByRole("link", { name: "Guest Star" })).getAttribute("href")).toBe("/library/artists/Guest%20Star");
    expect(np.getByText("2020")).toBeTruthy();
    await np.findByRole("button", { name: "second line" });
    act(() => { audio().currentTime = 6; });
    audio().fire("timeupdate");
    expect(np.getByRole("button", { name: "second line" }).getAttribute("aria-current")).toBe("true");
    fireEvent.click(np.getByRole("button", { name: "third line" }));
    expect(audio().currentTime).toBe(9);
  });

  it("says when there are no lyrics, lists what plays next, and closes with Escape", async () => {
    const { np } = await openFull({ ...DETAILS, lyrics: null });
    expect(await np.findByText("No lyrics for this track.")).toBeTruthy();
    fireEvent.click(np.getByRole("tab", { name: "Up next (2)" }));
    fireEvent.click(np.getByRole("button", { name: "Play Cool" }));
    await waitFor(() => expect(audio().src).toContain("id-2"));
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Now playing" })).toBeNull();
  });

  it("switches between the cover and the lyrics or the queue on a phone", async () => {
    const { np } = await openFull();
    const dialog = screen.getByRole("dialog", { name: "Now playing" });
    expect(dialog.className).toContain("np-v-art");
    const lyrics = np.getByRole("button", { name: "Lyrics" });
    fireEvent.click(lyrics);
    expect(dialog.className).toContain("np-v-lyrics");
    expect(lyrics.getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(np.getByRole("button", { name: "Up next" }));
    expect(dialog.className).toContain("np-v-next");
    expect(np.getByRole("button", { name: "Play Don't Start Now" })).toBeTruthy();
    fireEvent.click(np.getByRole("button", { name: "Show the cover" }));
    expect(dialog.className).toContain("np-v-art");
    fireEvent.click(lyrics);
    fireEvent.click(lyrics);
    expect(dialog.className).toContain("np-v-art");
  });

  it("slides away before it closes when motion is allowed, and at once when it isn't", async () => {
    vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {} }));
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const { np } = await openFull();
      fireEvent.click(np.getByRole("button", { name: "Close the full-screen player" }));
      expect(screen.getByRole("dialog", { name: "Now playing" }).className).toContain("leaving");
      act(() => { vi.advanceTimersByTime(250); });
      expect(screen.queryByRole("dialog", { name: "Now playing" })).toBeNull();
    } finally { vi.useRealTimers(); }
  });

  it("marks the playing track in the queue with bars that rest while paused", async () => {
    await openAlbum();
    fireEvent.click(await screen.findByRole("button", { name: "Play album Future Nostalgia" }));
    await waitFor(() => expect(audio()?.paused).toBe(false));
    fireEvent.click(bar().getByRole("button", { name: "Queue" }));
    const now = screen.getByRole("dialog", { name: "Play queue" }).querySelector(".qitem.now .eq")!;
    expect(now.classList.contains("on")).toBe(true);
    act(() => { audio().pause(); });
    expect(now.classList.contains("on")).toBe(false);
  });

  it("closes when you follow an artist link", async () => {
    const { np } = await openFull();
    await np.findByRole("link", { name: "Guest Star" });
    mockApi({ ...routes(), "GET /api/player/track": DETAILS, "GET /api/library/artist": { name: "Dua Lipa", albums: [], appears_on: [], tracks: 0 } });
    fireEvent.click(np.getByRole("link", { name: "Dua Lipa" }));
    expect(screen.queryByRole("dialog", { name: "Now playing" })).toBeNull();
  });
});

describe("player helpers", () => {
  it("shuffles without losing or adding tracks", () => {
    const xs = [1, 2, 3, 4, 5];
    expect([...shuffled(xs)].sort()).toEqual(xs);
    expect(shuffled(xs, () => 0)).toEqual([2, 3, 4, 5, 1]);
  });
  it("finds the lyric line being sung and formats times", () => {
    const lines = [{ t: 1, text: "a" }, { t: 5, text: "b" }];
    expect(activeLine(lines, 0)).toBe(-1);
    expect(activeLine(lines, 4.8)).toBe(1);
    expect(activeLine(lines, 99)).toBe(1);
    expect(clock(0)).toBe("0:00");
    expect(clock(125.7)).toBe("2:05");
  });
  it("counts a play at half the track, at most four minutes", () => {
    expect(scrobbleAt(200)).toBe(100);
    expect(scrobbleAt(1200)).toBe(240);
    expect(scrobbleAt(0)).toBe(0);
  });
});
