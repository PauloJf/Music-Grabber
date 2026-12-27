import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import Layout from "./Layout";
import { ACTIVITY, STATUS, mockApi, renderApp } from "../test-utils";

afterEach(() => vi.unstubAllGlobals());

describe("layout + activity", () => {
  it("badges what waits for a review and shows the running download", async () => {
    mockApi({ "GET /api/status": STATUS, "GET /api/activity": { ...ACTIVITY, inbox: 2, active: [{ id: 1, status: "downloading", progress: 0.5, title: "Levitating", artist: "Dua Lipa" }] } });
    renderApp(<Layout><p>page</p></Layout>);
    expect(await screen.findByRole("button", { name: /1 downloading/i })).toBeTruthy();
    expect((await screen.findAllByText("2")).length).toBeGreaterThan(0);
    expect(screen.getAllByRole("link", { name: /downloads/i }).length).toBeGreaterThan(0);
  });

  it("tells what runs from what waits, leading with what runs", async () => {
    const job = (id: number, status: string, progress = 0) => ({ id, status, progress, title: `S${id}`, artist: "A" });
    mockApi({ "GET /api/status": STATUS, "GET /api/activity": { ...ACTIVITY, active: [job(9, "pending"), job(8, "pending"), job(1, "downloading", 0.42)] } });
    renderApp(<Layout><p>page</p></Layout>);
    const b = await screen.findByRole("button", { name: /1 downloading, 2 waiting/i });
    expect(b.querySelector<HTMLElement>(".ring")!.style.getPropertyValue("--p")).toBe("42");
    expect(document.title).toBe("Home - Music Grabber");
  });

  it("lights the Library tab on its artist and album pages", async () => {
    mockApi({ "GET /api/status": STATUS, "GET /api/activity": ACTIVITY });
    renderApp(<Layout><p>page</p></Layout>, { route: "/library/artists" });
    const lib = (await screen.findAllByRole("link", { name: /library/i }))[0];
    expect(lib.className).toContain("active");
    expect(screen.getAllByRole("link", { name: /^downloads/i })[0].className).not.toContain("active");
  });

  it("toasts the moment a download finishes", async () => {
    let call = 0;
    mockApi({ "GET /api/status": STATUS, "GET /api/activity": () => (++call < 2
      ? { ...ACTIVITY, active: [{ id: 1, status: "downloading", progress: 0.9, title: "Levitating", artist: "D" }] }
      : { ...ACTIVITY, recent: [{ id: 1, status: "done", title: "Levitating", artist: "D", updated_at: new Date().toISOString(), error: null }] }) });
    renderApp(<Layout><p>page</p></Layout>);
    await screen.findByRole("button", { name: /downloading/i });
    await waitFor(() => expect(screen.getByText("Downloaded Levitating")).toBeTruthy(), { timeout: 5000 });
  });

  it("a failure's Details opens Downloads inside the app (a page load would stop the music)", async () => {
    let call = 0;
    mockApi({ "GET /api/status": STATUS, "GET /api/activity": () => (++call < 2
      ? { ...ACTIVITY, active: [{ id: 1, status: "downloading", progress: 0.9, title: "Levitating", artist: "D" }] }
      : { ...ACTIVITY, recent: [{ id: 1, status: "failed", title: "Levitating", artist: "D", updated_at: new Date().toISOString(), error: "x" }] }) });
    renderApp(<Layout><p>page</p></Layout>);
    fireEvent.click(await screen.findByRole("button", { name: "Details" }, { timeout: 5000 }));
    await waitFor(() => expect(screen.getAllByRole("link", { name: /^downloads/i })[0].className).toContain("active"));
  });

  it("warns when Spotify isn't configured and when dry run is on", async () => {
    mockApi({ "GET /api/status": { ...STATUS, dry_run: true, spotify: { ...STATUS.spotify, configured: false, connected: false } }, "GET /api/activity": ACTIVITY });
    renderApp(<Layout><p>page</p></Layout>);
    await screen.findByText(/spotify isn't configured/i);
    expect(screen.getByText(/dry run is on/i)).toBeTruthy();
  });
});
