import { act, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { mockApi, renderApp } from "../test-utils";
import { useMusic, useMusicTime } from "./music";

class FakeAudio extends EventTarget {
  static last: FakeAudio;
  src = ""; paused = true; ended = false; error = null; currentTime = 0; duration = 200; volume = 1; preload = "";
  constructor() { super(); FakeAudio.last = this; }
  play() { this.paused = false; this.dispatchEvent(new Event("playing")); return Promise.resolve(); }
  pause() { this.paused = true; this.dispatchEvent(new Event("pause")); }
  load() {}
  removeAttribute() { this.src = ""; }
}
const T = { path: "a.mp3", title: "A", artist: "X", album: "", duration_ms: 200_000 };
const at = (sec: number) => act(() => { FakeAudio.last.currentTime = sec; FakeAudio.last.dispatchEvent(new Event("timeupdate")); });
let music: ReturnType<typeof useMusic>, renders = 0;
function Page() { music = useMusic(); renders++; return null; }
function Clock() { return <p>at {useMusicTime().time}</p>; }

beforeEach(() => {
  localStorage.removeItem("mg.queue"); localStorage.removeItem("mg.queue.at"); localStorage.removeItem("mg.sound");
  vi.stubGlobal("Audio", FakeAudio);
  mockApi({ "POST /api/player/stream": { url: "/s" }, "POST /api/player/scrobble": {}, "PUT /api/player/queue": {}, "GET /api/player/queue": { tracks: [], index: -1 } });
});
afterEach(() => { vi.unstubAllGlobals(); localStorage.removeItem("mg.queue"); localStorage.removeItem("mg.queue.at"); });

async function playing() {
  renderApp(<><Page /><Clock /></>);
  act(() => music.play([T]));
  await waitFor(() => expect(FakeAudio.last?.src).toBe("/s"));
  await waitFor(() => expect(music.playing).toBe(true));
}

it("a passing second renders the clock, not every page that can play something", async () => {
  await playing();
  const before = renders;
  for (const s of [1, 2, 3]) at(s);
  expect(screen.getByText("at 3")).toBeTruthy();
  expect(renders).toBe(before);
});

it("skips relative to where the track is", async () => {
  await playing();
  at(50);
  act(() => music.seekBy(5));
  expect(FakeAudio.last.currentTime).toBe(55);
  act(() => music.seekBy(-100));
  expect(FakeAudio.last.currentTime).toBe(0);
});

it("keeps the position on its own while playing, and a reload comes back to it", async () => {
  await playing();
  const queue = localStorage.getItem("mg.queue");
  at(42);
  expect(localStorage.getItem("mg.queue")).toBe(queue);                 // the whole queue is not written again
  expect(localStorage.getItem("mg.queue.at")).toBe("42");
  renderApp(<Clock />);
  expect(screen.getAllByText("at 42").length).toBe(2);
});
