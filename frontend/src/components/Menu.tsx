import { useCallback, useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Link } from "react-router-dom";
import { More } from "./icons";

export interface MenuApi { close: () => void; /** Put something else in the same menu (picking a playlist). */ show: (view: ReactNode) => void }

/** What can take the focus: without the items hidden at this screen size. */
const focusable = (box: HTMLElement | null, what: string) => [...(box?.querySelectorAll<HTMLElement>(what) ?? [])].filter((e) => getComputedStyle(e).display !== "none");

/** The less used actions of a row or a page, behind three dots. It opens in a layer of its own, so nothing cuts it off;
 *  arrows move, Escape closes and gives the focus back. */
export default function Menu({ label, small = true, children }: { label: string; small?: boolean; children: (m: MenuApi) => ReactNode }) {
  const [open, setOpen] = useState(false);
  const [view, setView] = useState<ReactNode>(null);
  const [at, setAt] = useState<{ left: number; top: number } | null>(null);
  const button = useRef<HTMLButtonElement>(null), box = useRef<HTMLDivElement>(null);
  const close = useCallback(() => { setOpen(false); setView(null); setAt(null); }, []);
  const place = useCallback(() => {
    const b = button.current?.getBoundingClientRect(), m = box.current;
    if (!b || !m) return;
    const w = m.offsetWidth, h = m.offsetHeight, below = b.bottom + 6;
    setAt({ left: Math.max(8, Math.min(window.innerWidth - w - 8, b.right - w)), top: below + h > window.innerHeight - 8 && b.top - h - 6 > 8 ? b.top - h - 6 : Math.max(8, Math.min(below, window.innerHeight - h - 8)) });
  }, []);
  useLayoutEffect(() => {
    if (!open) return;
    place();                                   // (unplaced it is see-through, not hidden: something hidden can't take the focus)
    focusable(box.current, "input, button, a")[0]?.focus({ preventScroll: true });
  }, [open, view, place]);
  useEffect(() => {
    if (!open) return;
    const away = (e: Event) => { const t = e.target as Node; if (!box.current?.contains(t) && !button.current?.contains(t)) close(); };
    document.addEventListener("pointerdown", away);
    window.addEventListener("resize", place); window.addEventListener("scroll", place, true);
    return () => { document.removeEventListener("pointerdown", away); window.removeEventListener("resize", place); window.removeEventListener("scroll", place, true); };
  }, [open, close, place]);
  const keys = (e: KeyboardEvent) => {
    if (e.key === "Tab") { close(); return; }
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); button.current?.focus(); return; }
    if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(e.key)) { e.stopPropagation(); return; }
    e.preventDefault(); e.stopPropagation();
    const items = focusable(box.current, "input, button:not(:disabled), a");
    const i = items.indexOf(document.activeElement as HTMLElement);
    items[e.key === "Home" ? 0 : e.key === "End" ? items.length - 1 : (i + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length]?.focus();
  };
  return (
    <>
      <button ref={button} type="button" className={`btn quiet icon ${small ? "sm" : ""}`} aria-label={label} aria-haspopup="menu" aria-expanded={open} onClick={() => (open ? close() : setOpen(true))}><More /></button>
      {open && createPortal(
        <div ref={box} className="menu" role="menu" aria-label={label} onKeyDown={keys} style={at ?? { left: 0, top: 0, opacity: 0 }}>{view ?? children({ close, show: setView })}</div>, document.body)}
    </>
  );
}

export function MenuItem({ onClick, danger, disabled, className = "", children }: { className?: string; onClick: () => void; danger?: boolean; disabled?: boolean; children: ReactNode }) {
  return <button type="button" role="menuitem" className={`${danger ? "danger" : ""} ${className}`} disabled={disabled} onClick={onClick}>{children}</button>;
}
export function MenuLink({ to, onClick, children }: { to: string; onClick?: () => void; children: ReactNode }) {
  return <Link role="menuitem" to={to} onClick={onClick}>{children}</Link>;
}
