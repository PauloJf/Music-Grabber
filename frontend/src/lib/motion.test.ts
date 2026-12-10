import { afterEach, describe, expect, it, vi } from "vitest";
import { enter, reducedMotion } from "./motion";

afterEach(() => { vi.unstubAllGlobals(); });
const media = (reduce: boolean) => vi.stubGlobal("matchMedia", (q: string) => ({ matches: reduce && q.includes("reduce"), media: q }));

describe("motion", () => {
  it("is off without matchMedia and when the system asks for less motion", () => {
    vi.stubGlobal("matchMedia", undefined);
    expect(reducedMotion()).toBe(true);
    media(true);
    expect(reducedMotion()).toBe(true);
    media(false);
    expect(reducedMotion()).toBe(false);
  });

  it("animates a page in only when motion is allowed", () => {
    const el = document.createElement("div");
    const animate = vi.fn();
    (el as unknown as { animate: typeof animate }).animate = animate;
    media(true); enter(el);
    expect(animate).not.toHaveBeenCalled();
    media(false); enter(el);
    expect(animate).toHaveBeenCalledOnce();
  });
});
