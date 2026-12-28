# Changelog

## 1.23.1 (2026-12-28)

- **Your music server is yours to choose.** *Account > Navidrome* is now *Music server*: Navidrome, BPM Tagger, Browsy or
  another Subsonic server, one at a time and per account, with a note on which password each one wants. It could already
  use any of them, but only named Navidrome.
- *Share a link* goes away after the first try on a server that doesn't let apps make shared links (BPM Tagger, and Browsy, whose links
  are made in Browsy itself), with a clear message.

## 1.23.0 (2026-12-27)

- **A new web interface, built around two things: finding music you don't have, and playing what you have.** Four places
  on every screen, **Home**, **Search**, **Library** and **Downloads**, instead of five tabs with others inside them.
  Petrol marks what is yours, marigold what you can get. The rules are in `docs/ui.md`.
- **An album page has the whole album.** The songs you have, to play, and the ones you don't, to hear and download, in
  one list with one button for what is missing. Before, your copy and the catalogue's were two separate pages. A strip
  shows at a glance how much of it is yours.
- **Search shows what you already have first**, ready to play; songs you own were dimmed rows that did nothing.
- **"Queue" meant two things.** Getting music is now always *Download*, what needs a decision is *To review* (it was the
  Inbox), and the *play queue* is what plays next. The tick boxes on an album page are gone: each song has its own
  *Download*, beside the button for all that is missing. Old addresses still work.
- **The same song row everywhere**, with its less used actions behind a dots menu, so titles are no longer cut to a few
  letters on a phone and nothing floats over the list.
- **Password managers.** Sign-in is a plain form with the names Bitwarden and the others look for, and what they fill in
  is sent even if they don't tell the page. The Navidrome login and other services' keys are marked so Bitwarden leaves
  them alone, and changing your password updates the right entry.
- **Two-step sign-in (2FA), optional for each account.** *Account > Two-step sign-in* shows a QR code for Bitwarden or any
  authenticator app; signing in then asks for the password and a 6-digit code, in a field password managers fill. Ten
  recovery codes cover a lost phone; an administrator (*Settings > People*) or `users 2fa-off NAME` can turn it off.
- **Home offers every album you started**, down to the last missing song. *Finish these albums* never listed one before:
  Deezer's album lists don't say how many songs an album has, so that is now looked up for the albums you have songs of.
- **Songs on the Library page show their covers.**
- **Keyboard:** menus take arrows and Escape, and a focused row no longer hides behind the player bar.

Security:

- **A crafted address could make the app open pages on your home network** and hand back what they said. Addresses are
  now checked exactly as they will be opened.
- **A very long crafted title could freeze the app**, and one account's slow music server could hold it up for everyone.
  Both now have limits.
- **An account without its own Navidrome login could change the installation's playlists, shares, stars and ratings.** It
  can now only listen and scrobble; add a login in *Account* for the rest.
- **Saved passwords and keys go only to the address they were saved for.** Change the address and you type them again.
- **Changing a password also ends that account's open audio and download links**, and guessing the current password is
  slowed down.
- **Wrong tokens from one device no longer lock out everyone** who is signed in behind the same proxy.

Fixed:

- **Completing an album could miss songs.** Albums over 25 songs were cut short, those over 100 were refused, and songs
  sharing a title counted as one.
- **Songs by guests and on compilations were filed outside their album.**
- **When the best result could not be downloaded, a wrong song could be taken instead.** The next source is now tried,
  then you are asked.
- **The library was not read without a Spotify connection**, and a new download only appeared after the next refresh.
- **"Led Zeppelin II" counted as owned if you had "Led Zeppelin"**, and albums named "÷" or "+" were treated as one.
- **A song you deleted could not be downloaded again.**
- **Artists gone from Deezer could stop New releases and suggestions** for everyone else.
- **Very long titles lost their file ending** or could not be saved.
- **Songs stopped playing after Navidrome gave them new ids.**
- **A full disk or a lost connection could stop downloads or Spotify sync** until a restart.
- **Changing where the library is read from left every song in it twice.**
- **Artist pages showed at most 50 releases;** now up to 200.

## 1.22.0 (2026-12-23)

- **Ready for Deezer closing its public catalogue (January 2027).** Searching, artist and album pages, New releases,
  suggestions, previews and missing tags can now run on MusicBrainz, ListenBrainz and iTunes. It switches by itself when
  Deezer stops answering, and a notice says so; *Settings > Catalogue* (`CATALOG`) chooses by hand. **Update before
  January:** while Deezer still answers, a background job saves the MusicBrainz id beside each artist's Deezer id, so
  follows, hides and dismissals survive the move. Downloads from Deezer are expected to stop; yt-dlp takes over.
- **Fixed: a download could hang for a very long time when Deezer could not be reached.** Its library repeats a failed
  call without end; it now gives up after three tries and the next source is used.
- **Fixed: missing tags were not filled for a song with an exact title, artist and length but no album.** The match
  fell short by a rounding error.

## 1.21.0 (2026-12-22)

- **A page of your own: Me.** Your picture replaces your name at the top of every page and opens it: Wrapped first (it no
  longer takes a tab in December), then your listening week by week, then *Account settings*. Add a photo there, or keep
  your initial.
- **Your listening, week by week.** This week's minutes and plays against the week before, each day, your top artists,
  tracks and albums, and artists new to you, with a list of the previous weeks back to the start of last year. It reads
  your ListenBrainz history, like Wrapped.
- **Fixed: Wrapped could say "Reading…" forever** when ListenBrainz could not be read; it now shows the error.
- **Fixed: "synced 74 d ago" on a playlist that syncs all the time.** The time shown was when the playlist last
  changed on Spotify; it is now when it was last checked successfully.
- **Fixed: a playlist that could not be synced failed silently.** Its error was cleared at the end of the same sync, and
  *Sync* answered "Synced". The Playlists page now names the playlist and the reason, and *Sync* reports the failure.
- **The Library tabs fit on a phone**, *Listening* included (it was cut off at the edge), and *Shuffle all* is an icon
  beside them instead of a row of its own.

## 1.20.0 (2026-12-22)

- **Suggestions follow what you listen to.** *For you* now goes by what each account played in the last three months
  (its ListenBrainz name, else its Navidrome login; recent plays count more) and by starred albums and artists as well
  as songs, not only by what is in the library. Each suggestion says why it is there: you play, like, have or follow
  someone. Needs *New releases and suggestions* to be on; `SUGGEST_PLAYS` turns the plays off.
- **New: songs to try.** Picked once a day for each account from ListenBrainz's recommendations of songs you have not
  heard and from Deezer's mixes around your top artists, with a preview and a *Queue* button (`SUGGEST_SONGS`). Artists
  you play a lot but have nothing of are listed too, and missing albums start with the artists you play most.
- **Fixed: cancelling a running download did nothing**; it was downloaded and filed anyway. It now stops.
- **New: *Wrong song?*** A finished, failed or skipped item can go back to the Inbox to choose another version or
  search with other words. The file you already have is kept until you delete it.
- **The queue does what it says.** *First* really puts a song ahead of everything (it only passed those of its own
  priority), waiting songs are listed in the order they will run, and *Cancel all* empties the waiting list. Cancelling
  a waiting song, skipping in the Inbox and *Not interested* can be undone, and cancelled songs can be queued again.
- **Fixed:** albums and selections of more than 100 songs could not be queued from the web UI.
- **Playlists:** administrators can pick from their own Spotify playlists instead of pasting a link; the page says when
  Spotify is not connected or the last sync failed; a playlist's own page has *Queue missing* and *Sync*. When the
  library looks empty and playlists stop queueing, the web UI now says so (only the command line did).
- **Smaller fixes in the web UI:** the activity button counts what is running and what waits apart; `/` jumps to the
  search box from any page; library filters and sorting survive going back; results no longer flash while typing, and
  recent searches no longer keep every half-typed word; tabs are titled after their page; Settings asks before unsaved
  changes are lost; the Spotify notice can be dismissed; times in a download's details are local, not UTC.
- **Much faster with a big library.** The Library's artist and album pages, the player's lists and the "do I have
  this?" checks used to read and regroup the whole library each time. It is now grouped once and kept until the
  library changes (also when the command line changed it). Looking a track up by ISRC, done for every track of every
  sync, now uses an index instead of reading the whole table. Measured with 20,000 tracks: an artist page went from
  about 415 ms to 1 ms, 100 ISRC lookups from 330 ms to about 1 ms.
- **Less data over the network.** JSON lists and the web UI's files are sent gzipped to browsers that accept it. The
  Albums page fetches 200 albums at a time instead of all of them, the Queue page no longer re-reads every finished
  download every two seconds, and pages most visits never open (Settings, Wrapped, Listening, Inbox, Account, Help)
  load when first opened.
- **Albums can be sorted** by title, artist, newest or oldest. In the API: `GET /api/library/albums` takes `limit`,
  `offset` and `sort` (without `limit` it still returns them all), and `GET /api/queue` takes `status=unfinished`.
- **Lighter while music plays.** Only the seek bar and the lyrics redraw as a track plays, not the whole page, and the
  saved queue is no longer rewritten every five seconds.
- **Fewer database writes while downloading** (progress is saved at most once a second), connections to the database
  and to Deezer are reused, an artist's Deezer page asks for its parts side by side, and cached cover thumbnails older
  than 90 days are cleaned up.
- **Security: your music server is no longer trusted with what we serve.** Each account may name its own Navidrome
  address, and its answers are passed on from this app's address. Covers are now passed on only as JPEG, PNG, WebP,
  GIF, AVIF or BMP up to 10 MB (an SVG could carry script), audio never as a page, and a redirect to another host is
  refused (it could reach other machines on your network). **If your Navidrome address redirects to another host
  name, enter the final address.** A stream link also stops working once its account is deleted.
- **Security:** `react-router` updated to 7.18.8 (two advisories, neither in a part this app uses).
- **Fixed: a few paused players could freeze the whole app.** Every open audio stream held one of the server's four
  threads. There are now sixteen, and streams may use at most ten.
- **Fixed:** a failed download's *Details* button reloaded the page and stopped the music; a queued track without a
  Spotify id made every playlist track without one count as queued; *Clear completed* could fail on a very long
  history; a JSON body that isn't an object gave a server error on the player's routes; the backup made before an
  upgrade could miss the last changes after an unclean stop.

## 1.19.0 (2026-12-21)

- **Listening: your music server's own lists in the Library.** A new *Listening* tab (shown while the player is on)
  reads your Navidrome: shelves of the albums you played lately, added recently, play most and rate highest, plus a
  random handful; your **favourites** (starred songs, albums and artists); its **genres**, each with its albums and
  songs; and its **playlists**, yours and the ones others share. Everything plays from your library as before: a server
  song is matched to one of your files by the playlist mirror's rules (path, ISRC, artist + title near the duration),
  and the few that match none are counted and left out. An album the library index doesn't hold as one opens on a page
  of its own; covers come from your files, else from the server.
- **Your own playlists on the server.** *Add to playlist* on an album page and in the full-screen player adds the
  tracks to one of your Navidrome playlists, or to a new one; a playlist's page renames it, takes tracks out or deletes
  it. Playlists the Spotify mirror writes stay read-only here (the next mirror would undo the change), and so do other
  people's.
- **Hearts for albums and artists.** Album and artist pages in the Library star them on your music server, next to
  the song heart the full-screen player already had.
- **The next track starts at once.** Thirty seconds before a track ends, the next one's stream is fetched and buffered
  on a second player, so there is no wait for the network between tracks (crossfade uses the same buffered track).
- **Streaming quality.** The sound panel's new *Streaming* setting asks your music server to convert to MP3 at
  96 to 320 kbit/s (less data on a phone), from the next track on; *Original* (the default) plays the files as they
  are. A converted track has no byte ranges to seek by, so seeking it asks for a new stream from that second where the
  server supports it (OpenSubsonic `transcodeOffset`, which the player now looks up).
- **Carry on from another device.** The queue is kept on your music server too (`savePlayQueue`), a few seconds
  after it changes, on pause and every minute while playing; a browser with no queue of its own starts from it, paused
  where it was, and *From another device* in the queue takes over whatever another device or Subsonic app saved last.
- **Long tracks remember where you stopped.** A track of ten minutes or more (a mix, a talk) keeps a bookmark on the
  server as it plays and when you pause, picks up from there next time, and forgets it once played through.
- **More about an artist or album, and the server's own radio.** An artist page shows the biography, their most played
  songs you have, similar artists (yours link to your library, the others to Discover) and *Artist radio*; an album
  page shows its notes. All of it comes from Last.fm through your music server, so it needs the server's Last.fm set
  up. The full-screen player's Similar tab gets *Server radio*: songs like this one, chosen by the server.
- **Listening now, the scan, internet radio, shares and downloads.** Listening shows who is playing what on the server
  right now (yours play from here) and the library scan as it runs; two new tabs list the server's internet radio
  stations (they play straight from the station) and your public share links (copy, take down). *Share* on a track, an
  album or a playlist makes such a link (the server must allow sharing), and the full-screen player can download the
  track's original file.
- New API routes (signed-in, through the account's own Navidrome login): `GET /api/player/shelf`,
  `/server-album`, `/starred`, `/genres`, `/genre`, `/item`; `GET|POST /api/player/playlists`,
  `GET|PATCH|DELETE /api/player/playlists/<id>`; `POST /api/player/item/star`; and the signed
  `GET /api/player/cover/<owner>/<id>` for the server's cover art. Then `GET|PUT /api/player/queue`,
  `/artist-info`, `/album-info`, `/radio`, `/now-playing`, `/server`, `/stations`, `GET|POST /api/player/shares`,
  `DELETE /api/player/shares/<id>`, `POST /api/player/bookmark`, `POST /api/player/download` (a signed
  `GET /api/player/download/<owner>/<id>` link), and `POST /api/player/stream` takes `bitrate` and `offset`.

## 1.18.3 (2026-12-21)

- **The player no longer loses album covers.** Your own albums' covers are short-lived signed links, and a queue kept
  in the browser (or a page left open for hours) outlived them, so the player showed a letter instead of the cover; an
  expired link is now signed again (new `GET /api/library/cover-link/<name>`, signed-in only). And one cover that
  failed no longer keeps the next tracks' covers blank in the player bar.
- **Going Back lands where you were.** Coming back from an album or a single to an artist (or any page) returns to
  the same scroll position instead of the top, and the artist page keeps the *Albums* or *Singles & EPs* tab you chose
  (it is now in the address, `?tab=singles`). Opening a new page starts at its top.

## 1.18.2 (2026-12-12)

- **The installed app stays signed in.** Opening the home-screen app (iOS above all) asked for the password every
  time, even a few seconds after closing it: the session was kept for the browser tab only, and every launch is a new
  tab there. An account's session is now kept on the device until *Sign out* or 14 days unused; signing in with the
  API token still lasts for the tab only.
- **Music starts again after another app took the sound.** Opening another app paused the player and Play then did
  nothing: on iOS the sound engine is left "interrupted" (it was only woken when "suspended"), and the paused track's
  stream could be dead. Play now wakes it, and fetches a fresh link and resumes at the same spot if it has to; a track
  that dies while paused in the background is no longer skipped.
- **The lock screen's cover should open Music Grabber, not some other installed web app.** The app now declares its own
  identity (`id` in the manifest) instead of the bare `/` that many web apps share and iOS appeared to mix up. Remove
  the app from the Home Screen and add it again once to pick this up.
- **The Sign in button, the player bar's Play/Pause and the other filled buttons stay readable.** Hovering (and on a
  phone, the hover a tap leaves behind) turned their background to paper while the text or icon stayed paper-coloured;
  touch screens no longer get hover styling on buttons at all.

## 1.18.1 (2026-12-11)

- **The full-screen player's cover is no longer cropped.** In a short window the cover used to be squashed into a wide
  strip with its top and bottom cut off; it now stays square and shrinks to fit.

## 1.18.0 (2026-12-11)

- **People and API keys moved to Settings.** They were on *Account*, mixed in with your own theme and password; now
  *Account* is only yours and every administration section is on *Settings*, which opens with a row of links to its
  sections: People, Connections, Downloads, Filing, Notifications, New releases, API keys, System.
- **Settings, regrouped.** ntfy has its own *Notifications* section (its *Ping for every finished track* switch used to
  sit under BPM Tagger), the restart button and the server facts have their own *System* section at the end, and
  *Filing* holds only the path template. Sections share one width, so fields no longer stretch across a wide screen.
- **Options that depend on a switch stay hidden until it's on:** the parts of *New releases and suggestions* show only
  once the feature is on.
- **Every on/off choice is a switch** instead of a checkbox: the settings, API key scopes, watching and mirroring a
  playlist, and the equalizer.
- **BPM Tagger's admin can be picked as a person's BPM Tagger account.** BPM Tagger's admin now has a library of their
  own (BPM Tagger 2.25.0), so what you queue can go into it like anyone else's.

## 1.17.1 (2026-12-10)

- **Fix: music stopped when the app left the screen on iPhone and iPad.** The player sent every track through Web
  Audio (for levelling, the equalizer, crossfade and the visualizer), and iOS suspends Web Audio when the app is in
  the background, so the sound stopped with it. There, tracks now play as plain audio, which keeps playing with the
  lock-screen controls, unless the equalizer or crossfade is on (they need Web Audio; the Sound sheet says so).
  The visualizer, levelling and the in-app volume slider work there only while one of them is on; the phone's volume
  buttons always do. Coming back to the app wakes the sound if the system suspended it. Other devices are unchanged.
- **Fix: the full-screen player's close and Sound buttons were invisible on iPhone and iPad** (still there to tap).
  An icon button's icon now always has a size; Safari drew an icon without one at zero width.

## 1.17.0 (2026-12-10)

New variable and setting `FILL_METADATA` (default `true`); new `grab_queue` columns `dz_track_id` and `genre`
(added on start).

- **Downloads get complete tags, genre included.** Before each download, whatever its queue item lacks
  (album, album artist, track and disc number, year, ISRC, duration, cover, genre) is filled from Deezer's
  catalogue: the song is found by its Deezer id, else its ISRC, else a confident artist + title search. Only
  blanks are filled. Album details come only from the same release, never from another album the recording
  also appears on. The genre is the Deezer album's, written as the file's genre tag (it was never written
  before). The item's history says what was filled. Off in **Settings → Downloads** or with `FILL_METADATA=false`.
- **Typed requests are spelled right.** A request that is just a title and an artist (typed, or sent by
  another app) takes the catalogue's spelling once it is matched, so a request for "Megadeath – Psychotron"
  is tagged and filed as Megadeth, with its album, track number and year.
- **Fix: title + artist requests now match Spotify at all.** Their missing duration held the match score
  near 0.77, under the 0.9 needed, so they were never completed from Spotify. An exact title, a near-exact
  artist and no variant mismatch (live, demo, remix...) now count as a match for them.
- **Fix: a Spotify match no longer overwrites what a track already has.** It replaced the track number, disc
  and year with the match's, even when empty or from another release (the original album instead of the
  compilation queued from Browse). It now fills blanks only, and album details only from the same album.

## 1.16.0 (2026-12-10)

New routes `POST /api/settings/restart` and `POST /api/settings/test-tagger`. `BPM_TAGGER_API_KEY` may now be
kept in `settings.json` (it is no longer environment-only).

- **Restart from Settings.** *Restart Music Grabber* (Settings → Filing, and a *Restart now* banner after saving
  a change that needs one) shuts down cleanly and starts again in place; the container keeps running and
  downloads in progress are picked up again. Changing the BPM Tagger address with `ANALYSIS=api` now says it
  needs a restart, since that mode connects at start.
- **The BPM Tagger link is set up in Settings.** **Settings → Connections → BPM Tagger** takes the address and
  the API key (stored on this server like the Deezer ARL: `settings.json`, mode 0600, never shown again; empty
  goes back to the environment), with a **Test** button that checks what you typed before saving. Takes effect
  at once.

## 1.15.0 (2026-12-10)

New table `tagger_claims`; new variable `BPM_TAGGER_API_KEY`; new route `GET /api/users/tagger-accounts`;
`PATCH /api/users/<id>` takes `tagger_account`, and `/api/users` returns `tagger_account` and `tagger_source`.

- **Each person's music in their BPM Tagger library.** With `BPM_TAGGER_URL` and `BPM_TAGGER_API_KEY` (a
  BPM Tagger key with the `ingest` scope; needs BPM Tagger 2.24.0 or later), what a person queues from Browse,
  Discover or new releases also joins their library on BPM Tagger, songs it already had included. Their BPM
  Tagger account is the one an administrator picks on **Account → People**, else the one their own library
  login proves when it points at BPM Tagger. Queue items show it ("requested by ana for anabela"). Claims
  are sent in the background and retried until BPM Tagger has scanned the song (up to 30 days); a song they
  removed there stays removed.

## 1.14.0 (2026-12-10)

No schema or configuration changes. New routes: `GET /api/player/similar`, `POST /api/player/star` and
`POST /api/player/rate`; `POST /api/player/stream` also returns the track's `replay_gain`.

- **Sound in the full-screen player** (the sliders button, top right): a 10-band equalizer with presets, crossfade
  between tracks (off, or up to 12 seconds), and a visualizer under the cover (bars, a waveform, or off). Settings
  are kept in this browser. The visualizer starts off when your system asks for reduced motion.
- **Volume and mute**, in the full-screen player and in the bar on wider screens.
- **Volume levelling** from ReplayGain, on by default: every track at the same loudness, or whole albums (their quiet
  songs stay quiet), or off, under Sound. The gain comes from your music server (Navidrome sends it), else from the
  file's own tags; a track with none plays 6 dB lower, about where tagged modern masters land. A boost never goes past
  the track's peak.
- **The queue**: drag a track by its handle (or focus the handle and press ↑/↓) to move it, and remove it with the
  cross, in the queue sheet and in Up next. The queue comes back after a reload, paused at the same place in the same
  track; press play to carry on.
- **Star and rate** the playing track (a heart and one to five stars, above the seek bar). Both are saved on your own
  music server login, so Navidrome and your suggestions see them; tapping the current rating clears it.
- **Repeat**: the queue, or one track, from the button right of Next.
- **Similar**: a third tab beside Lyrics and Up next lists artists like the one playing (Deezer's "fans also like").
  Those in your library link to their page and make a mix of your own tracks to play next or add at the end; the
  others link to their Deezer page, where you can grab them.
- **Keys** while something plays: Space plays or pauses, ←/→ skip 5 seconds, Shift+←/→ the previous or next track,
  M mutes, and ↑/↓ change the volume in the full-screen player.
- Fixed: skipping tracks in the full-screen player stacked each new cover on top of the old ones.
- Fixed: the first lyric line sat under the top fade and looked dimmed.

## 1.13.0 (2026-12-10)

No schema changes; `settings.json` can now hold `spotify_client_id` and `spotify_client_secret`.

- **The Spotify app in Settings**: the client ID and secret can be set under Connections instead of
  `SPOTIFY_CLIENT_ID` / `SPOTIFY_CLIENT_SECRET`, and take effect at once (no restart). Like the Deezer ARL, they are
  kept in `settings.json` (mode 0600) and the secret is never shown again. A new secret for the same app keeps you
  connected; a different client ID disconnects Spotify, since a login belongs to the app that made it, and says to
  connect again. `SPOTIFY_REDIRECT_URI` and `API_TOKEN` stay in the environment.
- Clearing the Spotify app or the Deezer ARL in Settings now goes back to the environment's value (it used to leave
  them empty until a restart).
- Clicking into a stored secret in Settings and leaving it empty no longer marks it as changed, so saving can't
  erase it by accident.

## 1.12.0 (2026-12-10)

No schema or configuration changes.

- **Motion across the app**: pages fade in when you move between them, lists and grids arrive in a quick cascade, and
  covers fade in as they load. Buttons press, tiles lift onto a hard shadow on hover, the nav underline and tab-bar
  marker draw in, and progress rings glide between values. Sheets, the play queue and toasts slide in from where they
  live.
- **The player moves too**: the bar rises in, a new track crossfades its title and cover, play and pause swap with a
  small pop, the full-screen player slides up and back down when it closes, and the track that's playing shows three
  bouncing bars in the album list and the queue (still while paused).
- All of it is off when your system asks for reduced motion.

## 1.11.1 (2026-12-10)

No schema or configuration changes.

- **The full-screen player on a phone** no longer stacks the lyrics under the cover, pushing the cover and controls off
  the screen. It shows the cover large with the controls; **Lyrics** and **Up next** under the controls swap the cover
  for a small one above the lyrics or the queue, with the controls kept at the bottom (tap again, or the small cover,
  to go back).
- The lyrics and queue on the full-screen player scroll without a visible scrollbar and fade at the edges; the cover
  shrinks on short screens so the controls always fit, the cover and controls sit in the middle of the screen, and the
  page behind no longer shows a scrollbar while the player is open.

## 1.11.0 (2026-12-09)

No schema or configuration changes.

- **A full-screen player**: tap the track in the player bar (or the full-screen button) for the cover large, every
  artist the track credits and its album and year (each a link into the library), the controls with times, and the
  lyrics beside them, or what plays next. Synced lyrics follow the song and a tap on a line jumps there. Lyrics come
  from Navidrome (embedded tags and `.lrc` files, through OpenSubsonic `getLyricsBySongId`), or from LRCLIB when the
  server has none (`GET /api/player/track?path=`).

## 1.10.0 (2026-12-09)

No schema or configuration changes.

- **Your top 50 on every Wrapped year**: the year's 50 most played tracks, matched to your library. Play, shuffle or
  queue the ones you have with the library player. The ones you don't have any more are listed with a **Find it** link
  to Discover, so you can track them down and queue them again (`GET /api/wrapped/<year>/top-tracks`).

## 1.9.1 (2026-12-09)

No schema or configuration changes.

- **Test your Navidrome login** before saving it: a Test button on the Account page signs in with what you typed (or
  the saved password) and says which server answered, without saving anything (`POST /api/me/navidrome/test`).
- The Navidrome server address field now looks like the other fields (URL and email inputs had no styling).
- The People and API keys sections on the Account page say that only administrators see them.

## 1.9.0 (2026-12-09)

New table `user_subsonic`; `artist_taste` gains an account column (the old one, a cache of stars, is dropped and read
again). Created on start; no configuration changes.

- **Your own Navidrome user, per account**: add your Navidrome server address, user name and password on the Account
  page. The library player then plays and scrobbles as you, so your plays count as yours in Navidrome and reach your
  ListenBrainz and your Wrapped; your starred songs weigh your own "Artists you may like". Accounts without one keep
  using the installation's `NAVIDROME_*` login (or the library server), which the playlist mirror and the rescan hook
  still use. The login is checked with Navidrome before it is saved and the password is never shown again.

## 1.8.0 (2026-12-07)

New tables `lb_recordings` and `mb_releases` (created on start). No configuration changes.

- **Listen to your library in the web UI**, through Navidrome: Play, Shuffle and Add to queue on albums and artists,
  play or queue single tracks, and Shuffle all. A player bar with the queue, lock-screen controls, and scrobbles to
  Navidrome. It uses the existing `NAVIDROME_*` settings (else the `LIBRARY_INDEX=opensubsonic` server); nothing new to
  configure. See "Listening to your library" in the README.

- **More Wrapped cards**: your sonic age, how many genres you played and what kind of listener that makes you
  (Devoted, Curious, Explorer or Omnivore), the languages of your albums, where your music is from, discoveries
  (artists new to you that year), your longest listening session with your night and weekend shares, and a song from
  your soulmate (your closest ListenBrainz listener's favourite that you never played). The story gains slides for
  them and for your top albums. The data comes from ListenBrainz's metadata API and the MusicBrainz API (at most one
  request a second each), looked up in the background after a year is read and kept in two new tables,
  `lb_recordings` and `mb_releases` (created on start). See the README's "Wrapped".

## 1.7.1 (2026-12-07)

No app changes; this republishes 1.7.0, whose Docker image was never published.

- Image build: the web UI is built once on the build machine's own platform instead of again under
  arm64 emulation, where `npm ci` could crash and hang the publish job.

## 1.7.0 (2026-12-07)

New tables `lb_listens`, `lb_years` and `lb_extras` (created on start). No configuration changes. The UI now allows images from
`coverartarchive.org`, `archive.org` and `*.archive.org` (album covers on Wrapped).

### Added
- **Wrapped: your year of listening, from ListenBrainz.** Add your ListenBrainz user name (Wrapped page or Account) and
  get minutes and plays, top artists, tracks and albums, month and hour charts, your longest streak, busiest day, the
  track on repeat, and how much of it Music Grabber filed. The current year opens on 1 December with its own tab for the
  month; earlier years are always there, and **Refresh** re-reads a year (after importing older plays, say). Listens are
  read from ListenBrainz's public API at most once a second and kept in the database. See the README's "Wrapped".
- **Play your year, like a story.** A full-screen presentation of your Wrapped, card by card, with previews of your top
  songs playing underneath. Made for phones and the installed app: tap to move, hold to pause, swipe down to close.
- **Your biggest-fan rank and taste twins.** Wrapped shows the artist you are the biggest fan of (your rank among their
  ListenBrainz listeners), your closest listeners on ListenBrainz, and how close your year was to the other people on
  this Music Grabber.

## 1.6.0 (2026-11-04)

The database gains one nullable column (`grab_queue.requested_for`) on first start; a `.bak-<version>` copy is written first.

### Added
- **Follow requests made by other apps more easily.** `POST /api/v1/requests` takes an optional `requested_for` (the
  person who asked, shown in the Queue as "requested by BPM Tagger for ana"). `GET /api/v1/requests?ids=1,2,3` returns
  up to 200 statuses in one call, and each status now carries `needs_choice` (waiting in the Inbox) and, once done,
  `path`, the file relative to the music folder.
- **The Queue shows which account queued a download** from Discover, an artist or an album page.

### Changed
- **`already_queued` now returns the `id` and `status` of the item already in flight**, and any key with the `request`
  scope may read any request's status, so a request that joined someone else's download can still be followed.

### Fixed
- **The Library tab is now highlighted on the library's Artists and Albums pages**, not only on Playlists.

## 1.5.1 (2026-11-03)

UI only. No database or configuration changes.

### Fixed
- **The Account page could not create a `stats` API key.** The key form listed only four scopes, so the `stats` scope added in 1.5.0 was
  reachable only from the CLI. It is now a checkbox ("Read dashboard stats").

## 1.5.0 (2026-11-01)

No database or configuration changes.

### Added
- **A read-only stats feed for dashboards.** `GET /api/v1/stats` returns flat JSON: queue counts by state, files grabbed this
  week/month/year/ever (Europe/Lisbon calendar, weeks from Monday), the last successful grab, the provider success rate,
  watched playlists, library size and the new-release counts. It needs an API key with the new `stats` scope
  (`keys create NAME --scopes stats`). See the README's "Stats for dashboards".

## 1.4.1 (2026-10-29)

Layout only. No database or configuration changes.

### Fixed
- **A long unbroken title made one tile and its cover bigger than the rest** (an album called "Decksandrumsandrockandroll"
  widened its grid cell, and the cover, which fills the tile, grew with it). Tiles now stay the width of their column. Titles
  and the line under them are cut after two lines with an ellipsis (hover shows the full text), and each reserves two lines,
  so a row of tiles is the same height whatever the names are.

## 1.4.0 (2026-10-29)

No database changes. A `covers/` folder of small thumbnails is created next to the database as albums are shown.

### Added
- **Album covers from your own files.** The Albums, Artists and album pages now show the picture embedded in the album's
  tracks (the first of up to three that has one), shrunk to 400 px and cached under `covers/` next to the database, so
  the exact cover of your files appears with no Deezer calls. Albums whose files carry no picture fall back to the Deezer
  cover New releases cached, then to the letter. Served through short-lived signed links (the same idea as the 30-second
  clips), since an image tag cannot send the login; only paths the library index knows, inside the library folder, are read.

## 1.3.2 (2026-10-29)

No database or configuration changes.

### Changed
- **Photos and covers for the whole library.** The background pass used to look only at the artists New releases cares
  about (3+ tracks), so most of a big library kept letter placeholders. It now also matches every other artist on Deezer
  for a photo and reads their albums once for covers (40 artists and 60 album lists per pass), without adding them to
  New releases or the suggestions. **Check now** keeps running passes until everything has been looked at, and the New
  releases page shows how many library artists are matched and have a photo.

## 1.3.1 (2026-10-29)

No database or configuration changes.

### Added
- **How much of each release you own, on an artist's page.** Albums, singles and EPs get a note: "In library", "2 of 4 in
  library" or, when Deezer's list does not say how long it is, "2 tracks in library". Matched by title like the suggestions
  (a "Deluxe" counts as the album; a single counts when its track is anywhere in your library). A release's length is read
  from Deezer only when you own part of it, at most 12 per page view, and remembered while the app runs.

### Changed
- "Fans also like" on an artist's page wraps onto several lines instead of scrolling sideways (the Related panel on the
  Tracks list still scrolls).

## 1.3.0 (2026-10-29)

Browse your own library by artist and album. The database gains one nullable column (`artist_map.image_url`) on first start; a `.bak-1.3.0` copy is written first.

### Added
- **Library browser.** The Library page now switches between **Playlists / Artists / Albums / Tracks** (Tracks is the
  old Owned tracks list). Artists lists everyone in your library (filterable); an artist page shows the albums you have
  of theirs and the ones they appear on; an album page lists the tracks you own, read-only. Artists and albums are grouped
  by name, ignoring case and accents, with "feat." and "A, B" credits counted for each name and edition words such as
  "(Deluxe)" folded into the album; compilations are filed under "Various Artists". Each page links across to the Deezer
  artist or album (to see and queue what is missing), and an opened row in Tracks links to its local artist and album.
  Photos and covers are the ones New releases already cached (artist photos are now kept when an artist is matched, and
  looked up once for artists matched earlier); nothing is fetched while you browse, and what is not matched shows a
  letter placeholder. `GET /api/library/{artists,artist,albums,album}`.

## 1.2.1 (2026-10-29)

Layout and colour fixes. No database or configuration changes.

### Fixed
- The "N downloading" button no longer sits inside the header row, where it pushed the header past the edge of a
  narrower window (and added a horizontal scrollbar). On a wide screen it now floats just under the header, top right.
- Drop-down lists (Settings, Account) showed light text on a white list in dark mode; the options now use the page colours.
- **Owned tracks: "Fans also like" no longer overflows the page.** An opened Related row stretched the whole list wider
  than the screen on phones; the artist chips now scroll sideways inside the row instead.

## 1.2.0 (2026-10-28)

### Added
- **Related, on the Owned tracks list.** Open a row to see where the track sits on Deezer: links to its artist page,
  album page and the track on Deezer, plus the artist's "fans also like" as chips. The file's ISRC names all of it
  exactly; without one only the artist is matched (the artist map from New releases, then an equal-name search) and
  the album and track are left out; if nothing is certain the row says so. Looked up only when a row is opened.
  `GET /api/library/related?path=`.

## 1.1.4 (2026-10-28)

### Added
- A track Deezer has no preview for is marked **No preview on Deezer** (with a hover note that Deezer then usually
  cannot download it either, so it comes from YouTube), on search results, artist pages and album pages.

## 1.1.3 (2026-10-28)

### Fixed
- **Album pages had no preview.** Each numbered track row now has a small play button (30 seconds, the shared
  player); a track Deezer has no preview for keeps an empty slot so the titles stay in line.

## 1.1.2 (2026-10-28)

A small follow-up: previews on the suggestion tiles, and a tidier header. No database or configuration changes.

### Added
- **Preview on the tiles** of For you and New releases: a Preview button plays 30 seconds of an artist's most
  popular track, or of an album's first track, without leaving the page. The track list is read from Deezer
  when you press it (and cached), and the button says so when there is no preview.

### Changed
- The Settings gear and the Help "?" in the header are plain icons (underlined when current) instead of circled.

## 1.1.1 (2026-10-28)

A small follow-up to 1.1.0: the new pages move to the front of the app. No database or configuration changes.

### Changed
- **"For you" is the home page** while New releases and suggestions are on: a preview of the new releases, then
  artists you may like and albums you're missing. It is the first tab; Discover moved to `/discover` (second
  tab). With the feature off nothing changes except that the home page opens Discover. `/for-you` still works.
- **Settings moved out of the tab bar** to a gear icon in the header (administrators) and a button on the
  Account page, to make room.
- The action buttons under the suggestion and release tiles line up across a row and start at the tile's edge.

## 1.1.0 (2026-10-28)

Adds an integration API for other apps (BPM Tagger can request a track), New releases from your artists, and
"For you" suggestions. Everything new is off by default or additive: nothing changes for an existing
install until you create an API key or switch New releases on (Settings, or `RELEASES_ENABLED=true`). The
database gains tables and two queue columns on first start (additive; a `.bak-1.1.0` copy is written first).

### Added
- **ntfy ping for new releases** (`RELEASES_NOTIFY`, off by default, also in Settings): one notification per
  pass for releases not announced yet; the first run only records what is already known.
- **`GET /api/v1/suggestions` and `/api/v1/releases`** for other apps, behind a new `suggestions` key scope
  (read-only, unfiltered by any account's hides).
- **Suggestions ("For you")**, on the same switch as New releases and each part with its own switch in
  Settings (applied without a restart): *albums you're missing* from artists you own, and *artists you may
  like* (Deezer's related artists of your top artists, weighted by tracks owned and songs you starred in
  BPM Tagger/Navidrome). Per account: not interested, hide artist, a hidden list to undo.
  `RELEASES_ENABLED`, `SUGGEST_GAPS`, `SUGGEST_ARTISTS` and `SUGGEST_STARS` are all runtime settings now.
- **New releases** (off by default, `RELEASES_ENABLED=true`): a page, linked from Discover, of albums,
  singles and EPs from the last 90 days by artists you own (3+ tracks), artists on watched playlists and
  artists you follow. Artists are matched to Deezer by ISRC, else by an equal name, else left out. Per
  account: follow an artist from its page, hide an artist, or dismiss one release, with a list to undo.
  Reads Deezer's public catalogue in the background (once per artist per `RELEASES_REFRESH_HOURS`).
  CLI `releases list|refresh`. Design: `docs/plans/integration-and-suggestions.md`.
- **Integration API for other apps.** Administrators create named API keys (Account page, or `keys
  create NAME --scopes request,browse,library`); the key is shown once and stored hashed, can be revoked,
  and works only on the new `/api/v1`: `GET /search`, `/artist/<id>`, `/album/<id>`, `POST /requests`
  (by Deezer id, ISRC, or title + artist; answers `queued`, `in_library`, `already_queued` or, for a
  repeated `source_ref`, `already_requested`), `GET /requests/<id>` (a key sees only its own) and
  `GET /library/has`. Queue items record who asked (`requested_by`, `source_ref`) and the Queue shows it.
  Design: `docs/plans/integration-and-suggestions.md`.

### Changed
- CI keeps pytest below 9.2 (streamrip's pytest-asyncio 0.21 breaks collection on it).
- The compose examples use `gatoserio/bpm-tagger:latest` again: BPM Tagger 2.19.0, the grabber-free build, is stable.

## 1.0.0 (2026-10-25)

First stable release. It is 1.0.0-rc.4 plus the fixes below; the stability promise in the README
(CLI, JSON API, environment variable names and `settings.json` keys stay compatible within 1.x) applies
from here. What is deliberately not in 1.0 is listed in the README under "Not in 1.0": a per-file scan
trigger in BPM Tagger, the Suggestions page, and a verified Mediarium contract.

### Fixed
- **BPM and loudness results for files BPM Tagger moved:** the result line used to wait for the next
  library refresh (up to 30 minutes) when BPM Tagger moved a file out of the intake folder. The check now
  refreshes the library index itself when it cannot find a file: about every 2 minutes for items filed in
  the last hour, every 15 minutes after that.
- **Queue rows:** a long title ran under the status badge on a phone; it now wraps inside its column.

## 1.0.0-rc.4 (2026-10-25)

Fourth release candidate: previews in the Inbox (30 seconds of each Deezer and YouTube candidate, and of
the original track) and the BPM and loudness BPM Tagger wrote, shown on the queue item. Please try ▶ on a
YouTube candidate in the Inbox (the first press takes a few seconds; if it cannot make a clip you get a
Listen link), and grab one track to see its `analysis_result` line appear in the queue item's history.

### Added
- **The BPM and loudness BPM Tagger wrote show up in Music Grabber.** The queue item's history used to
  stop at "BPM Tagger will analyse it". With `ANALYSIS=intake` or `api` a read-only check (about once a
  minute, for 24 hours after filing) now adds `analysis_result: 117 BPM, ReplayGain -9.9 dB (peak 0.98)`
  once the file carries BPM Tagger's tags (ID3, MP4 and Vorbis). It never modifies the file, and finds it
  by Spotify id through the library index if BPM Tagger moved it.
- **Preview a track in the Inbox before choosing it.** Each Deezer candidate has a ▶ (30 seconds, fetched
  when you press it), the original track has one too (found on Deezer by its ISRC), and a YouTube
  candidate has a ▶ too: the server fetches the audio with yt-dlp, cuts 30 seconds out of it with ffmpeg (a
  quarter of the way in) and serves that small MP3 from a cache under the data folder (`previews/`, cleared
  after an hour, at most 60 clips, two made at a time) through a short-lived signed link. If a clip cannot
  be made the button turns into a *Listen ↗* link that opens the video in a new tab. CLI
  `inbox preview ID [CANDIDATE]`, API `GET /api/inbox/<id>/preview?candidate=`.

## 1.0.0-rc.3 (2026-10-24)

Third release candidate: the phone fixes (installable app, no focus zoom, readable Inbox titles) and a
list of the tracks you already own. Please check, on a phone, that the app installs with its icon, that
the bottom bar is fully visible and that tapping a field does not zoom; then do one Deezer download.

### Added
- **Browse the tracks you already own.** The library index could only be searched (Discover marks owned
  tracks) or counted; now it can be listed: web UI Library, "Owned tracks" (filter as you type, 100 at a
  time), `python -m music_grabber library list [WORDS] [--limit N --offset N]`, and
  `GET /api/library?q=&limit=&offset=`. Filtering matches every word against title, artist, album or path, ignoring case and accents
  ("nao" finds "Não").

### Fixed
- **Installing the web UI as an app (PWA) on a phone.** The home-screen icon was missing and the bottom
  tab bar sat below the visible area until you scrolled. The UI now ships a web app manifest
  (`display: standalone`), real PNG icons (192, 512, maskable, and the 180 px `apple-touch-icon` iOS needs),
  `favicon.ico` and `favicon.svg`, all served from the root: they used to fall through to `index.html`.
  The page also declares `viewport-fit=cover`, pads the top bar for the notch and sizes the body to the
  dynamic viewport. Already-installed copies need to be removed and added again to pick up the icon.
- **iOS zoomed the page when you tapped a text field.** Form controls are now at least 16px, which stops
  Safari's focus zoom (the page itself is unchanged and can still be pinch-zoomed).
- **Inbox candidates** wrap long titles and album names instead of cutting them with an ellipsis, so on a phone
  you can tell the versions apart before choosing.

### Release
- CI and the publish workflow install ffmpeg through `scripts/ci-install-ffmpeg.sh` (apt retries, per-attempt timeouts, three
  attempts) and every job has a `timeout-minutes`, so a stuck apt mirror fails fast instead of stalling for 25+ minutes.

## 1.0.0-rc.2 (2026-10-23)

Second release candidate: a current Pillow in the image (it was 10.4 with 63 advisories, held back by
streamrip's pin) and a `status` that remembers the last sync. Please do one real Deezer download on this
image: the Deezer path needs an ARL and is not covered by the automated tests.

### Security
- **Pillow is now 12.3 or newer** (was 10.4, with 63 advisories). streamrip 2.1.0 pins `Pillow<11`, so
  `requirements-pillow.txt` installs a current Pillow as a second step after `requirements.txt` (the image,
  CI and the publish workflow all do; the image build fails unless it is Pillow 12+). pip prints a
  dependency-conflict note for streamrip; that is expected. Local development needs the same extra
  `pip install -r requirements-pillow.txt` (README, "Development").

### Fixed
- **`status` no longer says `Last sync never` from the CLI.** The last Spotify sync time is persisted
  (`app_counters.last_sync_epoch`) and reported together with the running server's own, so
  `python -m music_grabber status`, `--remote` and `GET /api/status` all agree. The sync loop still syncs
  once at server start.

## 1.0.0-rc.1 (2026-10-23)

Release candidate for 1.0.0: the first image published to Docker Hub (only as `1.0.0-rc.1`, never
`latest`). It exercises the publish workflow and the multi-arch build; please report anything that
behaves differently from the README. The stability promise in the README applies from 1.0.0.

### Added
- **Navidrome playlist mirror (Q5).** `PLAYLIST_MIRROR=navidrome` writes each watched playlist to
  Navidrome as `Spotify: <name>` with the tracks matched in the library, so BPM Tagger's Run/Listen pages
  can use them again. Off by default; one-way; only touches playlists it created (recorded id +
  `music-grabber:<id>` comment); never overwrites a same-named playlist, never recreates one you deleted,
  never deletes unless asked; no write when nothing changed. CLI `playlist mirror [ID] [--on|--off|--reset|--remove]`,
  `GET /api/mirror`, `POST /api/mirror/run`, `POST /api/playlists/<id>/mirror` (administrators), a switch
  and state on the Playlists page. New env vars `PLAYLIST_MIRROR`, `MIRROR_PREFIX`. Tracks are matched to
  Navidrome songs by path, then ISRC, then artist + title (+ duration): newer Navidrome reports a display
  path instead of the real one. Checked against a real Navidrome container (create, replace, empty,
  adoption, rename, collision, remove).
- **Spotify id tag (Q3).** Grabbed files carry the Spotify track id in a `SPOTIFY_TRACK_ID` tag (ID3
  `TXXX`, Vorbis comment). The filesystem index reads it, so a moved or renamed grabbed file is still
  "have", and `ledger rebuild` (CLI, `POST /api/ledger/rebuild`) restores the ledger from the tags
  (add-only). `WRITE_SPOTIFY_ID_TAG=false` turns it off; existing files are never rewritten.

### Changed
- `status` / the API report Spotify as **not connected** when a token exists but `SPOTIFY_CLIENT_ID` /
  `SECRET` are unset (an imported token cannot refresh without them).
- `import-bpm-tagger` re-roots each queue item's `final_path` into this library (or clears it when it
  was outside BPM Tagger's `MUSIC_DIR`) instead of keeping BPM Tagger's absolute path.
- The compose examples use `gatoserio/bpm-tagger:beta` until BPM Tagger's stable release.

### Documentation
- README "Stability": what stays compatible within 1.x. Migration guide: `inbox research-all` for
  imported Inbox items without candidates. `docs/security.md`: root user and no HEALTHCHECK stated
  plainly, plus the pre-1.0 `pip-audit` / `npm audit` findings.

### Tests
- The suite is green on a Windows checkout: POSIX-only tests are skipped on `win32` (CI stays the reference).

### Fixed (found verifying the import on a real BPM Tagger 2.18.2 database)
- **An empty library index no longer queues a whole playlist.** A wrong or unmounted library path
  made every watched track "missing" and sync queued all of them for download. On an install that has grabbed or
  imported before, an index with no files at all makes sync match but queue nothing by itself;
  `status` and the log say so.
- CLI: `playlist queue-missing ID` (the web UI's *Queue missing*).
- `import-env` no longer copies BPM Tagger's `ui_public_url` (it would have pointed ntfy links at
  BPM Tagger); it reminds you to set Music Grabber's own.
- `import-bpm-tagger` warns when managed files are not under `--source-music-dir` instead of
  silently keeping their absolute paths in the ledger.

### Release
- CI builds the Docker image on every change (not pushed), so a broken Dockerfile shows up in the PR.
- `docs/plans/1.0-readiness.md`: what was verified on a real database and the 1.0.0 checklist.

### Redesign
- **The web UI is rebuilt** around browsing: Discover (search Deezer for songs, artists, albums),
  artist pages (popular, albums vs singles, related artists), album pages (queue all / missing /
  selected), 30-second previews, and a live state on every song (queue, queued, progress ring,
  in library, needs you, failed + retry). Instant feedback: optimistic *Queuing…*, toasts with
  **Undo**, a floating activity tray, and a toast when a download finishes or fails. New Settings
  page. Mobile-first with a tab bar and a distinctive "liner notes" look (warm paper and ink, serif
  names, one vermilion signal colour, light/dark by system preference); no external fonts.
- API: `/api/browse/*` and `/api/activity`; CSP allows Deezer/Spotify image CDNs and Deezer previews only.

### Release
- `docker-publish.yml` now publishes `gatoserio/music-grabber` (linux/amd64 + arm64) to Docker Hub when a
  **GitHub release is published**, after checking that the tag is `v<VERSION>`, `CHANGELOG.md` has a
  section for it and the tests pass. Stable releases also move `:latest`, `:<major>.<minor>` and
  `:<major>`; pre-releases only get their exact tag. A typed-confirmation manual run remains.

### Accounts
- **User accounts and a login page.** Username + password sign-in (scrypt hashes, server-side
  sessions that expire after 14 days of disuse), a first-run screen that creates the administrator
  (needs `API_TOKEN`), roles (admin / user), and an **Account** page: theme, preview volume,
  change password, and for admins add / promote / reset / delete people. Settings, Spotify and
  accounts are admin-only. `API_TOKEN` keeps working as an admin key for scripts and recovery.
- CLI: `users list|add|passwd|role|delete` (passwords from a hidden prompt or stdin).
- API: `/api/auth/{state,login,setup,logout}`, `/api/me`, `/api/me/{password,prefs}`, `/api/users`.

### Security
- Security review (`docs/security.md`): wrong-token lockout (429), SSRF/size guard on cover downloads,
  stricter URL settings, column allowlist in the queue update, owner-only database file, `/healthz`
  no longer reveals the version, JSON for unexpected errors, `react-router` upgraded (0 npm
  advisories). Pillow stays pinned by streamrip (mitigated, documented).

### Added
- **Help** page (`/help`, the **?** in the header): setup order, finding and queueing music, badge
  legend, Queue/Inbox, playlists, settings, troubleshooting and safe-use tips.

### Fixed
- ntfy pings whose title contained a non-Latin-1 character (an en dash, accents) were silently never sent.
- The Deezer ISRC lookup on enqueue never ran since the extraction (a wrong relative import hidden by
  a best-effort `except`); queueing a catalogue track now resolves its ISRC.

### Documentation
- `docs/plans/q3-q5-design.md`: design notes for the Spotify-id file tag and the Navidrome playlist mirror.
- README rewritten around a contents list, setup (Spotify OAuth, Deezer ARL), a troubleshooting
  section and the full configuration table; every variable the code reads is documented, and
  `tests/test_docs.py` fails if one is not.
- Compose examples in `docs/compose/`: standalone, a **shared folder with BPM Tagger** (intake), and
  the full Navidrome + BPM Tagger + Music Grabber stack. Tests keep them honest: only variables the
  code reads, no literal secrets, loopback-only ports, one shared `/music`.
- `docs/migration-from-bpm-tagger.md`: what moves and what does not, step by step, how to back out.

### Added
- **Web UI** (React + TypeScript + Vite + Tailwind-as-utilities, BPM Tagger's tokens and
  conventions), served by the API process: Inbox (candidates, scores, choose / search / skip),
  Queue (active / failed / history, retry, cancel, priority, event log), Playlists (coverage,
  watch, sync, queue missing, tracks by status), *Connect Spotify*. Token sign-in, strict
  same-origin CSP, stacked-card tables on phones. The Docker image builds it in a separate stage;
  CI runs `tsc`, `vitest` and the build.
- **CLI** over a shared operations layer: `status`, `sync`, `playlist`, `queue`, `inbox`
  (`show` lists candidates with scores and the next commands), `settings`, `library refresh`;
  `--json` before or after any command; `--remote URL --token T` drives a running instance.
- **JSON API** (set `API_TOKEN`, 16+ characters): bearer-token auth, no cookies; routes mirror the
  CLI; typed errors; Spotify OAuth `/callback` guarded by a single-use `state`; secrets masked.
- **Settings persistence**: validated runtime changes saved to `settings.json` (0600) and applied
  live (providers, thresholds, output format, path template, ntfy) without a restart.
- **ntfy**: the ambiguity ping carries the CLI command to run; `NTFY_NOTIFY_DONE` silences the
  per-track "done" ping; `settings test-ntfy` / `test-deezer`; credential problems alert once.
- **Import tool**: `import-bpm-tagger DB` (read-only source, `--dry-run`, `--merge`,
  `--include-tokens`) copies Spotify playlists, queue/candidates/events, the counter and managed
  tracks (as ledger rows); `import-env` prints a config block from BPM Tagger's settings.json
  without ever printing secrets.
- **OpenSubsonic library index** (`LIBRARY_INDEX=opensubsonic`, `LIBRARY_URL`, `LIBRARY_API_KEY`
  or `LIBRARY_USER` + `LIBRARY_PASS`): learns what the library has over HTTP from BPM Tagger's
  Subsonic API (`SUBSONIC_ENABLED` there) or from Navidrome. Walks every song with an empty
  `search3` query (falling back to `getAlbumList2` + `getAlbum`), loads the same cache as the
  filesystem source, and never prunes on an error or a partial listing.
- **Analysis modes** (`ANALYSIS=none|intake|api`, `INTAKE_DIR`, `ANALYSIS_WAIT_SECONDS`):
  `intake` files into a folder BPM Tagger's watcher covers and can optionally wait to confirm
  the BPM tag appeared; `api` adds a coalesced scan request to BPM Tagger's HTTP API
  (`BPM_TAGGER_URL`, `BPM_TAGGER_PASSWORD`; not usable with admin two-factor).
- **Post-import hooks** (`POST_IMPORT_HOOKS=mediarium,navidrome`, off by default): one coalesced
  request per burst of placements (trailing debounce, max wait, minimum interval, one dirty
  follow-up). Mediarium: `POST /api/music/import/scan` with `MEDIARIUM_URL` +
  `MEDIARIUM_API_KEY`; a 404 (music module off) pauses it for an hour, 401/403 log one clear
  line and disable it, 429/5xx/network errors back off exponentially. Navidrome: `startScan`.
- Startup validation: a configuration that names something that cannot work (unknown index,
  missing `INTAKE_DIR`, a hook with no URL, ...) exits with code 2 and says what to set.

### Changed
- The Navidrome rescan is no longer fired once per downloaded track; it is a coalesced hook.
- The ledger's `rel_path` is relative to the library root (not the filing root), so it is the
  same whichever analysis mode or intake subfolder filed the file.

### Fixed
- Reopening an existing database crashed (`UNIQUE constraint failed: app_counters.key`) while
  seeding the lifetime counter; every second start of the app hit it.

## 0.1.0 (extraction, never published)

First cut of the Music Grabber as its own project, extracted from BPM Tagger v2.18.2
(see `docs/provenance.md` and `docs/plans/extraction.md`).

### Added
- Own package, config (same env names as BPM Tagger's grabber settings), SQLite database
  and Docker image definition (`gatoserio/music-grabber`, published manually only).
- `python -m music_grabber [run | spotify-login | version]`; `WATCH_PLAYLISTS` registers
  playlists without any network call.
- Library index: a `LibrarySource` port with a standalone filesystem source, loading a
  local cache that matching queries (ISRC, fuzzy). A failed or partial refresh never wipes
  the cache.
- `grabbed_files` ledger (replaces BPM Tagger's `managed` flag and Spotify-id stamp).
- `PostDownloadAnalysis` port (`NoAnalysis` for now); post-placement callback hook point.
- Atomic placement (`.mg_part_<id>.part` then `os.replace`) and startup recovery for items
  that crashed after placing their file.
- Test suite with no real network access: a socket-level guard fails any non-loopback
  connection, Spotify/Deezer/yt-dlp are faked, plus golden tests pinning the duplicated
  text normalizers to BPM Tagger.

### Changed
- No BPM or loudness detection: those belong to BPM Tagger (watch its intake folder).
- The temp file used while placing a track no longer has an audio extension.

### Removed
- Monochrome provider (was on hold), suggestions engine, web UI (a minimal one returns in a
  later release; use `spotify-login` and the logs for now).
