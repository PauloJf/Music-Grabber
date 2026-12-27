import type { PlayTrack } from "./music";
import type { OwnedTrack } from "./types";

export const playable = (t: OwnedTrack): PlayTrack => ({ path: t.path, title: t.title || t.path.split("/").pop() || t.path,
  artist: t.artist || t.album_artist || "", album: t.album || "", duration_ms: t.duration_ms, cover_url: t.cover_url });
