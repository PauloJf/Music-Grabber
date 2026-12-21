import { act, cleanup, fireEvent, render, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { tokenStore } from "../lib/api";
import { coverExpired, coverName, forgetCovers } from "../lib/covers";
import { mockApi } from "../test-utils";
import { Cover } from "./ui";

const later = Math.floor(Date.now() / 1000) + 3600;
const link = (name: string, exp: number, sig = "s") => `/api/library/cover/${name}?exp=${exp}&sig=${sig}`;
const img = (c: HTMLElement) => c.querySelector("img");

beforeEach(() => { forgetCovers(); tokenStore.set("t".repeat(20)); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("library cover links", () => {
  it("knows its own links and when they have expired", () => {
    expect(coverName(link("abc", later))).toBe("abc");
    expect(coverName("https://cdn-images.dzcdn.net/x.jpg")).toBe("");
    expect(coverExpired(link("abc", later))).toBe(false);
    expect(coverExpired(link("abc", 1))).toBe(true);
    expect(coverExpired(link("abc", Math.floor(Date.now() / 1000) + 10))).toBe(true);     // about to expire
    expect(coverExpired("https://cdn-images.dzcdn.net/x.jpg")).toBe(false);
  });
});

describe("Cover", () => {
  it("signs an expired link again before showing it (a queue kept in the browser outlives it)", async () => {
    const calls = mockApi({ "GET /api/library/cover-link/abc": { cover_url: link("abc", later, "new") } });
    const { container } = render(<Cover src={link("abc", 1)} name="Future Nostalgia" />);
    await waitFor(() => expect(img(container)?.getAttribute("src")).toBe(link("abc", later, "new")));
    expect(calls.map((c) => c.path)).toEqual(["/api/library/cover-link/abc"]);
  });

  it("signs again once when a fresh-looking link is refused, then gives up for the placeholder", async () => {
    mockApi({ "GET /api/library/cover-link/abc": { cover_url: link("abc", later, "new") } });
    const { container } = render(<Cover src={link("abc", later)} name="Future Nostalgia" />);
    act(() => { fireEvent.error(img(container)!); });
    await waitFor(() => expect(img(container)?.getAttribute("src")).toBe(link("abc", later, "new")));
    act(() => { fireEvent.error(img(container)!); });
    expect(img(container)).toBeNull();
    expect(container.textContent).toBe("F");
  });

  it("does not keep the next track's cover blank after one failed", () => {
    mockApi({});
    const deezer = (n: number) => `https://cdn-images.dzcdn.net/images/cover/${n}/250x250.jpg`;
    const { container, rerender } = render(<Cover src={deezer(1)} name="One" />);
    act(() => { fireEvent.error(img(container)!); });
    expect(img(container)).toBeNull();
    rerender(<Cover src={deezer(2)} name="Two" />);
    expect(img(container)?.getAttribute("src")).toBe(deezer(2));
  });
});
