import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";
import { useActivity, useHome, useMe, useStatus } from "../lib/hooks";
import { usePlayer } from "../lib/player";
import { useScrollMemory } from "../lib/scroll";
import ActivityTray from "./ActivityTray";
import PlayerBar from "./PlayerBar";
import { Banner, Cover } from "./ui";
import { Down, Gear, Home, Library, Question, Search } from "./icons";

// Find, play, get: the four places. `also` are the pages that belong to one without being under its address.
const PLACES = [
  { to: "/", label: "Home", icon: Home, end: true, also: ["/releases"] },          // while there is something to put on it
  { to: "/discover", label: "Search", icon: Search, also: ["/artist", "/album"] },
  { to: "/library/albums", label: "Library", icon: Library, also: ["/library"] },
  { to: "/queue", label: "Downloads", icon: Down, also: ["/inbox", "/playlists"] },
];

const TITLES: [RegExp, string][] = [[/^\/discover/, "Search"], [/^\/queue/, "Downloads"], [/^\/inbox/, "To review"], [/^\/releases/, "New releases"],
  [/^\/library\/server$/, "Recent"], [/^\/library\/artists/, "Artists"], [/^\/library\/albums/, "Albums"], [/^\/library\/songs/, "Songs"], [/^\/library/, "Library"],
  [/^\/playlists/, "Spotify playlists"], [/^\/me(\/|$)/, "Your listening"], [/^\/wrapped/, "Wrapped"], [/^\/help/, "Help"], [/^\/account/, "Account"], [/^\/settings/, "Settings"], [/^\/$/, "Home"]];
const NO_SPOTIFY = "mg.nospotify";                                 // the "Spotify isn't configured" note was dismissed

const within = (paths: string[] | undefined, at: string) => (paths ?? []).some((p) => at === p || at.startsWith(p + "/"));

export default function Layout({ children }: { children: ReactNode }) {
  const me = useMe();
  const player = usePlayer();
  const user = me.data?.user;
  const isAdmin = !user || user.role === "admin";          // until we know, don't flash the link away
  const status = useStatus();
  const home = useHome();
  const places = PLACES.filter((t) => t.to !== "/" || home);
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
  const page = useRef<HTMLElement>(null);
  // Before the pages' own effects, so a page named after an artist or album has the last word (useTitle).
  useLayoutEffect(() => {
    const name = TITLES.find(([re]) => re.test(loc.pathname))?.[1];
    document.title = name ? `${name} - Music Grabber` : "Music Grabber";
  }, [loc.pathname]);
  // "/" goes to the search box on the page, or to Search where there is none.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (e.key !== "/" || e.ctrlKey || e.metaKey || e.altKey || el?.closest?.("input, textarea, select, [contenteditable], [role=dialog], [role=menu]")) return;
      e.preventDefault();
      const box = document.querySelector<HTMLInputElement>("[data-search]");
      if (box) box.focus(); else nav("/discover");
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [nav]);
  const [noSpotify, setNoSpotify] = useState(() => { try { return !!localStorage.getItem(NO_SPOTIFY); } catch { return false; } });
  const hideSpotify = () => { try { localStorage.setItem(NO_SPOTIFY, "1"); } catch { /* storage blocked: hidden until reload */ } setNoSpotify(true); };
  const sp = status.data?.spotify;
  const links = (count: boolean) => places.map((t) => {
    const n = t.to === "/queue" ? act?.inbox ?? 0 : 0;             // what waits for you, not what runs: that is the activity button
    return (
      <NavLink key={t.to} to={t.to} end={t.end} className={({ isActive }) => (isActive || within(t.also, loc.pathname) ? "active" : "")}>
        <t.icon />{t.label}{n && count ? <span className="count" title={`${n} to review`}>{n}</span> : null}
      </NavLink>
    );
  });

  return (
    <>
      <a className="skip" href="#main" onClick={(e) => { e.preventDefault(); page.current?.focus(); }}>Skip to content</a>
      <header className="frame">
        <Link to={home ? "/" : "/discover"} className="wordmark">Music Grabber</Link>
        <nav className="mainnav" aria-label="Main">{links(true)}</nav>
        <div className="grow" />
        <div id="tray-slot" className="tray" />
        <div className="railnav">
          {isAdmin && <NavLink to="/settings"><Gear />Settings</NavLink>}
          <NavLink to="/help"><Question />Help</NavLink>
        </div>
        <NavLink to="/me" className={({ isActive }) => (isActive || within(["/account", "/wrapped"], loc.pathname) ? "melink active" : "melink")} title={user?.username ?? "You"}>
          <Cover src={user?.avatar} name={user?.username ?? "?"} round /><span className="who">{user?.username ?? "You"}</span><span className="sr">, your listening and account</span></NavLink>
      </header>
      <main id="main" tabIndex={-1} className="shell" ref={page}>
        {sp && !sp.configured && !noSpotify && (
          <Banner kind="warn" action={<button className="btn sm" onClick={hideSpotify}>Don't show again</button>}>
            Spotify isn't configured. You can still search and download; watching playlists needs Spotify{isAdmin ? <> (<Link to="/settings#connections">set it up</Link>)</> : ""}.</Banner>)}
        {status.data?.library.auto_queue_paused && <Banner kind="warn"><b>The library looks empty,</b> so playlists don't download anything for now: every song would count as missing. Check that the music folder is mounted, then refresh the library.</Banner>}
        {status.isError && <Banner kind="err">Can't reach Music Grabber. Retrying…</Banner>}
        {status.data?.dry_run && <Banner kind="warn"><b>Dry run is on.</b> Searches and scoring happen, but nothing is downloaded. Turn it off in Settings.</Banner>}
        {status.data?.catalog?.deezer === "down" && (
          <Banner kind="warn"><b>Deezer's catalogue isn't answering.</b> {status.data.catalog.active === "open"
            ? "Searching uses MusicBrainz and iTunes meanwhile, and songs download from the other sources."
            : <>Searching won't work until it does{isAdmin ? <>, or <Link to="/settings#discovery">use the open catalogue</Link></> : ""}.</>}</Banner>)}
        {children}
      </main>
      <ActivityTray />
      <PlayerBar />
      <nav className="tabbar" aria-label="Main" style={{ gridTemplateColumns: `repeat(${places.length}, 1fr)` }}>{links(true)}</nav>
    </>
  );
}
