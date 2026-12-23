import { useEffect, useLayoutEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";
import { enter } from "../lib/motion";
import { useActivity, useMe, useStatus } from "../lib/hooks";
import { usePlayer } from "../lib/player";
import { useScrollMemory } from "../lib/scroll";
import ActivityTray from "./ActivityTray";
import PlayerBar from "./PlayerBar";
import { Cover } from "./ui";
import { Gear, Inbox, Library, Queue, Search, Spark } from "./icons";

const TABS = [
  { to: "/", label: "For you", icon: Spark, end: true },          // only while New releases and suggestions are on
  { to: "/discover", label: "Discover", icon: Search },
  { to: "/queue", label: "Queue", icon: Queue },
  { to: "/inbox", label: "Inbox", icon: Inbox },
  { to: "/playlists", label: "Library", icon: Library, also: ["/library"] },
];

const TITLES: [RegExp, string][] = [[/^\/discover/, "Discover"], [/^\/queue/, "Queue"], [/^\/inbox/, "Inbox"], [/^\/releases/, "New releases"],
  [/^\/library\/server/, "Listening"], [/^\/library\/artists/, "Artists"], [/^\/library\/albums/, "Albums"], [/^\/playlists\/owned/, "Tracks"],
  [/^\/playlists/, "Playlists"], [/^\/me(\/|$)/, "Me"], [/^\/wrapped/, "Wrapped"], [/^\/help/, "Help"], [/^\/account/, "Account"], [/^\/settings/, "Settings"], [/^\/$/, "For you"]];
const NO_SPOTIFY = "mg.nospotify";                                 // the "Spotify isn't configured" note was dismissed

/** Library's sub-pages live under /playlists and /library; light the tab on both. */
const tabClass = (also: string[] | undefined, pathname: string) => ({ isActive }: { isActive: boolean }) =>
  isActive || (also ?? []).some((p) => pathname === p || pathname.startsWith(p + "/")) ? "active" : "";

export default function Layout({ children }: { children: ReactNode }) {
  const me = useMe();
  const player = usePlayer();
  const user = me.data?.user;
  const isAdmin = !user || user.role === "admin";          // until we know, don't flash the tab away
  const status = useStatus();
  const forYou = !!status.data?.releases_enabled;
  const tabs = TABS.filter((t) => (t.to !== "/" || forYou));
  const theme = user?.prefs.theme, volume = user?.prefs.preview_volume;
  useEffect(() => {
    const root = document.documentElement;
    if (theme === "light" || theme === "dark") root.setAttribute("data-theme", theme); else root.removeAttribute("data-theme");
  }, [theme]);
  useEffect(() => { player.setVolume(volume ?? 1); }, [volume, player.setVolume]);
  const { data: act } = useActivity();
  const nav = useNavigate();
  const loc = useLocation();
  useScrollMemory();
  // A new page fades in (not the first one, and not a change of query string only).
  const page = useRef<HTMLElement>(null);
  const seen = useRef(loc.pathname);
  useEffect(() => {
    if (seen.current === loc.pathname) return;
    seen.current = loc.pathname;
    enter(page.current);
  }, [loc.pathname]);
  // Before the pages' own effects, so a page named after an artist or album has the last word (useTitle).
  useLayoutEffect(() => {
    const name = TITLES.find(([re]) => re.test(loc.pathname))?.[1];
    document.title = name ? `${name} · Music Grabber` : "Music Grabber";
  }, [loc.pathname]);
  // "/" goes to the search box on the page, or to Discover where there is none (a phone's header has no box).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (e.key !== "/" || e.ctrlKey || e.metaKey || e.altKey || el?.closest?.("input, textarea, select, [contenteditable], [role=dialog]")) return;
      e.preventDefault();
      const box = [...document.querySelectorAll<HTMLInputElement>("[data-search]")].find((x) => getComputedStyle(x.closest(".search") ?? x).display !== "none");
      if (box) box.focus(); else nav("/discover");
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [nav]);
  const [noSpotify, setNoSpotify] = useState(() => { try { return !!localStorage.getItem(NO_SPOTIFY); } catch { return false; } });
  const hideSpotify = () => { try { localStorage.setItem(NO_SPOTIFY, "1"); } catch { /* storage blocked: hidden until reload */ } setNoSpotify(true); };
  const [q, setQ] = useState("");
  const pips: Record<string, number> = { "/queue": act?.active.length ?? 0, "/inbox": act?.inbox ?? 0 };
  const sp = status.data?.spotify;
  const submit = (e: FormEvent) => { e.preventDefault(); if (q.trim()) nav(`/discover?q=${encodeURIComponent(q.trim())}`); };

  return (
    <>
      <a className="skip" href="#main" onClick={(e) => { e.preventDefault(); page.current?.focus(); }}>Skip to content</a>
      <header className="topbar">
        <div className="topbar-in">
          <NavLink to="/" className="wordmark">Music<i>·</i>Grabber</NavLink>
          <nav className="navlinks" aria-label="Main">
            {tabs.map((t) => (
              <NavLink key={t.to} to={t.to} end={t.end} className={tabClass(t.also, loc.pathname)}>{t.label}{pips[t.to] ? <span className="pill signal" style={{ marginLeft: 6 }}>{pips[t.to]}</span> : null}</NavLink>
            ))}
          </nav>
          <div className="grow" />
          {loc.pathname !== "/discover" && (
            <form className="search topsearch" role="search" onSubmit={submit}>
              <Search />
              <input type="search" data-search aria-label="Search music" placeholder="Search" value={q} onChange={(e) => setQ(e.target.value)} style={{ minHeight: 36 }} />
            </form>
          )}
          {isAdmin && <NavLink to="/settings" className="helplink" aria-label="Settings" title="Settings"><Gear width={18} height={18} /></NavLink>}
          <NavLink to="/me" className={({ isActive }) => (isActive || /^\/(account|wrapped)/.test(loc.pathname) ? "melink active" : "melink")} aria-label="Me" title={user?.username ?? "Me"}><Cover src={user?.avatar} name={user?.username ?? "?"} round /></NavLink>
          <NavLink to="/help" className="helplink" aria-label="Help" title="Help">?</NavLink>
          <div id="tray-slot" className="tray" />
        </div>
      </header>
      <main id="main" tabIndex={-1} className="shell" ref={page}>
        {sp && !sp.configured && !noSpotify && (
          <div className="banner warn row" style={{ marginTop: 14 }}>
            <span className="grow">Spotify isn't configured. You can still search and queue downloads; watching playlists needs Spotify{isAdmin ? <> (<Link to="/settings#connections">set it up</Link>)</> : ""}.</span>
            <button className="btn sm" onClick={hideSpotify}>Don't show again</button>
          </div>)}
        {status.data?.library.auto_queue_paused && <div className="banner warn" role="status" style={{ marginTop: 14 }}><b>The library looks empty,</b> so playlists don't queue anything for now: every song would count as missing. Check that the music folder is mounted, then refresh the library.</div>}
        {status.isError && <div className="banner err" role="alert" style={{ marginTop: 14 }}>Can't reach Music Grabber. Retrying…</div>}
        {status.data?.dry_run && <div className="banner warn" style={{ marginTop: 14 }}><b>Dry run is on.</b> Searches and scoring happen, but nothing is downloaded. Turn it off in Settings.</div>}
        {status.data?.catalog?.deezer === "down" && (
          <div className="banner warn" role="status" style={{ marginTop: 14 }}><b>Deezer's catalogue isn't answering.</b> {status.data.catalog.active === "open"
            ? "Searching uses MusicBrainz and iTunes meanwhile, and songs download from the other sources."
            : <>Searching won't work until it does{isAdmin ? <>, or <Link to="/settings#discovery">use the open catalogue</Link></> : ""}.</>}</div>)}
        {children}
      </main>
      <ActivityTray />
      <PlayerBar />
      <nav className="tabbar" aria-label="Main" style={{ gridTemplateColumns: `repeat(${tabs.length}, 1fr)` }}>
        {tabs.map((t) => (
          <NavLink key={t.to} to={t.to} end={t.end} className={tabClass(t.also, loc.pathname)}>
            <t.icon />{t.label}{pips[t.to] ? <span className="pip">{pips[t.to]}</span> : null}
          </NavLink>
        ))}
      </nav>
    </>
  );
}
