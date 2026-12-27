import type { ServerAlbum } from "./types";

const enc = encodeURIComponent;
/** Where things of yours live. The catalogue's pages are /artist/:id and /album/:id. */
export const artistPath = (name: string) => `/library/artists/${enc(name)}`;
export const albumPath = (artist: string, album: string) => `/library/albums/${enc(artist)}/${enc(album)}`;
export const serverAlbumPath = (a: ServerAlbum) => (a.local ? albumPath(a.artist, a.title) : `/library/server/albums/${enc(a.id)}`);
