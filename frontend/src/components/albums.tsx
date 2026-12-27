import { albumPath, serverAlbumPath } from "../lib/paths";
import { get } from "../lib/api";
import { plural } from "../lib/hooks";
import type { PlayTrack } from "../lib/music";
import type { LibAlbum, ServerAlbum, ServerTrack } from "../lib/types";
import { PlayOnArt, Tile, loadAlbum } from "./tiles";

export const NO_ALBUM = "(no album)";
export const albumTitle = (t: string) => (t === NO_ALBUM ? "Songs without an album" : t);
const strip = (ts: ServerTrack[]): PlayTrack[] => ts.map(({ pos: _pos, ...t }) => t);

/** An album of yours, from the library index (`lib`) or as the music server lists it (`server`). */
export function AlbumTile({ lib, server, artist = true }: { lib?: LibAlbum; server?: ServerAlbum; artist?: boolean }) {
  if (lib) {
    return <Tile to={albumPath(lib.artist, lib.title)} cover={lib.cover_url} title={albumTitle(lib.title)} sub={artist ? lib.artist : [lib.year, plural(lib.tracks, "song")].filter(Boolean).join(", ")}
      onArt={<PlayOnArt label={lib.title} load={() => loadAlbum(lib.artist, lib.title)} />} />;
  }
  const a = server!;
  return <Tile to={serverAlbumPath(a)} cover={a.cover_url} title={a.title} sub={a.artist} note={a.local ? undefined : <span className="small muted">Not in the library index yet</span>}
    onArt={<PlayOnArt label={a.title} load={() => (a.local ? loadAlbum(a.artist, a.title) : get<{ tracks: ServerTrack[] }>(`/api/player/server-album?id=${encodeURIComponent(a.id)}`).then((r) => strip(r.tracks)))} />} />;
}
