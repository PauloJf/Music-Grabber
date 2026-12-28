import type { PlayTrack } from "./music";
export interface Status {
  version: string;
  uptime_seconds: number;
  spotify: { configured: boolean; connected: boolean; last_error: string; redirect_uri: string };
  library: { index: string | null; tracks: number; auto_queue_paused?: boolean };
  player?: { enabled: boolean; server: string | null; can_edit?: boolean; can_share?: boolean };
  analysis: string;
  hooks: string[];
  providers: string[];
  queue: Record<string, number>;
  grabbed_total: number;
  managed_files: number;
  last_synced_epoch: number | null;
  playlists: { total: number; watched: number; have: number; missing: number; queued: number };
  dry_run: boolean;
  releases_enabled?: boolean;
  /** Which catalogue answers (Deezer's, or MusicBrainz + ListenBrainz + iTunes) and how Deezer's is doing. */
  catalog?: { mode: "auto" | "deezer" | "open"; active: "deezer" | "open"; deezer: "ok" | "down" | "closed"; since: string | null };
}

/** The Navidrome mirror of a playlist; null/absent when the mirror is not configured. */
export interface MirrorInfo {
  enabled: boolean;
  state: "pending" | "off" | "ok" | "empty" | "name_taken" | "deleted_remotely" | "error";
  name: string | null;
  matched: number;
  unresolved: number;
  synced_at: string | null;
  note: string;
  error: string;
}

export interface Playlist {
  mirror?: MirrorInfo | null;
  id: number;
  spotify_id: string;
  name: string;
  enabled: number;
  image_url: string | null;
  track_count: number;
  last_synced_at: string | null;
  have_count: number;
  missing_count: number;
  queued_count: number;
  new_count: number;
  removed_count: number;
}

export interface PlaylistTrack {
  id: number;
  position: number;
  title: string;
  artist: string;
  album: string;
  derived_status: "have" | "queued" | "missing" | "removed";
  matched_file_path: string | null;
}

export interface QueueItem {
  id: number;
  status: string;
  title: string | null;
  artist: string | null;
  album: string | null;
  duration_ms: number | null;
  isrc: string | null;
  provider: string | null;
  progress: number | null;
  priority: number | null;
  note: string | null;
  error: string | null;
  final_path: string | null;
  updated_at: string | null;
  requested_by?: string | null;
  requested_for?: string | null;
}

export interface Candidate {
  id: number;
  queue_item_id: number;
  provider: string;
  title: string | null;
  artist: string | null;
  album: string | null;
  duration_ms: number | null;
  quality: string | null;
  score: number | null;
  rank: number;
  url?: string | null;
}

export interface InboxPreview { url: string; open_url: string; reason: string }

export interface InboxItem extends QueueItem {
  candidates: Candidate[];
}

export interface QueueEvent {
  id: number;
  event: string;
  detail: string | null;
  created_at: string;
}

export type TrackState =
  | { kind: "none" }
  | { kind: "library"; /** The file, when the library index knows it: what the player plays. */ play?: PlayTrack }
  | { kind: "queued" | "active" | "review"; item_id: number; status: string; progress: number }
  | { kind: "failed"; item_id: number; error: string };

export interface CatTrack {
  dz_id: string; title: string; artist: string; artist_id: string; album: string; album_id: string;
  duration_ms: number | null; preview_url: string; cover_url: string; explicit: boolean;
  track_no: number | null; disc_no: number | null; year: number | null; state: TrackState;
  /** Has a preview whose link is fetched when it is played (Deezer's links expire, and this row came from a cache). */
  preview_later?: boolean;
}
export interface CatArtist { dz_id: string; name: string; note?: string; image_url: string; fans: number | null; album_count: number | null }
export interface CatAlbum { dz_id: string; title: string; artist: string; artist_id: string; cover_url: string; year: number | null; track_count: number | null; kind: string; explicit: boolean; owned?: number; owned_total?: number | null; own_state?: "none" | "some" | "partial" | "full" }

export interface Activity {
  active: { id: number; status: string; progress: number | null; title: string; artist: string }[];
  inbox: number;
  recent: { id: number; status: string; title: string; artist: string; updated_at: string; error: string | null }[];
  counts: Record<string, number>;
}
export interface QueueResult { ok: boolean; queued: number; item_ids: number[]; results: { dz_id: string; result: string }[]; album?: string }

/** An account's own login on a Subsonic server (Navidrome, BPM Tagger, Browsy...). The password is never sent back: only whether one is saved. */
export interface NavidromeLogin { url: string; username: string; password_set: boolean; default_url: string; updated_at?: string | null }
export interface User { id: number | null; username: string; role: "admin" | "user"; prefs: { theme?: "system" | "light" | "dark"; preview_volume?: number; listenbrainz_user?: string }; created_at?: string | null; last_login?: string | null;
  /** Their photo as a data: URL, "" without one (only on /api/me). */
  avatar?: string;
  /** Two-step sign-in: on /api/me with what is left of the recovery codes, on the admin's list only whether it is on. */
  two_factor?: { on: boolean; recovery_left?: number };
  /** The BPM Tagger account their music goes to (admin's People list only). */
  tagger_account?: string | null; tagger_source?: "manual" | "library_login" | null }
export interface TaggerAccount { owner: string; username: string; role: string; enabled: boolean; whole_pool: boolean }
export interface TaggerAccounts {
  configured: boolean; accounts: TaggerAccount[]; error: { code: string; message: string } | null;
  status: { claims: Record<string, number>; last_run: string | null; last_error: string } | null;
}
export interface ApiKey { id: number; name: string; scopes: string[]; created_by: string | null; created_at: string | null; last_used_at: string | null; revoked_at: string | null }
export interface Release { dz_artist_id: string; dz_album_id: string; title: string; kind: string; release_date: string; cover_url: string; artist_name: string }
export interface ReleaseFeed {
  enabled: boolean; days: number; releases: Release[]; following: string[];
  status: { artists: number; mapped: number; library_artists?: number; library_matched?: number; library_photos?: number; last_run: string | null; last_checked: string | null; last_error: string; more_to_do: boolean } | null;
}
export interface ArtistPref { dz_artist_id: string; name: string; follow: number; hide_releases: number; hide_suggestions: number }
export interface ReleasesHidden { artists: ArtistPref[]; releases: Release[] }
export interface SuggestedArtist { dz_id: string; name: string; image_url: string; fans: number | null; score: number; because: string[]; why?: Why }
export type Why = "play" | "like" | "own" | "follow";
export interface SuggestedSong extends CatTrack { source: "listenbrainz" | Why; because: string }
export interface PlayedArtist { dz_id: string; name: string; image_url: string; plays: number }
export interface AlbumGap { dz_artist_id: string; dz_album_id: string; title: string; release_date: string; cover_url: string; artist_name: string; track_count: number | null; owned: number; state: "missing" | "partial" }
export interface Suggestions {
  enabled: boolean; gaps_enabled: boolean; artists_enabled: boolean; gaps: AlbumGap[]; artists: SuggestedArtist[];
  songs_enabled?: boolean; songs?: SuggestedSong[]; played?: PlayedArtist[];
  based_on?: { plays: number; source: "listenbrainz" | "server" | ""; top: string[]; likes: boolean };
  status: { more_to_do: boolean } | null;
}
export interface SuggestHidden {
  artists: { dz_artist_id: string; name: string; hide_suggestions?: number }[];
  albums: { dz_album_id: string; dz_artist_id: string; title: string; artist_name: string }[];
  songs?: { dz_id: string; title: string; artist: string }[];
}
export interface Me { user: User; via: "token" | "session" }

export interface OwnedTrack { path: string; title: string | null; artist: string | null; album: string | null; album_artist: string | null; duration_ms: number | null; year: number | null; cover_url?: string }
export interface OwnedRelated {
  found: boolean; matched_by: "isrc" | "artist_map" | "name" | null;
  artist: { dz_id: string; name: string } | null; album: { dz_id: string; title: string } | null; track: { dz_id: string; title: string } | null;
  related: { dz_id: string; name: string; image_url: string; fans: number | null }[];
}
export interface LibArtist { key: string; name: string; tracks: number; albums: number; image_url: string }
export interface LibAlbum { artist_key: string; album_key: string; artist: string; title: string; year: number | null; tracks: number; cover_url: string; dz_album_id: string | null; dz_artist_id: string | null }
export interface LibArtistPage { key: string; name: string; tracks: number; image_url: string; dz_artist_id: string | null; albums: LibAlbum[]; appears_on: LibAlbum[] }
export interface LibAlbumPage extends LibAlbum {
  discs: number;
  tracks_list: { path: string; title: string; artist: string; track_no: number | null; disc_no: number | null; duration_ms: number | null }[];
}
export interface OwnedPage { tracks: OwnedTrack[]; total: number; limit: number; offset: number; q: string; index: string | null }

export interface WrappedYears { listenbrainz_user: string; years: number[]; current_year: number; current_open: boolean; current_opens: string }
export interface WrappedArtist { name: string; plays: number; minutes: number; image_url: string; dz_id: string; mbid?: string }
export interface WrappedFan { name: string; mbid: string; rank: number | null; listeners: number; plays: number | null; share: number | null; range: string }
export interface WrappedSocial {
  fan: WrappedFan | null; fans: WrappedFan[]; range: string; similar_users: { user_name: string; similarity: number }[];
  household: { account: string; similarity: number; shared: string[]; shared_count: number }[];
}
export interface WrappedMedia { state: string; tracks: { title: string; artist: string; preview_url: string; cover_url: string; dz_id: string }[]; artists: { name: string; image_url: string; dz_id: string }[] }
/** One of the year's most played tracks; ``play`` is the library file the player can play, null when it's missing. */
export interface WrappedTopTrack { rank: number; title: string; artist: string; plays: number; cover_url: string; play: PlayTrack | null }
export interface WrappedTop { state: "ready" | "fetching"; year: number; tracks: WrappedTopTrack[]; found: number; missing: number }
export interface WrappedTrack { title: string; artist: string; plays: number; cover_url: string; grabbed?: boolean }
export interface Wrapped {
  year: number; total_listens: number; grabber: { filed: number; plays: number; tracks: number; top_tracks?: number };
  minutes?: number; minutes_estimated?: boolean; tracks?: number; artists?: number; albums?: number; days_listened?: number;
  first_day?: string; last_day?: string; top_artists?: WrappedArtist[]; top_tracks?: WrappedTrack[]; top_albums?: WrappedTrack[];
  months?: number[]; weekdays?: number[]; hours?: number[]; peak_weekday?: string; peak_hour?: number; daypart?: string;
  busiest_day?: { date: string; plays: number }; streak?: { days: number; start: string; end: string };
  on_repeat?: { title: string; artist: string; plays: number; date: string }; first_listen?: { title: string; artist: string; at: string };
  social?: WrappedSocial;
  more?: WrappedMore | null;
}
// ── Insights: week by week ─────────────────────────────────────────────────────
export interface WeekLine { start: string; end: string; plays: number; minutes: number; top_artist: string }
export interface WeekList {
  listenbrainz_user: string; state: "ready" | "fetching" | "error"; current: string; reading: boolean; fetched: number; error: string;
  updated_at: string; weeks: WeekLine[];
}
/** ``previous`` is the week before; for the week in progress, only up to the same point. */
export interface Week {
  start: string; end: string; in_progress: boolean; state: "ready" | "fetching" | "error"; error: string;
  stats?: Wrapped; tracks?: WrappedTopTrack[]; previous?: { plays: number; minutes: number } | null;
  new?: { count: number; since: string; top: { name: string; plays: number }[] } | null;
}
export interface WrappedShare { name: string; share: number; plays?: number; code?: string }
export interface WrappedMore {
  enriching: boolean;
  sessions: { longest_minutes: number; longest_plays: number; longest_date: string; night_share: number; weekend_share: number } | null;
  discoveries: { pending: true; years_left: number } | { pending?: false; new_artists: number; share: number; regulars: number; top: { name: string; plays: number }[] } | null;
  genres: { count: number; top: WrappedShare[]; effective: number; type: "devoted" | "curious" | "explorer" | "omnivore"; coverage: number } | null;
  sonic: { age: number; median_year: number; decades: WrappedShare[]; oldest: number; coverage: number } | null;
  places: { count: number; top: WrappedShare[]; coverage: number } | null;
  languages: { count: number; top: WrappedShare[]; instrumental_share: number; coverage: number } | null;
  soulmate: { user_name: string; similarity: number | null; title: string; artist: string; plays: number | null; recording_mbid: string } | null;
}
export interface WrappedYear {
  year: number; listenbrainz_user: string; state: "ready" | "fetching" | "error"; fetched?: number; error: string;
  refreshing?: boolean; updated_at?: string; final?: boolean; wrapped?: Wrapped;
}

/** The full-screen player's details for one library track. ``t`` is in seconds, null in unsynced lyrics. */
export interface LyricLine { t: number | null; text: string }
export interface Lyrics { synced: boolean; lines: LyricLine[]; source: "server" | "lrclib"; instrumental?: boolean }
export interface TrackDetails {
  path: string; title: string; artist: string; album: string; album_artist: string; duration_ms: number | null;
  year: number | null; track_no: number | null; disc_no: number | null; artists: string[]; lyrics: Lyrics | null;
  /** The account's star and 0-5 rating on its music server; null when the server doesn't have the track. */
  starred?: boolean | null; rating?: number | null;
}

// ── the Subsonic server's own lists (the Library's Listening pages) ─────────────
/** A library track a server list names; `pos` is its place in the server's list (a playlist's, for removing it). */
export type ServerTrack = PlayTrack & { pos: number };
export interface ServerAlbum {
  id: string; title: string; artist: string; year: number | null; songs: number | null; play_count: number | null;
  starred: boolean; local: boolean; cover_url?: string;
}
export interface ServerArtist { id: string; name: string; albums: number | null; local: boolean; cover_url?: string }
export interface ServerPlaylist {
  id: string; name: string; songs: number; duration_s: number; owner: string; public: boolean; comment: string;
  managed: boolean; mine: boolean; cover_url?: string; changed?: string | null;
}
export interface Genre { name: string; songs: number; albums: number }
export interface Starred { tracks: ServerTrack[]; missing: number; albums: ServerAlbum[]; artists: ServerArtist[] }
export interface NowPlayingEntry { user: string; minutes_ago: number; player: string; title: string; artist: string; album: string; path: string | null; cover_url?: string }
export interface ServerInfo { server: string; extensions: string[]; scan: { scanning: boolean; count: number | null; folders: number | null; last_scan: string | null } | null }
export interface Station { id: string; name: string; stream_url: string; homepage: string }
export interface ServerShare { mine?: boolean; id: string; url: string; description: string; created?: string; expires?: string | null; last_visited?: string | null; visits: number; items: number; title: string }
