import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { ACTIVITY, STATUS, mockApi, renderApp, type Call } from "../test-utils";

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });
const me = { user: { id: 1, username: "paulo", role: "admin", prefs: {} }, via: "session" };
const ON = { ...STATUS, player: { enabled: true, server: "navidrome" } };
const base = { "GET /api/status": ON, "GET /api/activity": ACTIVITY, "GET /api/me": me };

const album = (over: object = {}) => ({ id: "al-1", title: "Future Nostalgia", artist: "Dua Lipa", year: 2020, songs: 11, play_count: 4,
  starred: false, local: true, cover_url: "/c/1", ...over });
const track = (i: number, over: object = {}) => ({ path: `dua/${i}.mp3`, title: `Song ${i}`, artist: "Dua Lipa", album: "Future Nostalgia",
  duration_ms: 200000, cover_url: "/c/1", pos: i, ...over });
const playlist = (over: object = {}) => ({ id: "pl-1", name: "Road", songs: 3, duration_s: 600, owner: "paulo", public: false, comment: "",
  managed: false, mine: true, cover_url: "", ...over });
const bodies = (calls: Call[], method: string, path: string) => calls.filter((c) => c.method === method && c.path === path).map((c) => c.body);

describe("listening on your music server", () => {
  it("adds the server's tabs while the player is on, with shelves of the server's albums", async () => {
    mockApi({ ...base, "GET /api/player/shelf": (c: Call) => {
      const type = new URL(c.path, "http://x").searchParams.get("type");
      if (type === "recent") return { albums: [album(), album({ id: "al-9", title: "Gone", artist: "Nobody", local: false })] };
      return { albums: [] };
    } });
    renderApp(<App />, { route: "/library/server" });
    await screen.findByText("Played lately");
    const tabs = within(screen.getByRole("navigation", { name: "Library" }));
    expect(tabs.getAllByRole("link").map((l) => l.textContent)).toEqual(["Albums", "Artists", "Songs", "Playlists", "Favourites", "Recent", "Genres", "Radio", "Shared links"]);
    await waitFor(() => expect(screen.queryByText("Most played")).toBeNull());                           // an empty shelf is left out
    expect(screen.getByRole("link", { name: /Future Nostalgia/ }).getAttribute("href")).toBe("/library/albums/Dua%20Lipa/Future%20Nostalgia");
    expect(screen.getByRole("link", { name: /Gone/ }).getAttribute("href")).toBe("/library/server/albums/al-9");
    expect(screen.getByText(/not in the library index yet/i)).toBeTruthy();
  });

  it("says how to connect the server while the player is off", async () => {
    mockApi({ "GET /api/status": STATUS, "GET /api/activity": ACTIVITY, "GET /api/me": me });
    renderApp(<App />, { route: "/library/server/starred" });
    expect(await screen.findByText("Connect your music server")).toBeTruthy();
  });

  it("favourites list artists, albums and songs, and say what was left out", async () => {
    mockApi({ ...base, "GET /api/player/starred": { tracks: [track(1)], missing: 2, albums: [album()],
      artists: [{ id: "ar-1", name: "Dua Lipa", albums: 3, local: true, cover_url: "" }] } });
    renderApp(<App />, { route: "/library/server/starred" });
    await screen.findByRole("heading", { name: "Songs" });
    expect(screen.getByRole("link", { name: /^Dua Lipa/ }).getAttribute("href")).toBe("/library/artists/Dua%20Lipa");
    expect(screen.getByRole("button", { name: "Play Song 1" })).toBeTruthy();
    expect(screen.getByText(/2 songs here aren't in your library index/)).toBeTruthy();
  });

  it("genres link to a page of their albums and songs", async () => {
    mockApi({ ...base, "GET /api/player/genres": { genres: [{ name: "Pop", songs: 40, albums: 4 }] },
      "GET /api/player/genre": { genre: "Pop", tracks: [track(1)], missing: 0 }, "GET /api/player/shelf": { albums: [album()] } });
    renderApp(<App />, { route: "/library/server/genres" });
    fireEvent.click(await screen.findByRole("link", { name: /^Pop/ }));
    await screen.findByRole("heading", { name: "Pop" });
    expect(await screen.findByRole("button", { name: "Play Song 1" })).toBeTruthy();
    expect(screen.getByRole("link", { name: /Future Nostalgia/ })).toBeTruthy();
  });

  it("your playlist can be renamed, trimmed and deleted", async () => {
    const calls = mockApi({ ...base, "GET /api/player/playlists/pl-1": { playlist: playlist(), tracks: [track(0), track(2)], missing: 1 },
      "PATCH /api/player/playlists/pl-1": { ok: true }, "DELETE /api/player/playlists/pl-1": { ok: true },
      "GET /api/player/playlists": { playlists: [] },
      "GET /api/player/playlists/pl-2": { playlist: playlist({ id: "pl-2", name: "Spotify mix", managed: true }), tracks: [track(0)], missing: 0 } });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderApp(<App />, { route: "/library/server/playlists/pl-1" });
    await screen.findByRole("heading", { name: "Road" });
    fireEvent.click(screen.getByRole("button", { name: "More for Song 2" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Remove from this playlist" }));
    await waitFor(() => expect(bodies(calls, "PATCH", "/api/player/playlists/pl-1")).toEqual([{ remove: [2] }]));
    fireEvent.click(screen.getByRole("button", { name: "More for playlist Road" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Rename" }));
    fireEvent.change(screen.getByLabelText("Playlist name"), { target: { value: "Road trip" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(bodies(calls, "PATCH", "/api/player/playlists/pl-1")).toContainEqual({ name: "Road trip" }));
    fireEvent.click(screen.getByRole("button", { name: "More for playlist Road" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Delete playlist" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE")).toBe(true));
  });

  it("a playlist mirrored from Spotify is read-only here", async () => {
    mockApi({ ...base, "GET /api/player/playlists/pl-2": { playlist: playlist({ id: "pl-2", name: "Spotify mix", managed: true }), tracks: [track(0)], missing: 0 } });
    renderApp(<App />, { route: "/library/server/playlists/pl-2" });
    await screen.findByRole("heading", { name: "Spotify mix" });
    expect(screen.getByText(/change it on Spotify/)).toBeTruthy();
    for (const what of ["playlist Spotify mix", "Song 0"]) {
      fireEvent.click(screen.getByRole("button", { name: `More for ${what}` }));
      expect(screen.getAllByRole("menuitem").length).toBeGreaterThan(0);
      expect(screen.queryByRole("menuitem", { name: /delete|rename|remove/i })).toBeNull();
      fireEvent.keyDown(screen.getByRole("menu"), { key: "Escape" });
    }
  });
});

describe("favourites and playlists from the library's pages", () => {
  const ALBUM = { artist_key: "dua lipa", album_key: "future nostalgia", artist: "Dua Lipa", title: "Future Nostalgia", year: 2020, tracks: 2,
    cover_url: "", dz_album_id: null, dz_artist_id: null, discs: 1, tracks_list: [
      { path: "dua/1.mp3", title: "Levitating", artist: "Dua Lipa", track_no: 1, disc_no: 1, duration_ms: 203000 },
      { path: "dua/2.mp3", title: "Cool", artist: "Dua Lipa", track_no: 2, disc_no: 1, duration_ms: 200000 }] };

  it("an album page stars the album on the server and adds it to one of your playlists", async () => {
    const calls = mockApi({ ...base, "GET /api/library/album": ALBUM,
      "GET /api/player/item": { id: "al-1", starred: false }, "POST /api/player/item/star": { ok: true, starred: true },
      "GET /api/player/playlists": { playlists: [playlist(), playlist({ id: "pl-x", name: "Theirs", mine: false }), playlist({ id: "pl-m", name: "Mirror", managed: true })] },
      "PATCH /api/player/playlists/pl-1": { ok: true, added: 2, removed: 0, missing: 0 },
      "POST /api/player/playlists": { ok: true, id: "pl-new", added: 2, missing: 0 } });
    renderApp(<App />, { route: "/library/albums/Dua%20Lipa/Future%20Nostalgia" });
    fireEvent.click(await screen.findByRole("button", { name: "Add Future Nostalgia to favourites" }));
    await waitFor(() => expect(bodies(calls, "POST", "/api/player/item/star")).toEqual([{ kind: "album", artist: "Dua Lipa", album: "Future Nostalgia", starred: true }]));
    expect(screen.getByRole("button", { name: "Remove Future Nostalgia from favourites" })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "More for album Future Nostalgia" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Add to playlist" }));
    const mine = await screen.findByRole("menuitem", { name: /Road/ });
    expect(screen.getAllByRole("menuitem")).toHaveLength(1);                                          // yours, not mirrored
    fireEvent.click(mine);
    await waitFor(() => expect(bodies(calls, "PATCH", "/api/player/playlists/pl-1")).toEqual([{ add: ["dua/1.mp3", "dua/2.mp3"] }]));
    expect(await screen.findByText("Added 2 songs to “Road”")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "More for album Future Nostalgia" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Add to playlist" }));
    fireEvent.change(await screen.findByLabelText("New playlist name"), { target: { value: "Dance" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await waitFor(() => expect(bodies(calls, "POST", "/api/player/playlists")).toEqual([{ name: "Dance", paths: ["dua/1.mp3", "dua/2.mp3"] }]));
  });

  it("no heart for an album the server doesn't have", async () => {
    mockApi({ ...base, "GET /api/library/album": ALBUM, "GET /api/player/item": { status: 404, body: { error: "not_on_server", message: "no" } } });
    renderApp(<App />, { route: "/library/albums/Dua%20Lipa/Future%20Nostalgia" });
    await screen.findByRole("heading", { name: "Future Nostalgia" });
    await waitFor(() => expect(screen.queryByRole("button", { name: /favourites/ })).toBeNull());
  });
});

describe("listening now, the scan, radio stations and shares", () => {
  it("the shelves page shows the scan and who is listening, with yours playable", async () => {
    mockApi({ ...base, "GET /api/player/shelf": { albums: [] },
      "GET /api/player/server": { server: "navidrome", extensions: [], scan: { scanning: true, count: 1234, folders: 5, last_scan: null } },
      "GET /api/player/now-playing": { playing: [
        { user: "ana", minutes_ago: 0, player: "Symfonium", title: "Levitating", artist: "Dua Lipa", album: "FN", path: "dua/1.mp3", cover_url: "" },
        { user: "rui", minutes_ago: 3, player: "", title: "Gone", artist: "Nobody", album: "", path: null, cover_url: "" }] } });
    renderApp(<App />, { route: "/library/server" });
    expect(await screen.findByText("Your music server is scanning the library: 1234 files so far")).toBeTruthy();
    await screen.findByRole("heading", { name: "Listening now" });
    expect(screen.getByText("ana on Symfonium, now")).toBeTruthy();
    expect(screen.getByText("rui, 3 min ago")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Play Levitating" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Play Gone" })).toBeNull();          // not in your library
  });

  it("radio stations play through the preview player", async () => {
    const play = vi.fn(async () => undefined);
    vi.stubGlobal("Audio", class { src = ""; volume = 1; play = play; pause = vi.fn(); addEventListener = vi.fn(); });
    mockApi({ ...base, "GET /api/player/stations": { stations: [{ id: "r1", name: "Antena 2", stream_url: "https://radio/a2.mp3", homepage: "https://rtp.pt" }] } });
    renderApp(<App />, { route: "/library/server/radio" });
    fireEvent.click(await screen.findByRole("button", { name: "Play Antena 2" }));
    expect(play).toHaveBeenCalled();
    expect(await screen.findByRole("button", { name: "Stop Antena 2" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Website" }).getAttribute("href")).toBe("https://rtp.pt");
  });

  it("shares list their links and can be taken down", async () => {
    const calls = mockApi({ ...base, "GET /api/player/shares": { shares: [
      { id: "sh-1", url: "https://nd/share/1", description: "for Ana", visits: 2, items: 11, title: "FN", expires: null }] },
      "DELETE /api/player/shares/sh-1": { ok: true } });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderApp(<App />, { route: "/library/server/shares" });
    expect(await screen.findByText("for Ana")).toBeTruthy();
    expect(screen.getByText("11 songs")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Take down" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE" && c.path === "/api/player/shares/sh-1")).toBe(true));
  });

  it("offers no share where the music server has no shared links", async () => {
    mockApi({ ...base, "GET /api/status": { ...ON, player: { ...ON.player, can_share: false } }, "GET /api/player/playlists/pl-1": { playlist: playlist(), tracks: [track(0)], missing: 0 } });
    renderApp(<App />, { route: "/library/server/playlists/pl-1" });
    await screen.findByRole("heading", { name: "Road" });
    fireEvent.click(screen.getByRole("button", { name: "More for playlist Road" }));
    expect(screen.getByRole("menuitem", { name: "Play next" })).toBeTruthy();
    expect(screen.queryByRole("menuitem", { name: "Share a link" })).toBeNull();
  });

  it("Share on a playlist makes a link on the server", async () => {
    const calls = mockApi({ ...base, "GET /api/player/playlists/pl-1": { playlist: playlist(), tracks: [track(0)], missing: 0 },
      "POST /api/player/shares": { ok: true, share: { url: "https://nd/share/9" } } });
    renderApp(<App />, { route: "/library/server/playlists/pl-1" });
    await screen.findByRole("heading", { name: "Road" });
    fireEvent.click(screen.getByRole("button", { name: "More for playlist Road" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Share a link" }));
    await waitFor(() => expect(bodies(calls, "POST", "/api/player/shares")).toEqual([{ kind: "playlist", playlist_id: "pl-1" }]));
    expect(await screen.findByText(/https:\/\/nd\/share\/9/)).toBeTruthy();
  });
});

describe("artist info from the music server", () => {
  const ARTIST = { key: "dua lipa", name: "Dua Lipa", tracks: 6, image_url: "", dz_artist_id: null, albums: [], appears_on: [] };
  it("shows the bio, the most played songs you have, similar artists and an artist radio", async () => {
    const calls = mockApi({ ...base, "GET /api/library/artist": ARTIST, "GET /api/player/item": { status: 404, body: {} },
      "GET /api/player/artist-info": { id: "ar-1", name: "Dua Lipa", bio: "A singer from London.", lastfm_url: "https://last.fm/dua",
        similar: [{ id: "a", name: "Kylie", local: true }, { id: "b", name: "Robyn", local: false }],
        top: [{ path: "dua/1.mp3", title: "Levitating", artist: "Dua Lipa", album: "FN", duration_ms: 1, cover_url: "" }], top_missing: 0 },
      "GET /api/player/radio": { tracks: [{ path: "k/1.mp3", title: "Padam", artist: "Kylie", album: "Tension", duration_ms: 1 }], missing: 0 },
      "POST /api/player/stream": { url: "/s" } });
    vi.stubGlobal("Audio", class extends EventTarget { src = ""; volume = 1; currentTime = 0; paused = true; play = vi.fn(async () => undefined); pause = vi.fn(); load = vi.fn(); });
    renderApp(<App />, { route: "/library/artists/Dua%20Lipa" });
    expect(await screen.findByText("A singer from London.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Play Levitating" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Kylie" }).getAttribute("href")).toBe("/library/artists/Kylie");
    expect(screen.getByRole("link", { name: "Robyn" }).getAttribute("href")).toBe("/discover?q=Robyn&t=artist");
    fireEvent.click(screen.getByRole("button", { name: "Artist radio" }));
    await waitFor(() => expect(calls.some((c) => c.path === "/api/player/radio?artist=Dua%20Lipa")).toBe(true));
    expect(await within(screen.getByRole("region", { name: "Player" })).findByText("Padam")).toBeTruthy();
  });
});
