// Motion that CSS alone can't do (a closing screen). Off when the system asks for less motion, and off where there's no
// matchMedia (tests): then everything happens at once.
export const reducedMotion = () =>
  typeof window === "undefined" || typeof window.matchMedia !== "function" || window.matchMedia("(prefers-reduced-motion: reduce)").matches;
