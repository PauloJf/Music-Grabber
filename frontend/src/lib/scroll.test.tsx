import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { Link, MemoryRouter, Route, Routes, useNavigate } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useScrollMemory } from "./scroll";

let y = 0;
const scrollTo = vi.fn((_x: number, top: number) => { y = top; window.dispatchEvent(new Event("scroll")); });
const scrollBy = (top: number) => { y = top; act(() => { window.dispatchEvent(new Event("scroll")); }); };

beforeEach(() => {
  y = 0; scrollTo.mockClear();
  Object.defineProperty(window, "scrollY", { configurable: true, get: () => y });
  vi.stubGlobal("scrollTo", scrollTo);
});
afterEach(() => vi.unstubAllGlobals());

function Shell() {
  useScrollMemory();
  const nav = useNavigate();
  return (
    <>
      <button onClick={() => nav(-1)}>Back</button>
      <Routes>
        <Route path="/artist" element={<Link to="/album">Album</Link>} />
        <Route path="/album" element={<p>Album page</p>} />
      </Routes>
    </>
  );
}

describe("scroll memory", () => {
  it("opens a new page at its top and goes Back to where the page was left", async () => {
    render(<MemoryRouter initialEntries={["/artist"]}><Shell /></MemoryRouter>);
    scrollBy(1234);
    await new Promise((r) => requestAnimationFrame(r));             // the spot is noted on the next frame
    fireEvent.click(screen.getByRole("link", { name: "Album" }));
    expect(y).toBe(0);                                              // a new page: its top
    scrollBy(300);
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    await waitFor(() => expect(y).toBe(1234));
    expect(scrollTo).toHaveBeenLastCalledWith(0, 1234);
  });
});
