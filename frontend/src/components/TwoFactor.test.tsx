import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { ACTIVITY, STATUS, mockApi, renderApp } from "../test-utils";

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });
const me = (two_factor: object) => ({ user: { id: 1, username: "paulo", role: "user", prefs: {}, two_factor }, via: "session" });
const base = { "GET /api/status": STATUS, "GET /api/activity": ACTIVITY };
const CODES = ["abcde-fghjk", "mnpqr-stuvw"];

describe("two-step sign-in on the account", () => {
  it("turns on: password, QR code and key, a code to confirm, then the recovery codes once", async () => {
    let state: object = { on: false, recovery_left: 0 };
    const calls = mockApi({ ...base, "GET /api/me": () => me(state), "POST /api/me/2fa": { secret: "ABCDEFGH", uri: "otpauth://totp/Music%20Grabber%3Apaulo?secret=ABCDEFGH" },
      "POST /api/me/2fa/confirm": () => { state = { on: true, recovery_left: 10 }; return { recovery_codes: CODES }; } });
    renderApp(<App />, { route: "/account" });
    fireEvent.click(await screen.findByRole("button", { name: "Turn on two-step sign-in" }));
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "a long password" } });
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    await screen.findByRole("img", { name: /QR code/ });
    expect(screen.getByText("ABCD EFGH")).toBeTruthy();
    const code = screen.getByLabelText(/^Code/) as HTMLInputElement;
    expect([code.name, code.autocomplete]).toEqual(["totp", "one-time-code"]);
    fireEvent.change(code, { target: { value: " 123 456 " } });
    fireEvent.click(screen.getByRole("button", { name: "Turn on" }));
    await screen.findByText("abcde-fghjk");
    expect(calls.filter((c) => c.method === "POST").map((c) => c.body)).toEqual([{ password: "a long password" }, { code: "123 456" }]);
    expect(screen.queryByRole("img", { name: /QR code/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "I have saved them" }));
    await screen.findByText("On, with 10 recovery codes left.");
    expect(screen.queryByText("abcde-fghjk")).toBeNull();
  });

  it("turns off with the password and a code, and says why when it is refused", async () => {
    const calls = mockApi({ ...base, "GET /api/me": me({ on: true, recovery_left: 1 }), "POST /api/me/2fa/off": { status: 403, body: { error: "bad_code", message: "that code isn't right" } } });
    renderApp(<App />, { route: "/account" });
    await screen.findByText(/Only 1 recovery code left/);
    fireEvent.click(screen.getByRole("button", { name: "Turn off" }));
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "pw" } });
    fireEvent.change(screen.getByLabelText(/^Code/), { target: { value: "111111" } });
    fireEvent.click(screen.getByRole("button", { name: "Turn off" }));
    await screen.findByText("That code isn't right");
    expect(calls.find((c) => c.path === "/api/me/2fa/off")?.body).toEqual({ password: "pw", code: "111111" });
  });

  it("an administrator can turn it off for someone who lost their phone", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const users = [{ id: 1, username: "paulo", role: "admin", prefs: {} }, { id: 2, username: "bob", role: "user", prefs: {}, last_login: null, two_factor: { on: true } }];
    const calls = mockApi({ ...base, "GET /api/me": { user: users[0], via: "session" }, "GET /api/settings": { settings: {}, editable: {} }, "GET /api/users": { users }, "PATCH /api/users/2": { user: users[1] } });
    renderApp(<App />, { route: "/settings" });
    fireEvent.click(await screen.findByRole("button", { name: "Turn off two-step sign-in" }));
    await waitFor(() => expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ two_factor: false }));
  });
});
