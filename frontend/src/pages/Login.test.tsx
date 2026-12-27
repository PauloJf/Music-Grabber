import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { tokenStore } from "../lib/api";
import { ACTIVITY, STATUS, mockApi, renderApp, type Call } from "../test-utils";

afterEach(() => vi.unstubAllGlobals());
const ME = { user: { id: 1, username: "paulo", role: "admin", prefs: {} }, via: "session" };
const fill = (label: RegExp | string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const bad = { status: 401, body: { error: "bad_credentials", message: "wrong username or password" } };

const NO_SUGGEST = { enabled: false, gaps_enabled: false, artists_enabled: false, new: { releases: [], total: 0 }, gaps: [], artists: [] };

describe("login", () => {
  it("rejects a wrong password without storing anything", async () => {
    mockApi({ "GET /api/auth/state": { needs_setup: false }, "POST /api/auth/login": bad });
    renderApp(<App />, { token: "" });
    await screen.findByText(/sign in to find and play/i);
    fill("Username", "paulo"); fill("Password", "nope");
    fireEvent.click(screen.getByRole("button", { name: /^sign in$/i }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/Wrong username or password/);
    expect(tokenStore.get()).toBe("");
  });

  it("signs in with username and password and lands on Search", async () => {
    const calls = mockApi({ "GET /api/auth/state": { needs_setup: false }, "POST /api/auth/login": { token: "sess-123", user: ME.user },
      "GET /api/status": STATUS, "GET /api/activity": ACTIVITY, "GET /api/suggest": NO_SUGGEST, "GET /api/me": ME });
    renderApp(<App />, { token: "" });
    await screen.findByText(/sign in to find and play/i);
    fill("Username", "  paulo "); fill("Password", "a long password");
    fireEvent.click(screen.getByRole("button", { name: /^sign in$/i }));
    await screen.findByRole("searchbox", { name: /song, artist or album/i });
    expect(tokenStore.get()).toBe("sess-123");
    expect(calls.find((c) => c.path === "/api/auth/login")?.body).toEqual({ username: "paulo", password: "a long password" });
  });

  it("can fall back to the API token", async () => {
    mockApi({ "GET /api/auth/state": { needs_setup: false }, "GET /api/status": STATUS, "GET /api/activity": ACTIVITY, "GET /api/suggest": NO_SUGGEST });
    renderApp(<App />, { token: "" });
    await screen.findByText(/sign in to find and play/i);
    fireEvent.click(screen.getByRole("button", { name: /api token instead/i }));
    fill(/api token/i, "  good-token  ");
    fireEvent.click(screen.getByRole("button", { name: /^sign in$/i }));
    await screen.findByRole("searchbox", { name: /song, artist or album/i });
    expect(tokenStore.get()).toBe("good-token");
  });

  it("first run: creates the admin with the API token, checking the passwords match", async () => {
    const calls = mockApi({ "GET /api/auth/state": { needs_setup: true }, "POST /api/auth/setup": { token: "sess-1", user: ME.user },
      "GET /api/status": STATUS, "GET /api/activity": ACTIVITY, "GET /api/suggest": NO_SUGGEST, "GET /api/me": ME });
    renderApp(<App />, { token: "" });
    await screen.findByText(/create the first account/i);
    fill("Username", "paulo"); fill(/^Password/, "a long password"); fill("Repeat password", "different one!"); fill(/api token/i, "tok");
    fireEvent.click(screen.getByRole("button", { name: /create account/i }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/differ/);
    expect(calls.some((c) => c.path === "/api/auth/setup")).toBe(false);
    fill("Repeat password", "a long password");
    fireEvent.click(screen.getByRole("button", { name: /create account/i }));
    await screen.findByRole("searchbox", { name: /song, artist or album/i });
    expect(calls.find((c) => c.path === "/api/auth/setup")?.body).toEqual({ username: "paulo", password: "a long password", api_token: "tok" });
  });

  it("is a form password managers understand, and sends what they filled in without telling the page", async () => {
    const calls = mockApi({ "GET /api/auth/state": { needs_setup: false }, "POST /api/auth/login": bad });
    renderApp(<App />, { token: "" });
    const user = await screen.findByLabelText("Username") as HTMLInputElement, pass = screen.getByLabelText("Password") as HTMLInputElement;
    expect([user.id, user.name, user.autocomplete]).toEqual(["username", "username", "username"]);
    expect([pass.id, pass.name, pass.type, pass.autocomplete]).toEqual(["password", "password", "password", "current-password"]);
    expect(user.form).toBe(pass.form);
    expect((screen.getByRole("button", { name: /^sign in$/i }) as HTMLButtonElement).type).toBe("submit");
    user.value = "paulo"; pass.value = "from the vault";                         // no input event: some fill like this
    fireEvent.click(screen.getByRole("button", { name: /^sign in$/i }));
    await waitFor(() => expect(calls.find((c) => c.path === "/api/auth/login")?.body).toEqual({ username: "paulo", password: "from the vault" }));
    await screen.findByRole("alert");
    fireEvent.click(screen.getByRole("button", { name: /api token instead/i }));
    const token = screen.getByLabelText("API token") as HTMLInputElement;
    expect(token.value).toBe("");                                                // the password isn't carried over
    expect([token.autocomplete, token.hasAttribute("data-bwignore")]).toEqual(["off", true]);
  });

  it("returns to the login when the session stops working", async () => {
    const no = { status: 401, body: { error: "unauthorized", message: "x" } };
    mockApi({ "GET /api/status": no, "GET /api/activity": no, "GET /api/me": no, "GET /api/auth/state": { needs_setup: false } });
    renderApp(<App />);
    await waitFor(() => expect(screen.getByLabelText("Username")).toBeTruthy());
    expect(tokenStore.get()).toBe("");
  });

  const needsCode = (good: string) => (c: Call) => { const b = c.body as { code?: string };
    return !b.code ? { status: 401, body: { error: "code_needed", message: "enter the code from your authenticator app" } }
      : b.code === good ? { status: 200, body: { token: "sess-2", user: ME.user } } : { status: 401, body: { error: "bad_code", message: "that code isn't right" } }; };

  it("asks for the code when the account wants one, in a field password managers fill", async () => {
    const calls = mockApi({ "GET /api/auth/state": { needs_setup: false }, "POST /api/auth/login": needsCode("123456"),
      "GET /api/status": STATUS, "GET /api/activity": ACTIVITY, "GET /api/suggest": NO_SUGGEST, "GET /api/me": ME });
    renderApp(<App />, { token: "" });
    fireEvent.change(await screen.findByLabelText("Username"), { target: { value: "paulo" } }); fill("Password", "a long password");
    fireEvent.click(screen.getByRole("button", { name: /^sign in$/i }));
    const code = await screen.findByLabelText("Code") as HTMLInputElement;
    expect(screen.queryByRole("alert")).toBeNull();                              // the password was right: no error
    expect([code.id, code.name, code.autocomplete, code.inputMode]).toEqual(["totp", "totp", "one-time-code", "numeric"]);
    code.value = "000000";
    fireEvent.click(screen.getByRole("button", { name: /^sign in$/i }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/isn't right/);
    (screen.getByLabelText("Code") as HTMLInputElement).value = "123456";        // filled in without an event
    fireEvent.click(screen.getByRole("button", { name: /^sign in$/i }));
    await screen.findByRole("searchbox", { name: /song, artist or album/i });
    expect(tokenStore.get()).toBe("sess-2");
    expect(calls.filter((c) => c.path === "/api/auth/login").pop()?.body).toEqual({ username: "paulo", password: "a long password", code: "123456" });
  });

  it("takes a recovery code instead, and can go back", async () => {
    const calls = mockApi({ "GET /api/auth/state": { needs_setup: false }, "POST /api/auth/login": needsCode("abcde-fghjk") });
    renderApp(<App />, { token: "" });
    fireEvent.change(await screen.findByLabelText("Username"), { target: { value: "paulo" } }); fill("Password", "a long password");
    fireEvent.click(screen.getByRole("button", { name: /^sign in$/i }));
    fireEvent.click(await screen.findByRole("button", { name: "Use a recovery code" }));
    const field = screen.getByLabelText("Recovery code") as HTMLInputElement;
    expect(field.hasAttribute("data-bwignore")).toBe(true);
    fireEvent.change(field, { target: { value: "wrong-codes" } });
    fireEvent.click(screen.getByRole("button", { name: /^sign in$/i }));
    await screen.findByRole("alert");
    expect((calls.filter((c) => c.path === "/api/auth/login").pop()?.body as { code: string }).code).toBe("wrong-codes");
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect((await screen.findByLabelText("Password") as HTMLInputElement).value).toBe("");
  });
});
