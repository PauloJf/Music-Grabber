// Motion that CSS alone can't do (a page change, a closing screen). Off when the system asks for less motion, and off
// where there's no matchMedia (tests): then everything happens at once.
export const reducedMotion = () =>
  typeof window === "undefined" || typeof window.matchMedia !== "function" || window.matchMedia("(prefers-reduced-motion: reduce)").matches;

export const EASE = "cubic-bezier(.2,.7,.2,1)";

/** Fade and lift an element in, as a new page does. */
export function enter(el: Element | null, rise = 8, ms = 280): void {
  if (!el || reducedMotion() || typeof (el as HTMLElement).animate !== "function") return;
  (el as HTMLElement).animate([{ opacity: 0, transform: `translateY(${rise}px)` }, { opacity: 1, transform: "none" }],
    { duration: ms, easing: EASE });
}
