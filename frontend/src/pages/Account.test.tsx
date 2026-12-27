import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { ACTIVITY, STATUS, mockApi, renderApp } from "../test-utils";

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); document.documentElement.removeAttribute("data-theme"); });
const user = (role: string, prefs = {}) => ({ user: { id: 1, username: "paulo", role, prefs, last_login: new Date().toISOString() }, via: "session" });
const base = { "GET /api/status": STATUS, "GET /api/activity": ACTIVITY };
const SETTINGS = { "GET /api/settings": { settings: {}, editable: {} } };
const fill = (label: RegExp | string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

describe("account", () => {
  it("applies the saved theme and saves a new one", async () => {
    const calls = mockApi({ ...base, "GET /api/me": user("admin", { theme: "dark" }), "GET /api/users": { users: [] }, "PATCH /api/me/prefs": { ok: true, prefs: {} } });
    renderApp(<App />, { route: "/account" });
    await screen.findByRole("heading", { name: "paulo" });
    await waitFor(() => expect(document.documentElement.getAttribute("data-theme")).toBe("dark"));
    fireEvent.change(screen.getByLabelText("Theme"), { target: { value: "light" } });
    await waitFor(() => expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ theme: "light" }));
  });

  it("changes the password only when the two new ones match", async () => {
    const calls = mockApi({ ...base, "GET /api/me": user("user"), "POST /api/me/password": { ok: true } });
    renderApp(<App />, { route: "/account" });
    await screen.findByRole("heading", { name: "paulo" });
    fill(/^Current password/, "old password!!"); fill(/^New password/, "new password!!"); fill("Repeat new password", "typo password");
    fireEvent.click(screen.getByRole("button", { name: /change password/i }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/differ/);
    expect(calls.some((c) => c.path === "/api/me/password")).toBe(false);
    fill("Repeat new password", "new password!!");
    fireEvent.click(screen.getByRole("button", { name: /change password/i }));
    await screen.findByText(/other devices were signed out/i);
    expect(calls.find((c) => c.path === "/api/me/password")?.body).toEqual({ current: "old password!!", new: "new password!!" });
  });

  it("regular users get no People section and no Settings tab", async () => {
    mockApi({ ...base, "GET /api/me": user("user") });
    renderApp(<App />, { route: "/account" });
    await screen.findByRole("heading", { name: "paulo" });
    expect(screen.queryByText("People")).toBeNull();
    await waitFor(() => expect(screen.queryAllByRole("link", { name: "Settings" })).toHaveLength(0));
  });

  it("admins manage people: add and list", async () => {
    const users = [{ id: 1, username: "paulo", role: "admin", prefs: {} }, { id: 2, username: "bob", role: "user", prefs: {}, last_login: null }];
    const calls = mockApi({ ...base, ...SETTINGS, "GET /api/me": user("admin"), "GET /api/users": { users }, "POST /api/users": { user: users[1] } });
    renderApp(<App />, { route: "/settings" });
    await screen.findByText("bob");
    expect(screen.getByRole("button", { name: "Make admin" })).toBeTruthy();       // only for the other person
    fill("Username", "carol"); fill(/^Temporary password/, "temporary-pass");
    fireEvent.click(screen.getByRole("button", { name: /add person/i }));
    await screen.findByText("Account created");
    expect(calls.find((c) => c.method === "POST" && c.path === "/api/users")?.body).toEqual({ username: "carol", password: "temporary-pass", role: "user" });
  });

  it("admins pick each person's BPM Tagger account once the link is set up", async () => {
    const users = [{ id: 1, username: "paulo", role: "admin", prefs: {} },
      { id: 2, username: "bob", role: "user", prefs: {}, tagger_account: "bobby", tagger_source: "library_login" }];
    const link = { configured: true, error: null, status: { claims: { pending: 3 }, last_run: null, last_error: "" },
      accounts: [{ owner: "admin", username: "admin", role: "admin", enabled: true, whole_pool: true },
        { owner: "player:4", username: "robert", role: "member", enabled: true, whole_pool: false }] };
    const calls = mockApi({ ...base, ...SETTINGS, "GET /api/me": user("admin"), "GET /api/users": { users },
      "GET /api/users/tagger-accounts": { status: 200, body: link }, "PATCH /api/users/2": { user: users[1] } });
    renderApp(<App />, { route: "/settings" });
    const pick = await screen.findByLabelText("BPM Tagger account for bob") as HTMLSelectElement;
    expect(within(pick).getByText("bobby (their library login)")).toBeTruthy();
    expect(within(pick).getByText("admin")).toBeTruthy();                      // BPM Tagger's admin has a library too
    expect(screen.getByText(/3 waiting for BPM Tagger/)).toBeTruthy();
    fireEvent.change(pick, { target: { value: "robert" } });
    await waitFor(() => expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ tagger_account: "robert" }));
  });

  it("hides the BPM Tagger picker until the link is set up", async () => {
    mockApi({ ...base, ...SETTINGS, "GET /api/me": user("admin"), "GET /api/users": { users: [{ id: 2, username: "bob", role: "user", prefs: {} }] },
      "GET /api/users/tagger-accounts": { status: 200, body: { configured: false, accounts: [], error: null, status: null } } });
    renderApp(<App />, { route: "/settings" });
    await screen.findByText("bob");
    expect(screen.queryByLabelText("BPM Tagger account for bob")).toBeNull();
  });

  it("admins create an API key and see it once", async () => {
    const keys = [{ id: 1, name: "BPM Tagger", scopes: ["request"], last_used_at: null, revoked_at: null }];
    const calls = mockApi({ ...base, ...SETTINGS, "GET /api/me": user("admin"), "GET /api/users": { users: [] }, "GET /api/keys": { keys },
      "POST /api/keys": { key: keys[0], token: "mgk_secret-value" } });
    renderApp(<App />, { route: "/settings" });
    await screen.findByText("BPM Tagger");
    fill("Name", "Other app");
    fireEvent.click(screen.getByRole("switch", { name: "Check the library" }));
    fireEvent.click(screen.getByRole("button", { name: /create key/i }));
    await screen.findByText(/mgk_secret-value/);
    expect(calls.find((c) => c.method === "POST" && c.path === "/api/keys")?.body).toEqual({ name: "Other app", scopes: ["request", "library"] });
  });

  it("admins find People and API keys on Settings, not on Account", async () => {
    mockApi({ ...base, "GET /api/me": user("admin") });
    renderApp(<App />, { route: "/account" });
    await screen.findByRole("heading", { name: "paulo" });
    expect(screen.getByRole("link", { name: "Open Settings" }).getAttribute("href")).toBe("/settings");
    expect(screen.queryByRole("heading", { name: "People" })).toBeNull();
  });

  it("the API token session explains it has no profile", async () => {
    mockApi({ ...base, "GET /api/me": { user: { id: null, username: "api-token", role: "admin", prefs: {} }, via: "token" }, "GET /api/users": { users: [] } });
    renderApp(<App />, { route: "/account" });
    await screen.findByText(/no personal profile/i);
    expect(screen.queryByLabelText("Theme")).toBeNull();
  });

  it("saves a Navidrome login without ever showing the password back", async () => {
    const saved = { url: "", username: "ana", password_set: true, default_url: "http://nd:4533", updated_at: "2026-12-09T10:00:00Z" };
    const calls = mockApi({ ...base, "GET /api/me": user("user"),
      "GET /api/me/navidrome": { url: "", username: "", password_set: false, default_url: "http://nd:4533", updated_at: null },
      "PUT /api/me/navidrome": (c: { body?: { password?: string } }) => c.body?.password === "wrong" ? { status: 400, body: { error: "bad_login", message: "Navidrome rejected that user name or password" } } : { ok: true, ...saved },
      "DELETE /api/me/navidrome": { ok: true, url: "", username: "", password_set: false, default_url: "http://nd:4533" } });
    renderApp(<App />, { route: "/account" });
    await screen.findByText(/this installation's server, http:\/\/nd:4533/);
    fill("Navidrome user name", "ana"); fill("Navidrome password", "wrong");
    const nd = () => within(screen.getByRole("form", { name: "Your Navidrome login" }));
    fireEvent.click(nd().getByRole("button", { name: "Save" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/rejected/);
    fill("Navidrome password", "ana-pw");
    fireEvent.click(nd().getByRole("button", { name: "Save" }));
    await screen.findByText("Navidrome login saved");
    expect(calls.filter((c) => c.method === "PUT").at(-1)?.body).toEqual({ url: "", username: "ana", password: "ana-pw" });
    expect((screen.getByLabelText("Navidrome password") as HTMLInputElement).value).toBe("");
  });

  it("tests a Navidrome login without saving it", async () => {
    const calls = mockApi({ ...base, "GET /api/me": user("user"),
      "GET /api/me/navidrome": { url: "", username: "", password_set: false, default_url: "http://nd:4533", updated_at: null },
      "POST /api/me/navidrome/test": { ok: true, server: "http://nd:4533", type: "navidrome", version: "0.53.3" } });
    renderApp(<App />, { route: "/account" });
    await screen.findByText(/this installation's server, http:\/\/nd:4533/);
    const nd = () => within(screen.getByRole("form", { name: "Your Navidrome login" }));
    expect((nd().getByRole("button", { name: "Test" }) as HTMLButtonElement).disabled).toBe(true);
    fill("Navidrome user name", "ana"); fill("Navidrome password", "ana-pw");
    fireEvent.click(nd().getByRole("button", { name: "Test" }));
    await screen.findByText("Signed in to http://nd:4533 (navidrome 0.53.3). Not saved yet.");
    expect(calls.find((c) => c.method === "POST" && c.path === "/api/me/navidrome/test")?.body).toEqual({ url: "", username: "ana", password: "ana-pw" });
    expect(calls.some((c) => c.method === "PUT")).toBe(false);
  });
});
