import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { resetSoundGraph } from "../lib/sound";
import { ACTIVITY, STATUS, mockApi, renderApp, type Call } from "../test-utils";

// The player's second round: streaming quality (a transcode, seeking it by a new link), bookmarks for long tracks,
// and the queue kept on the music server.

class FakeAudio extends EventTarget {
  static made: FakeAudio[] = [];
  src = ""; currentTime = 0; duration = 200; paused = true; volume = 1; preload = ""; error = null; ended = false;
  constructor() { super(); FakeAudio.made.push(this); }
  load = vi.fn();
  removeAttribute = vi.fn((name: string) => { if (name === "src") this.src = ""; });
  play = vi.fn(async () => { this.paused = false; this.dispatchEvent(new Event("playing")); });
  pause = vi.fn(() => { this.paused = true; this.dispatchEvent(new Event("pause")); });
  fire(ev: string) { act(() => { this.dispatchEvent(new Event(ev)); }); }
}
const audio = () => FakeAudio.made[0];

const me = { user: { id: 1, username: "paulo", role: "admin", prefs: {} }, via: "session" };
const ON = { ...STATUS, player: { enabled: true, server: "navidrome" } };
const PATHS = ["Mix/Live/01 - Long.mp3", "Mix/Live/02 - Short.mp3"];
const ALBUM = {
  artist_key: "mix", album_key: "live", artist: "Mix", title: "Live", year: 2020, tracks: 2, cover_url: "", dz_album_id: null, dz_artist_id: null, discs: 1,
  tracks_list: [{ path: PATHS[0], title: "Long", artist: "Mix", track_no: 1, disc_no: 1, duration_ms: 3_600_000 },
    { path: PATHS[1], title: "Short", artist: "Mix", track_no: 2, disc_no: 1, duration_ms: 200_000 }],
};
type Body = { path: string; bitrate?: number; offset?: number };
const linkOf = (over: (b: Body) => object = () => ({})) => (c: Call) => {
  const b = c.body as Body;
  const id = PATHS.indexOf(b.path);
  return { url: `/api/player/stream/id-${id}?${b.bitrate ? `b=${b.bitrate}&o=${b.offset ?? 0}&` : ""}exp=1&sig=s`, bitrate: b.bitrate ?? 0,
    offset: b.offset ?? 0, offset_seek: !!b.bitrate, bookmark_ms: null, ...over(b) };
};
const routes = (over: object = {}) => ({
  "GET /api/status": ON, "GET /api/activity": ACTIVITY, "GET /api/me": me, "GET /api/library/album": ALBUM,
  "POST /api/player/stream": linkOf(), "POST /api/player/scrobble": { ok: true }, "POST /api/player/bookmark": { ok: true },
  "PUT /api/player/queue": { ok: true, saved: 2, missing: 0 }, "GET /api/player/queue": { tracks: [], index: -1, position_ms: 0, changed_by: "", missing: 0 },
  ...over,
});
const openAlbum = async (over: object = {}) => {
  const calls = mockApi(routes(over));
  renderApp(<App />, { route: "/library/albums/Mix/Live" });
  await screen.findByRole("heading", { name: "Live" });
  return calls;
};
const sent = (calls: Call[], method: string, path: string) => calls.filter((c) => c.method === method && c.path === path).map((c) => c.body);
const bar = () => within(screen.getByRole("region", { name: "Player" }));

beforeEach(() => { FakeAudio.made = []; vi.stubGlobal("Audio", FakeAudio); localStorage.removeItem("mg.sound"); localStorage.removeItem("mg.queue"); resetSoundGraph(); });
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); resetSoundGraph(); });

describe("streaming quality", () => {
  it("asks for a transcode at the chosen bitrate, and seeks one by a new link at that second", async () => {
    localStorage.setItem("mg.sound", JSON.stringify({ quality: 128 }));
    const calls = await openAlbum();
    fireEvent.click(await screen.findByRole("button", { name: "Play Short" }));
    await waitFor(() => expect(audio()?.src).toBe("/api/player/stream/id-1?b=128&o=0&exp=1&sig=s"));
    expect(sent(calls, "POST", "/api/player/stream")).toEqual([{ path: PATHS[1], bitrate: 128, offset: 0 }]);
    fireEvent.change(bar().getByLabelText("Seek"), { target: { value: "120" } });
    await waitFor(() => expect(audio().src).toContain("o=120"));
    expect(sent(calls, "POST", "/api/player/stream").at(-1)).toEqual({ path: PATHS[1], bitrate: 128, offset: 120 });
    audio().currentTime = 5;                                                         // 5 s into the new link
    audio().fire("timeupdate");
    expect(bar().getByLabelText("Seek").getAttribute("aria-valuetext")).toMatch(/^2:05 of 3:20/);
  });

  it("plays the original file by default and seeks within it", async () => {
    const calls = await openAlbum();
    fireEvent.click(await screen.findByRole("button", { name: "Play Short" }));
    await waitFor(() => expect(audio()?.src).toContain("id-1"));
    fireEvent.change(bar().getByLabelText("Seek"), { target: { value: "120" } });
    expect(audio().currentTime).toBe(120);
    expect(sent(calls, "POST", "/api/player/stream")).toEqual([{ path: PATHS[1] }]);
  });
});

describe("bookmarks for long tracks", () => {
  it("picks a long track up where it stopped, keeps the place on pause, and forgets it once played through", async () => {
    const calls = await openAlbum({ "POST /api/player/stream": linkOf((b) => (b.path === PATHS[0] ? { bookmark_ms: 754_000 } : {})) });
    fireEvent.click(await screen.findByRole("button", { name: "Play Long" }));
    await waitFor(() => expect(audio()?.src).toContain("id-0"));
    expect(await screen.findByText("Picking up where you stopped (12:34)")).toBeTruthy();
    audio().duration = 3600;
    audio().fire("loadedmetadata");
    expect(audio().currentTime).toBe(754);
    audio().currentTime = 900;
    act(() => { audio().pause(); });
    await waitFor(() => expect(sent(calls, "POST", "/api/player/bookmark")).toContainEqual({ path: PATHS[0], position_ms: 900_000 }));
    act(() => { void audio().play(); });
    audio().currentTime = 3599;
    audio().ended = true;
    audio().fire("ended");
    await waitFor(() => expect(sent(calls, "POST", "/api/player/bookmark").at(-1)).toEqual({ path: PATHS[0], position_ms: 0 }));
  });

  it("never bookmarks a short track", async () => {
    const calls = await openAlbum();
    fireEvent.click(await screen.findByRole("button", { name: "Play Short" }));
    await waitFor(() => expect(audio()?.paused).toBe(false));
    audio().currentTime = 100;
    act(() => { audio().pause(); });
    expect(sent(calls, "POST", "/api/player/bookmark")).toEqual([]);
  });
});

describe("the queue on the music server", () => {
  it("saves the queue there when playback pauses", async () => {
    const calls = await openAlbum();
    fireEvent.click(await screen.findByRole("button", { name: "Play album Live" }));
    await waitFor(() => expect(audio()?.paused).toBe(false));
    audio().currentTime = 61;
    act(() => { audio().pause(); });
    await waitFor(() => expect(sent(calls, "PUT", "/api/player/queue")).toContainEqual({ paths: PATHS, index: 0, position_ms: 61_000 }));
  });

  it("a browser with no queue of its own starts from the server's, paused where it was", async () => {
    mockApi(routes({ "GET /api/player/queue": { tracks: [
      { path: PATHS[0], title: "Long", artist: "Mix", album: "Live", duration_ms: 3_600_000 },
      { path: PATHS[1], title: "Short", artist: "Mix", album: "Live", duration_ms: 200_000 }], index: 1, position_ms: 30_000, changed_by: "Symfonium", missing: 0 } }));
    renderApp(<App />, { route: "/" });
    await waitFor(() => expect(bar().getByText("Short")).toBeTruthy());
    expect(FakeAudio.made).toHaveLength(0);                                          // nothing plays until asked
    fireEvent.click(bar().getByRole("button", { name: "Play" }));
    await waitFor(() => expect(audio()?.src).toContain("id-1"));
    audio().fire("loadedmetadata");
    expect(audio().currentTime).toBe(30);
  });

  it("From another device takes over the server's queue and plays on", async () => {
    const calls = await openAlbum();
    fireEvent.click(await screen.findByRole("button", { name: "Play album Live" }));
    await waitFor(() => expect(audio()?.paused).toBe(false));
    mockApi(routes({ "GET /api/player/queue": { tracks: [{ path: PATHS[1], title: "Short", artist: "Mix", album: "Live", duration_ms: 200_000 }],
      index: 0, position_ms: 42_000, changed_by: "Symfonium", missing: 3 } }));
    fireEvent.click(bar().getByRole("button", { name: "Play queue" }));
    fireEvent.click(screen.getByRole("button", { name: "More for the play queue" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Carry on from another device" }));
    expect(await screen.findByText("Carrying on from Symfonium (3 not in your library left out)")).toBeTruthy();
    await waitFor(() => expect(audio().src).toContain("id-1"));
    expect(sent(calls, "POST", "/api/player/stream")[0]).toEqual({ path: PATHS[0] });
  });
});
