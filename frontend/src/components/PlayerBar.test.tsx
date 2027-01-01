import { act, cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { scrobbleAt, shuffled } from "../lib/music";
import { loadPrefs, presetOf, resetSoundGraph, wantsGraph } from "../lib/sound";
import { clock } from "../lib/clock";
import { activeLine } from "./NowPlaying";
import { ACTIVITY, STATUS, mockApi, renderApp, type Call } from "../test-utils";

/** A stand-in <audio>: records what it was asked to play and lets a test fire its events. */
class FakeAudio extends EventTarget {
  static made: FakeAudio[] = [];
  src = ""; currentTime = 0; duration = 200; paused = true; volume = 1; preload = ""; error = null;
  load = vi.fn();
  removeAttribute = vi.fn((name: string) => { if (name === "src") this.src = ""; });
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

beforeEach(() => { FakeAudio.made = []; vi.stubGlobal("Audio", FakeAudio); localStorage.removeItem("mg.sound"); localStorage.removeItem("mg.queue"); localStorage.removeItem("mg.queue.at"); resetSoundGraph(); });
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); resetSoundGraph(); });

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
    fireEvent.click(screen.getByRole("button", { name: "More for Future Nostalgia" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Add to play queue" }));
    fireEvent.click(bar().getByRole("button", { name: "Play queue" }));
    const sheet = within(screen.getByRole("dialog", { name: "Play queue" }));
    expect(sheet.getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      expect.stringContaining("Future Nostalgia"), expect.stringContaining("Don't Start Now"), expect.stringContaining("Cool"), expect.stringContaining("Future Nostalgia")]);
    fireEvent.click(sheet.getAllByRole("button", { name: "Remove Future Nostalgia from the play queue" })[0]);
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
    expect(await screen.findByText("“Future Nostalgia” isn't on your music server yet")).toBeTruthy();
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
    expect(np.getByText(/2020/)).toBeTruthy();
    await np.findByRole("button", { name: "second line" });
    act(() => { audio().currentTime = 6; });
    audio().fire("timeupdate");
    expect(np.getByRole("button", { name: "second line" }).getAttribute("aria-current")).toBe("true");
    fireEvent.click(np.getByRole("button", { name: "third line" }));
    expect(audio().currentTime).toBe(9);
  });

  it("says when there are no lyrics, lists what plays next, and closes with Escape", async () => {
    const { np } = await openFull({ ...DETAILS, lyrics: null });
    expect(await np.findByText("No lyrics for this song.")).toBeTruthy();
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
    fireEvent.click(bar().getByRole("button", { name: "Play queue" }));
    const now = screen.getByRole("dialog", { name: "Play queue" }).querySelector(".song.now .eq")!;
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

/** Just enough Web Audio to see the graph built and the decks faded. */
class FakeParam {
  value = 1;
  cancelScheduledValues = vi.fn(); setTargetAtTime = vi.fn((v: number) => { this.value = v; });
  setValueAtTime = vi.fn((v: number) => { this.value = v; }); linearRampToValueAtTime = vi.fn((v: number) => { this.value = v; });
}
const fakeNode = () => ({ connect: vi.fn(), gain: new FakeParam(), frequency: new FakeParam(), Q: new FakeParam(), type: "",
  fftSize: 2048, smoothingTimeConstant: 0, frequencyBinCount: 1024, getByteFrequencyData: vi.fn(), getByteTimeDomainData: vi.fn() });
class FakeAudioContext {
  static made: FakeAudioContext[] = [];
  currentTime = 0; state = "running"; sampleRate = 44100; destination = {};
  sources: FakeAudio[] = [];
  constructor() { FakeAudioContext.made.push(this); }
  createGain = fakeNode; createBiquadFilter = fakeNode; createAnalyser = fakeNode;
  createMediaElementSource = (el: FakeAudio) => { this.sources.push(el); return fakeNode(); };
  resume = vi.fn(async () => undefined);
}

describe("sound", () => {
  it("fixes the cover: the next track replaces the cover instead of stacking another", async () => {
    await openAlbum({ "GET /api/player/track": DETAILS });
    fireEvent.click(await screen.findByRole("button", { name: "Play album Future Nostalgia" }));
    await waitFor(() => expect(audio()?.paused).toBe(false));
    fireEvent.click(bar().getByRole("button", { name: "Open the full-screen player" }));
    const dialog = await screen.findByRole("dialog", { name: "Now playing" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Next" }));
    await waitFor(() => expect(audio().src).toContain("id-1"));
    fireEvent.click(within(dialog).getByRole("button", { name: "Next" }));
    await waitFor(() => expect(audio().src).toContain("id-2"));
    expect(dialog.querySelectorAll(".np-art")).toHaveLength(1);
    expect(within(dialog).getAllByRole("heading", { level: 1 })).toHaveLength(1);
  });

  it("sets the volume and mutes, kept for next time; without Web Audio on the element itself", async () => {
    localStorage.setItem("mg.sound", JSON.stringify({ level: "off" }));
    await openAlbum();
    fireEvent.click(await screen.findByRole("button", { name: "Play album Future Nostalgia" }));
    await waitFor(() => expect(audio()?.paused).toBe(false));
    fireEvent.change(bar().getByRole("slider", { name: "Volume" }), { target: { value: "50" } });
    expect(audio().volume).toBeCloseTo(0.25);                                       // squared: ears aren't linear
    fireEvent.click(bar().getByRole("button", { name: "Mute" }));
    expect(audio().volume).toBe(0);
    expect(loadPrefs()).toMatchObject({ volume: 0.5, muted: true });
    fireEvent.keyDown(window, { key: "m" });
    expect(audio().volume).toBeCloseTo(0.25);
  });

  it("repeats the queue or one track, from the full-screen player", async () => {
    await openAlbum({ "GET /api/player/track": DETAILS });
    fireEvent.click(await screen.findByRole("button", { name: "Play Cool" }));                   // the last track
    await waitFor(() => expect(audio()?.src).toContain("id-2"));
    fireEvent.click(bar().getByRole("button", { name: "Open the full-screen player" }));
    const np = within(await screen.findByRole("dialog", { name: "Now playing" }));
    expect((np.getByRole("button", { name: "Next" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(np.getByRole("button", { name: "Repeat: off" }));
    expect((np.getByRole("button", { name: "Next" }) as HTMLButtonElement).disabled).toBe(false);
    audio().fire("ended");                                                          // Repeat all: back to the first
    await waitFor(() => expect(audio().src).toContain("id-0"));
    fireEvent.click(np.getByRole("button", { name: "Repeat: the play queue" }));
    expect(np.getByRole("button", { name: "Repeat: this song" })).toBeTruthy();
    audio().currentTime = 199;
    audio().play.mockClear();
    audio().fire("ended");                                                          // Repeat one: the same again
    expect(audio().currentTime).toBe(0);
    expect(audio().play).toHaveBeenCalled();
    expect(audio().src).toContain("id-0");
  });

  it("crossfades into the next track on a second deck when it's set", async () => {
    vi.stubGlobal("AudioContext", FakeAudioContext);
    FakeAudioContext.made = [];
    localStorage.setItem("mg.sound", JSON.stringify({ crossfade: 6 }));
    const calls = await openAlbum();
    fireEvent.click(await screen.findByRole("button", { name: "Play album Future Nostalgia" }));
    await waitFor(() => expect(audio()?.paused).toBe(false));
    expect(FakeAudioContext.made[0].sources).toEqual([audio()]);                  // the deck plays through the graph
    audio().currentTime = 195;                                                      // 5 s left, inside the 6 s fade
    audio().fire("timeupdate");
    await waitFor(() => expect(FakeAudio.made).toHaveLength(2));
    await waitFor(() => expect(FakeAudio.made[1].src).toContain("id-1"));
    expect(FakeAudio.made[1].paused).toBe(false);
    expect(FakeAudio.made[0].paused).toBe(false);                                   // still fading out
    expect(posted(calls, "/api/player/stream")).toHaveLength(2);
    expect(bar().getByText("Don't Start Now")).toBeTruthy();
    FakeAudio.made[0].fire("ended");                                                // the old deck no longer drives the player
    expect(posted(calls, "/api/player/stream")).toHaveLength(2);
  });

  it("buffers the next track on a spare deck near the end, so it starts at once", async () => {
    const calls = await openAlbum();
    fireEvent.click(await screen.findByRole("button", { name: "Play album Future Nostalgia" }));
    await waitFor(() => expect(audio()?.paused).toBe(false));
    audio().currentTime = 170;                                                      // 30 s left
    audio().fire("timeupdate");
    await waitFor(() => expect(FakeAudio.made[1]?.src).toContain("id-1"));
    expect(FakeAudio.made[1].paused).toBe(true);
    expect(FakeAudio.made[1].load).toHaveBeenCalled();
    audio().fire("timeupdate");                                                     // asked for once
    expect(posted(calls, "/api/player/stream")).toHaveLength(2);
    FakeAudio.made[0].fire("ended");
    await waitFor(() => expect(FakeAudio.made[1].paused).toBe(false));
    expect(FakeAudio.made[0].paused).toBe(true);
    expect(posted(calls, "/api/player/stream")).toHaveLength(2);                   // no new link: it was buffered
    expect(bar().getByText("Don't Start Now")).toBeTruthy();
    FakeAudio.made[0].fire("ended");                                                // the old deck no longer drives the player
    expect(posted(calls, "/api/player/stream")).toHaveLength(2);
  });

  it("drops the buffered track when the queue moves elsewhere", async () => {
    const calls = await openAlbum();
    fireEvent.click(await screen.findByRole("button", { name: "Play album Future Nostalgia" }));
    await waitFor(() => expect(audio()?.paused).toBe(false));
    audio().currentTime = 175;
    audio().fire("timeupdate");
    await waitFor(() => expect(FakeAudio.made[1]?.src).toContain("id-1"));
    fireEvent.click(screen.getByRole("button", { name: "Play Cool" }));             // not the buffered one
    await waitFor(() => expect(audio().src).toContain("id-2"));
    expect(posted(calls, "/api/player/stream")).toHaveLength(3);
    expect(FakeAudio.made.filter((d) => !d.paused).map((d) => d.src)).toEqual([audio().src]);
  });

  it("on an iPhone plays plain <audio>, which keeps playing in the background, until the EQ needs Web Audio", async () => {
    vi.stubGlobal("AudioContext", FakeAudioContext);
    FakeAudioContext.made = [];
    vi.spyOn(navigator, "userAgent", "get").mockReturnValue("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15");
    localStorage.setItem("mg.sound", JSON.stringify({ viz: "off" }));
    await openAlbum({ "GET /api/player/track": DETAILS });
    fireEvent.click(await screen.findByRole("button", { name: "Play album Future Nostalgia" }));
    await waitFor(() => expect(audio()?.paused).toBe(false));
    expect(FakeAudioContext.made.flatMap((c) => c.sources)).toEqual([]);                // not routed through the graph
    fireEvent.click(bar().getByRole("button", { name: "Open the full-screen player" }));
    const np = within(await screen.findByRole("dialog", { name: "Now playing" }));
    fireEvent.click(np.getByRole("button", { name: "Sound: volume, equalizer, crossfade" }));
    expect(np.getByText(/keeps playing in the background only while the equalizer and crossfade are off/)).toBeTruthy();
    fireEvent.click(np.getByRole("switch", { name: "Equalizer" }));
    await waitFor(() => expect(FakeAudioContext.made.flatMap((c) => c.sources)).toEqual([audio()]));   // routed now, still playing
    expect(audio().paused).toBe(false);
    fireEvent.click(np.getByRole("switch", { name: "Equalizer" }));                   // off again: the next track plays plain
    fireEvent.click(np.getByRole("button", { name: "Next" }));
    await waitFor(() => expect(FakeAudio.made).toHaveLength(2));
    await waitFor(() => expect(FakeAudio.made[1].src).toContain("id-1"));
    expect(FakeAudio.made[0].paused).toBe(true);
    expect(FakeAudioContext.made.flatMap((c) => c.sources)).toEqual([FakeAudio.made[0]]);
  });

  it("shows the equalizer and applies a preset", async () => {
    vi.stubGlobal("AudioContext", FakeAudioContext);
    localStorage.setItem("mg.sound", JSON.stringify({ viz: "off" }));             // jsdom has no canvas to draw on
    await openAlbum({ "GET /api/player/track": DETAILS });
    fireEvent.click(await screen.findByRole("button", { name: "Play album Future Nostalgia" }));
    await waitFor(() => expect(audio()?.paused).toBe(false));
    fireEvent.click(bar().getByRole("button", { name: "Open the full-screen player" }));
    const np = within(await screen.findByRole("dialog", { name: "Now playing" }));
    fireEvent.click(np.getByRole("button", { name: "Sound: volume, equalizer, crossfade" }));
    const sheet = within(screen.getByRole("dialog", { name: "Sound" }));
    fireEvent.change(sheet.getByRole("combobox", { name: "Equalizer preset" }), { target: { value: "Bass boost" } });
    expect(loadPrefs()).toMatchObject({ eqOn: true, eq: [6, 5, 4, 2, 0, 0, 0, 0, 0, 0] });
    fireEvent.change(sheet.getByRole("slider", { name: "1kHz" }), { target: { value: "3" } });
    expect((sheet.getByRole("combobox", { name: "Equalizer preset" }) as HTMLSelectElement).value).toBe("Custom");
    fireEvent.keyDown(window, { key: "Escape" });                                   // closes the sheet, not the player
    expect(screen.queryByRole("dialog", { name: "Sound" })).toBeNull();
    expect(screen.getByRole("dialog", { name: "Now playing" })).toBeTruthy();
  });

  it("lists similar artists, yours and not, and queues a mix of yours next", async () => {
    const SIM = { found: true, artist: { dz_id: "7", name: "Dua Lipa" },
      related: [{ dz_id: "20", name: "Dojja", image_url: "", fans: 5, in_library: true, tracks: 4 },
                { dz_id: "21", name: "Third", image_url: "", fans: null, in_library: false, tracks: 0 }],
      tracks: [{ path: "D/1.mp3", title: "Dojja Song", artist: "Dojja", album: "X", duration_ms: 1000 }] };
    const calls = await openAlbum({ "GET /api/player/track": DETAILS, "GET /api/player/similar": SIM });
    fireEvent.click(await screen.findByRole("button", { name: "Play album Future Nostalgia" }));
    await waitFor(() => expect(audio()?.paused).toBe(false));
    fireEvent.click(bar().getByRole("button", { name: "Open the full-screen player" }));
    const np = within(await screen.findByRole("dialog", { name: "Now playing" }));
    fireEvent.click(np.getByRole("tab", { name: "Similar" }));
    expect((await np.findByRole("link", { name: /Dojja/ })).getAttribute("href")).toBe("/library/artists/Dojja");
    expect(np.getByRole("link", { name: /Third/ }).getAttribute("href")).toBe("/artist/21");
    expect(calls.some((c) => c.path === `/api/player/similar?path=${encodeURIComponent(PATHS[0])}`)).toBe(true);
    fireEvent.click(np.getByRole("button", { name: /Play similar next/ }));
    fireEvent.click(np.getByRole("tab", { name: /Up next/ }));
    expect(np.getAllByRole("button", { name: /^Play / })[0].getAttribute("aria-label")).toBe("Play Dojja Song");
  });
});

describe("levelling, the queue, stars", () => {
  const RG: Record<number, object | null> = { 0: { track_gain: -6, album_gain: -9, track_peak: 0.4 }, 1: { track_gain: 3, track_peak: 0.9 }, 2: null };
  const withGain = (c: Call) => ({ ...streamUrl(c), replay_gain: RG[PATHS.indexOf((c.body as { path: string }).path)] });

  it("levels each track by its ReplayGain, by the album's, or not at all", async () => {
    await openAlbum({ "POST /api/player/stream": withGain });
    fireEvent.click(await screen.findByRole("button", { name: "Play album Future Nostalgia" }));
    await waitFor(() => expect(audio()?.paused).toBe(false));
    expect(audio().volume).toBeCloseTo(0.501, 2);                                   // -6 dB
    audio().fire("ended");
    await waitFor(() => expect(audio().src).toContain("id-1"));
    await waitFor(() => expect(audio().volume).toBe(1));                           // +3 dB can't go past full on an element
    audio().fire("ended");
    await waitFor(() => expect(audio().src).toContain("id-2"));
    await waitFor(() => expect(audio().volume).toBeCloseTo(0.501, 2));             // untagged: a little lower
    fireEvent.click(bar().getByRole("button", { name: "Previous" }));               // (under 3 s in: the one before)
    await waitFor(() => expect(audio().src).toContain("id-1"));
    fireEvent.click(bar().getByRole("button", { name: "Previous" }));
    await waitFor(() => expect(audio().src).toContain("id-0"));
    fireEvent.click(bar().getByRole("button", { name: "Open the full-screen player" }));
    fireEvent.click(await screen.findByRole("button", { name: "Sound: volume, equalizer, crossfade" }));
    const lv = within(screen.getByRole("radiogroup", { name: "Volume levelling" }));
    fireEvent.click(lv.getByRole("radio", { name: "Album" }));
    expect(audio().volume).toBeCloseTo(0.355, 2);                                   // -9 dB
    fireEvent.click(lv.getByRole("radio", { name: "Off" }));
    expect(audio().volume).toBe(1);
  });

  it("moves a track in the queue with the keys or by dragging, without restarting the one playing", async () => {
    // jsdom has no PointerEvent, and the plain Event it falls back on carries no clientY.
    vi.stubGlobal("PointerEvent", class extends MouseEvent { pointerId: number; constructor(t: string, i: PointerEventInit = {}) { super(t, i); this.pointerId = i.pointerId ?? 0; } });
    const calls = await openAlbum();
    fireEvent.click(await screen.findByRole("button", { name: "Play album Future Nostalgia" }));
    await waitFor(() => expect(audio()?.paused).toBe(false));
    fireEvent.click(bar().getByRole("button", { name: "Play queue" }));
    const sheet = within(screen.getByRole("dialog", { name: "Play queue" }));
    const order = () => sheet.getAllByRole("button", { name: /^Play / }).map((b) => b.getAttribute("aria-label"));
    fireEvent.keyDown(sheet.getByRole("button", { name: "Move Future Nostalgia" }), { key: "ArrowDown" });
    expect(order()).toEqual(["Play Don't Start Now", "Play Future Nostalgia", "Play Cool"]);
    const grip = sheet.getByRole("button", { name: "Move Cool" });
    fireEvent.pointerDown(grip, { button: 0, clientY: 200, pointerId: 1 });
    fireEvent.pointerMove(grip, { clientY: 96, pointerId: 1 });                     // two rows of 52 px up
    fireEvent.pointerUp(grip, { pointerId: 1 });
    expect(order()).toEqual(["Play Cool", "Play Don't Start Now", "Play Future Nostalgia"]);
    expect(sheet.getByRole("button", { name: "Play Future Nostalgia" }).getAttribute("aria-current")).toBe("true");
    expect(posted(calls, "/api/player/stream")).toHaveLength(1);
    audio().fire("ended");                                                          // the queue's order now: nothing after it
    expect(posted(calls, "/api/player/stream")).toHaveLength(1);
    fireEvent.click(sheet.getByRole("button", { name: "Remove Cool from the play queue" }));
    expect(order()).toEqual(["Play Don't Start Now", "Play Future Nostalgia"]);
  });

  it("brings the queue back after a reload, paused where it was", async () => {
    await openAlbum();
    fireEvent.click(await screen.findByRole("button", { name: "Play Don't Start Now" }));
    await waitFor(() => expect(audio()?.src).toContain("id-1"));
    audio().currentTime = 42;
    audio().fire("timeupdate");
    cleanup();                                                                      // the page goes away
    FakeAudio.made = [];
    const calls = mockApi(routes());
    renderApp(<App />, { route: "/library/albums/Dua%20Lipa/Future%20Nostalgia" });
    await screen.findByRole("heading", { name: "Future Nostalgia" });
    expect(bar().getByText("Don't Start Now")).toBeTruthy();
    expect(FakeAudio.made).toHaveLength(0);                                         // nothing plays by itself
    fireEvent.click(bar().getByRole("button", { name: "Play" }));
    await waitFor(() => expect(audio()?.src).toContain("id-1"));
    expect(posted(calls, "/api/player/stream")).toEqual([{ path: PATHS[1] }]);
    audio().fire("loadedmetadata");
    expect(audio().currentTime).toBe(42);
    fireEvent.click(bar().getByRole("button", { name: "Play queue" }));
    expect(within(screen.getByRole("dialog", { name: "Play queue" })).getAllByRole("listitem")).toHaveLength(3);
  });

  it("after the system took the audio away, Play fetches a fresh link and resumes where it stopped", async () => {
    const calls = await openAlbum();
    fireEvent.click(await screen.findByRole("button", { name: "Play Don't Start Now" }));
    await waitFor(() => expect(audio()?.src).toContain("id-1"));
    audio().currentTime = 73;
    act(() => { audio().pause(); });                                               // another app took the speakers
    Object.assign(audio(), { error: { code: 2 } });                                // and the element died meanwhile
    audio().fire("error");
    expect(bar().getByText("Don't Start Now")).toBeTruthy();                       // no skip to the next track
    expect(posted(calls, "/api/player/stream")).toHaveLength(1);
    fireEvent.click(bar().getByRole("button", { name: "Play" }));
    await waitFor(() => expect(posted(calls, "/api/player/stream")).toEqual([{ path: PATHS[1] }, { path: PATHS[1] }]));
    audio().fire("loadedmetadata");
    expect(audio().currentTime).toBe(73);
    expect(bar().getByRole("button", { name: "Pause" })).toBeTruthy();
  });

  it("stars and rates the track from the full-screen player", async () => {
    const calls = await openAlbum({ "GET /api/player/track": { ...DETAILS, starred: false, rating: 0 },
      "POST /api/player/star": { ok: true }, "POST /api/player/rate": { ok: true } });
    fireEvent.click(await screen.findByRole("button", { name: "Play album Future Nostalgia" }));
    await waitFor(() => expect(audio()?.paused).toBe(false));
    fireEvent.click(bar().getByRole("button", { name: "Open the full-screen player" }));
    const np = within(await screen.findByRole("dialog", { name: "Now playing" }));
    fireEvent.click(await np.findByRole("button", { name: "Add to favourites" }));
    expect((await np.findByRole("button", { name: "Remove from favourites" })).getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(np.getByRole("radio", { name: "4 stars" }));
    await waitFor(() => expect(np.getByRole("radio", { name: "4 stars" }).getAttribute("aria-checked")).toBe("true"));
    fireEvent.click(np.getByRole("radio", { name: "4 stars" }));                   // again: cleared
    await waitFor(() => expect(posted(calls, "/api/player/rate")).toEqual([{ path: PATHS[0], rating: 4 }, { path: PATHS[0], rating: 0 }]));
    expect(posted(calls, "/api/player/star")).toEqual([{ path: PATHS[0], starred: true }]);
  });

  it("offers no star for a track the music server doesn't have", async () => {
    await openAlbum({ "GET /api/player/track": { ...DETAILS, starred: null, rating: null } });
    fireEvent.click(await screen.findByRole("button", { name: "Play album Future Nostalgia" }));
    await waitFor(() => expect(audio()?.paused).toBe(false));
    fireEvent.click(bar().getByRole("button", { name: "Open the full-screen player" }));
    const np = within(await screen.findByRole("dialog", { name: "Now playing" }));
    await np.findByText("first line");
    expect(np.queryByRole("button", { name: "Add to favourites" })).toBeNull();
  });
});

describe("player helpers", () => {
  it("routes through Web Audio always, except on iPhone and iPad only for the EQ or crossfade", () => {
    const ua = vi.spyOn(navigator, "userAgent", "get");
    ua.mockReturnValue("Mozilla/5.0 (Linux; Android 14) Chrome/130");
    expect(wantsGraph({ eqOn: false, crossfade: 0 })).toBe(true);
    ua.mockReturnValue("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)");
    expect(wantsGraph({ eqOn: false, crossfade: 0 })).toBe(false);
    expect(wantsGraph({ eqOn: true, crossfade: 0 })).toBe(true);
    expect(wantsGraph({ eqOn: false, crossfade: 4 })).toBe(true);
  });

  it("names an EQ preset by its gains", () => {
    expect(presetOf([0, 0, 0, 0, 0, 0, 0, 0, 0, 0])).toBe("Flat");
    expect(presetOf([1, 0, 0, 0, 0, 0, 0, 0, 0, 0])).toBe("Custom");
  });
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
