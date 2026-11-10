import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { tokenStore } from "../lib/api";
import { ACTIVITY, STATUS, mockApi, renderApp } from "../test-utils";

afterEach(() => vi.unstubAllGlobals());
const ME = { user: { id: 1, username: "paulo", role: "admin", prefs: {} }, via: "session" };
const fill = (label: RegExp | string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const bad = { status: 401, body: { error: "bad_credentials", message: "wrong username or password" } };

describe("login", () => {
  it("rejects a wrong password without storing anything", async () => {
    mockApi({ "GET /api/auth/state": { needs_setup: false }, "POST /api/auth/login": bad });
    renderApp(<App />, { token: "" });
    await screen.findByText(/sign in to continue/i);
    fill("Username", "paulo"); fill("Password", "nope");
    fireEvent.click(screen.getByRole("button", { name: /^sign in$/i }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/wrong username or password/);
    expect(tokenStore.get()).toBe("");
  });

  it("signs in with username and password and lands on Discover", async () => {
    const calls = mockApi({ "GET /api/auth/state": { needs_setup: false }, "POST /api/auth/login": { token: "sess-123", user: ME.user },
      "GET /api/status": STATUS, "GET /api/activity": ACTIVITY, "GET /api/me": ME });
    renderApp(<App />, { token: "" });
    await screen.findByText(/sign in to continue/i);
    fill("Username", "  paulo "); fill("Password", "a long password");
    fireEvent.click(screen.getByRole("button", { name: /^sign in$/i }));
    await screen.findByRole("searchbox", { name: /search deezer/i });
    expect(tokenStore.get()).toBe("sess-123");
    expect(calls.find((c) => c.path === "/api/auth/login")?.body).toEqual({ username: "paulo", password: "a long password" });
  });

  it("can fall back to the API token", async () => {
    mockApi({ "GET /api/auth/state": { needs_setup: false }, "GET /api/status": STATUS, "GET /api/activity": ACTIVITY });
    renderApp(<App />, { token: "" });
    await screen.findByText(/sign in to continue/i);
    fireEvent.click(screen.getByRole("button", { name: /api token instead/i }));
    fill(/api token/i, "  good-token  ");
    fireEvent.click(screen.getByRole("button", { name: /^sign in$/i }));
    await screen.findByRole("searchbox", { name: /search deezer/i });
    expect(tokenStore.get()).toBe("good-token");
  });

  it("first run: creates the admin with the API token, checking the passwords match", async () => {
    const calls = mockApi({ "GET /api/auth/state": { needs_setup: true }, "POST /api/auth/setup": { token: "sess-1", user: ME.user },
      "GET /api/status": STATUS, "GET /api/activity": ACTIVITY, "GET /api/me": ME });
    renderApp(<App />, { token: "" });
    await screen.findByText(/create the first account/i);
    fill("Username", "paulo"); fill(/^Password/, "a long password"); fill("Repeat password", "different one!"); fill(/api token/i, "tok");
    fireEvent.click(screen.getByRole("button", { name: /create account/i }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/differ/);
    expect(calls.some((c) => c.path === "/api/auth/setup")).toBe(false);
    fill("Repeat password", "a long password");
    fireEvent.click(screen.getByRole("button", { name: /create account/i }));
    await screen.findByRole("searchbox", { name: /search deezer/i });
    expect(calls.find((c) => c.path === "/api/auth/setup")?.body).toEqual({ username: "paulo", password: "a long password", api_token: "tok" });
  });

  it("returns to the login when the session stops working", async () => {
    const no = { status: 401, body: { error: "unauthorized", message: "x" } };
    mockApi({ "GET /api/status": no, "GET /api/activity": no, "GET /api/me": no, "GET /api/auth/state": { needs_setup: false } });
    renderApp(<App />);
    await waitFor(() => expect(screen.getByLabelText("Username")).toBeTruthy());
    expect(tokenStore.get()).toBe("");
  });
});

describe("single sign-on from BPM Tagger", () => {
  const TOKEN_URL = "/api/ecosystem/token?aud=music-grabber";

  it("trades the BPM Tagger session for a session here and shows the app", async () => {
    const calls = mockApi({ "GET /api/auth/state": { needs_setup: false, sso: true }, [`GET ${TOKEN_URL}`]: { token: "v1.abc.def", expires_in: 60 },
      "POST /api/auth/sso": { token: "sso-sess", user: ME.user }, "GET /api/status": STATUS, "GET /api/activity": ACTIVITY, "GET /api/me": ME });
    renderApp(<App />, { token: "" });
    await screen.findByRole("searchbox", { name: /search deezer/i });
    expect(tokenStore.get()).toBe("sso-sess");
    expect(calls.filter((c) => c.path === TOKEN_URL)).toHaveLength(1);
    expect(calls.find((c) => c.path === "/api/auth/sso")?.body).toEqual({ token: "v1.abc.def" });
    const init = (fetch as unknown as { mock: { calls: [string, RequestInit][] } }).mock.calls.find(([p]) => p === TOKEN_URL)?.[1];
    expect(init?.credentials).toBe("same-origin");
  });

  it.each([401, 404])("falls back to the login form when the token endpoint answers %i", async (status) => {
    const calls = mockApi({ "GET /api/auth/state": { needs_setup: false, sso: true }, [`GET ${TOKEN_URL}`]: { status, body: { error: "x" } } });
    renderApp(<App />, { token: "" });
    await screen.findByText(/signed in to bpm tagger\? reload to continue/i);
    await waitFor(() => expect(calls.some((c) => c.path === TOKEN_URL)).toBe(true));
    expect(screen.getByLabelText("Username")).toBeTruthy();
    expect(calls.some((c) => c.path === "/api/auth/sso")).toBe(false);
    expect(calls.filter((c) => c.path === TOKEN_URL)).toHaveLength(1);
    expect(tokenStore.get()).toBe("");
  });

  it("falls back to the login form when the exchange is refused, without trying again", async () => {
    const calls = mockApi({ "GET /api/auth/state": { needs_setup: false, sso: true }, [`GET ${TOKEN_URL}`]: { token: "v1.abc.def" },
      "POST /api/auth/sso": { status: 401, body: { error: "invalid_token", message: "x" } } });
    renderApp(<App />, { token: "" });
    await waitFor(() => expect(calls.some((c) => c.path === "/api/auth/sso")).toBe(true));
    await screen.findByText(/sign in to continue/i);
    await new Promise((r) => setTimeout(r, 20));
    expect(calls.filter((c) => c.path === TOKEN_URL)).toHaveLength(1);
    expect(tokenStore.get()).toBe("");
  });

  it("never asks BPM Tagger when single sign-on is off", async () => {
    const calls = mockApi({ "GET /api/auth/state": { needs_setup: false, sso: false } });
    renderApp(<App />, { token: "" });
    await screen.findByText(/sign in to continue/i);
    await new Promise((r) => setTimeout(r, 20));
    expect(calls.some((c) => c.path.startsWith("/api/ecosystem/"))).toBe(false);
    expect(screen.queryByText(/signed in to bpm tagger/i)).toBeNull();
  });
});
