import { useState } from "react";
import { errorText } from "../lib/api";
import { usePlayerOn } from "../lib/hooks";
import { useMusic } from "../lib/music";
import { useToast } from "../lib/toast";
import { Shuffle } from "./icons";
import { PageHead, Tabs } from "./ui";
import type { ReactNode } from "react";

const FILES = [{ to: "/library/albums", name: "Albums" }, { to: "/library/artists", name: "Artists" }, { to: "/library/songs", name: "Songs" }];
// These come from your music server, so they are there while the player is on.
const SERVER = [{ to: "/library/server/playlists", name: "Playlists" }, { to: "/library/server/starred", name: "Favourites" }, { to: "/library/server", name: "Recent", end: true },
  { to: "/library/server/genres", name: "Genres" }, { to: "/library/server/radio", name: "Radio" }, { to: "/library/server/shares", name: "Shared links" }];

/** The top of every Library page: one name, one row of tabs, and Shuffle all. */
export function LibraryHead({ children }: { children?: ReactNode }) {
  const on = usePlayerOn(), m = useMusic(), toast = useToast();
  const [busy, setBusy] = useState(false);
  const shuffle = () => { setBusy(true); m.shuffleAll().catch((e) => toast.push({ kind: "err", text: errorText(e) })).finally(() => setBusy(false)); };
  return (
    <>
      <PageHead title="Library" actions={on && <button className="btn" disabled={busy} onClick={shuffle}><Shuffle />Shuffle all</button>} />
      <Tabs label="Library" items={on ? [...FILES, ...SERVER] : FILES} />
      {children}
    </>
  );
}

/** The top of the Downloads pages. */
export function DownloadsHead({ review, actions }: { review: number; actions?: ReactNode }) {
  return (
    <>
      <PageHead title="Downloads" actions={actions} />
      <Tabs label="Downloads" items={[{ to: "/queue", name: "Downloads" }, { to: "/inbox", name: "To review", count: review }, { to: "/playlists", name: "Spotify playlists" }]} />
    </>
  );
}
