/** The pieces every page is built from (docs/ui.md). Song rows are in rows.tsx, tiles in tiles.tsx, menus in Menu.tsx. */
import { useState, type ReactNode } from "react";
import { Link, NavLink } from "react-router-dom";
import { errorText } from "../lib/api";
import { coverName, resignCover, useFreshCover } from "../lib/covers";
import { showActiveTab } from "../lib/hooks";
import { Back, Search, X } from "./icons";

/** Catalogue ids say where they are from: a bare number is Deezer's. */
export const isDeezerId = (id: string) => /^\d+$/.test(id);

export function Cover({ src, name, size = "", round = false }: { src?: string; name: string; size?: "lg" | "xl" | ""; round?: boolean }) {
  // Keyed by the picture: a cover that failed must not keep the next track's (the player bar stays mounted) blank.
  return <CoverOf key={src ?? ""} src={src} name={name} cls={`cover ${size} ${round ? "round" : ""}`} />;
}

function CoverOf({ src, name, cls }: { src?: string; name: string; cls: string }) {
  const current = useFreshCover(src);
  const [again, setAgain] = useState<string | null>(null);   // signed again after the link was refused
  const [bad, setBad] = useState(false);
  const url = again ?? current;
  const failed = () => {
    if (again === null && url && coverName(url)) resignCover(url, true).then((u) => (u && u !== url ? setAgain(u) : setBad(true)), () => setBad(true));
    else setBad(true);
  };
  if (!url || bad) return <div className={`${cls} ph`} aria-hidden>{(name || "?").trim().charAt(0).toUpperCase()}</div>;
  return <CoverImg key={url} cls={cls} src={url} onBad={failed} />;
}

/** A cover fades in once it has loaded (a new src is a new image, so it fades in too). */
function CoverImg({ cls, src, onBad }: { cls: string; src: string; onBad: () => void }) {
  const [ready, setReady] = useState(false);
  return <img className={`${cls} ${ready ? "ld" : ""}`} src={src} alt="" loading="lazy" decoding="async" onError={onBad} onLoad={() => setReady(true)}
    ref={(el) => { if (el?.complete && el.naturalWidth && !ready) setReady(true); }} />;
}

/** Three bars that bounce while the track plays and rest while it's paused. */
export function Eq({ playing }: { playing: boolean }) {
  return <span className={`eq ${playing ? "on" : ""}`} aria-hidden><i /><i /><i /></span>;
}

export type Part = "have" | "busy" | "failed" | "missing";
const SEGMENTS = 48;                             // more songs than this and the bands are too thin to tell apart
/** The track strip: an album or a playlist as the bands on its record, filled where you have the song. Give it each song
 *  in order (with its length), or only the counts. */
export function Strip({ parts, counts, label }: { parts?: { is: Part; ms?: number | null }[]; counts?: { have: number; total: number; busy?: number }; label?: string }) {
  const songs = parts ?? Array.from({ length: Math.min(counts!.total, 400) }, (_, i) => ({ is: (i < counts!.have ? "have" : i < counts!.have + (counts!.busy ?? 0) ? "busy" : "missing") as Part, ms: null }));
  const have = parts ? songs.filter((s) => s.is === "have").length : counts!.have, total = parts ? songs.length : counts!.total;
  const says = label ?? `${have} of ${total} songs in your library`;
  if (!songs.length) return null;
  if (songs.length > SEGMENTS) {
    return <div className="strip solid" role="img" aria-label={says}>{(["have", "busy", "failed", "missing"] as Part[]).map((k) => {
      const n = songs.filter((s) => s.is === k).length;
      return n ? <i key={k} className={k} style={{ flexGrow: n }} /> : null; })}</div>;
  }
  return <div className="strip" role="img" aria-label={says}>{songs.map((s, i) => <i key={i} className={s.is} style={{ flexGrow: Math.min(900, Math.max(60, (s.ms || 200_000) / 1000)) }} />)}</div>;
}

export function Banner({ kind, children, action }: { kind: "err" | "warn" | "ok"; children: ReactNode; action?: ReactNode }) {
  return <div className={`banner ${kind}`} role={kind === "err" ? "alert" : "status"}><div className="row"><span className="grow">{children}</span>{action}</div></div>;
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="empty"><h3>{title}</h3>{children && <div>{children}</div>}</div>;
}

export function ErrorState({ error, retry }: { error: unknown; retry?: () => void }) {
  return <Banner kind="err" action={retry && <button className="btn sm" onClick={retry}>Try again</button>}>{errorText(error)}</Banner>;
}

export function Skeleton({ rows = 6 }: { rows?: number }) {
  return (
    <div aria-busy="true" aria-label="Loading">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="song"><div className="skel" style={{ width: 48, height: 48 }} /><div><div className="skel" style={{ height: 14, width: `${50 + (i * 13) % 35}%`, marginBottom: 7 }} /><div className="skel" style={{ height: 11, width: "35%" }} /></div></div>
      ))}
    </div>
  );
}
export function TileSkeleton({ n = 6 }: { n?: number }) {
  return <div className="shelf" aria-busy="true" aria-label="Loading">{Array.from({ length: n }, (_, i) => <div key={i} className="tile"><div className="skel cover xl" /><div className="skel" style={{ height: 14, width: "70%", marginTop: 10 }} /></div>)}</div>;
}

export function Pill({ kind = "mute", children, title }: { kind?: "ok" | "warn" | "err" | "mute"; children: ReactNode; title?: string }) {
  return <span className={`pill ${kind}`} title={title}>{children}</span>;
}

/** Facts on one line, set apart by space. Empty ones are left out. */
export function Meta({ children }: { children: ReactNode[] }) {
  const xs = children.filter((x) => x !== "" && x != null && x !== false);
  return xs.length ? <div className="meta">{xs.map((x, i) => <span key={i}>{x}</span>)}</div> : null;
}

/** The top of a page that lists things: its name, one line if it needs one, and what you can do with all of it. */
export function PageHead({ title, children, actions }: { title: string; children?: ReactNode; actions?: ReactNode }) {
  return <header className="pagehead"><div className="grow"><h1>{title}</h1>{children && <p>{children}</p>}</div>{actions && <div className="row tight">{actions}</div>}</header>;
}

/** The top of a page about one thing: an album, an artist, a playlist. */
export function EntityHead({ cover, title, round, by, meta, strip, children }: { cover?: string; title: ReactNode; round?: boolean; by?: ReactNode; meta?: ReactNode[]; strip?: ReactNode; children?: ReactNode }) {
  return (
    <header className="entity">
      <Cover src={cover} name={typeof title === "string" ? title : "?"} round={round} />
      <div style={{ minWidth: 0 }}>{typeof title === "string" ? <h1 className="wrap">{title}</h1> : title}{by && <div className="by">{by}</div>}{meta && <Meta>{meta}</Meta>}{strip}</div>
      {children && <div className="acts row tight">{children}</div>}
    </header>
  );
}

export function SectionHead({ title, children, note }: { title: ReactNode; children?: ReactNode; note?: ReactNode }) {
  return <div className="sectionhead"><div><h2>{title}</h2>{note && <p className="small">{note}</p>}</div>{children}</div>;
}

export function BackLink() {
  return <Link to="/" className="btn quiet sm back" onClick={(e) => { if (window.history.length > 1) { e.preventDefault(); window.history.back(); } }}><Back />Back</Link>;
}

/** The pages of one place, as links. */
export function Tabs({ label, items }: { label: string; items: { to: string; name: string; end?: boolean; also?: string[]; count?: number }[] }) {
  return (
    <nav className="tabs" aria-label={label} key={items.length} ref={showActiveTab}>{/* keyed: some come in late */}
      {items.map((t) => <NavLink key={t.to} to={t.to} end={t.end} className={({ isActive }) => (isActive ? "on" : "")}>{t.name}{t.count ? <span className="count">{t.count}</span> : null}</NavLink>)}
    </nav>
  );
}

/** A box that filters or searches the page. */
export function SearchBox({ label, value, onChange, big = false, autoFocus = false }: { label: string; value: string; onChange: (v: string) => void; big?: boolean; autoFocus?: boolean }) {
  return (
    <div className={`search ${big ? "big" : ""}`}>
      <Search />
      <input data-search type="search" inputMode="search" enterKeyHint="search" autoComplete="off" autoCapitalize="off" spellCheck={false} aria-label={label} placeholder={label}
        value={value} onChange={(e) => onChange(e.target.value)} autoFocus={autoFocus} />
      {value && <button type="button" className="btn quiet icon sm clear" aria-label="Clear search" onClick={(e) => { onChange(""); e.currentTarget.parentElement?.querySelector("input")?.focus(); }}><X /></button>}
    </div>
  );
}

export function MoreButton({ busy, n, onClick }: { busy: boolean; n: number; onClick: () => void }) {
  return <div className="more"><button className="btn" disabled={busy} onClick={onClick}>{busy ? "Loading…" : `Show ${n} more`}</button></div>;
}

export function CloseButton({ onClick, label = "Close" }: { onClick: () => void; label?: string }) {
  return <button className="btn quiet icon sm" aria-label={label} onClick={onClick}><X /></button>;
}

/** Every on/off choice is a switch, never a bare checkbox. A real checkbox underneath (role="switch"), so the
 *  label text toggles it and keyboards and screen readers treat it as one. */
export function Switch({ checked, onChange, disabled, label, hint, ariaLabel }: {
  checked: boolean; onChange: (v: boolean) => void; disabled?: boolean; label?: ReactNode; hint?: ReactNode; ariaLabel?: string;
}) {
  const box = <input type="checkbox" role="switch" className="switch" aria-label={ariaLabel} checked={checked} disabled={disabled}
    onChange={(e) => onChange(e.target.checked)} />;
  if (label == null) return box;
  return (
    <label className={`switchrow${disabled ? " off" : ""}`}>
      {box}
      <span>{label}{hint && <> <span className="muted">{hint}</span></>}</span>
    </label>
  );
}

/** A titled block of a form page (Settings, Account). One width for every page's fields, so they line up. */
export function Section({ id, title, hint, children }: { id?: string; title: string; hint?: ReactNode; children: ReactNode }) {
  return <section id={id} className="formsec"><h2>{title}</h2>{hint && <p className="hint">{hint}</p>}<div className="stack">{children}</div></section>;
}
