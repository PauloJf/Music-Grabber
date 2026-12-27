import { fireEvent, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import Menu, { MenuItem } from "./Menu";
import { renderApp } from "../test-utils";

describe("a menu", () => {
  it("takes the focus, moves with the arrows, and gives the focus back on Escape", () => {
    renderApp(<Menu label="More for X">{() => <><MenuItem onClick={vi.fn()}>One</MenuItem><MenuItem onClick={vi.fn()} disabled>Two</MenuItem><MenuItem onClick={vi.fn()}>Three</MenuItem></>}</Menu>);
    const b = screen.getByRole("button", { name: "More for X" });
    fireEvent.click(b);
    const menu = screen.getByRole("menu"), on = () => document.activeElement?.textContent;
    expect(menu.style.visibility).toBe("");                 // a browser gives no focus to what is hidden (jsdom would)
    expect(on()).toBe("One");
    fireEvent.keyDown(menu, { key: "ArrowDown" }); expect(on()).toBe("Three");
    fireEvent.keyDown(menu, { key: "ArrowDown" }); expect(on()).toBe("One");
    fireEvent.keyDown(menu, { key: "End" }); expect(on()).toBe("Three");
    fireEvent.keyDown(menu, { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(b);
  });
});
