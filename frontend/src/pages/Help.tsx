import { Link } from "react-router-dom";
import type { ReactNode } from "react";

const SECTIONS = [
  ["start", "Getting started"],
  ["find", "Finding and queueing music"],
  ["suggest", "New music for you"],
  ["states", "What the badges mean"],
  ["inbox", "Queue and Inbox"],
  ["playlists", "Watching Spotify playlists"],
  ["listen", "Listening to your library"],
  ["insights", "Me: your weeks"],
  ["wrapped", "Wrapped"],
  ["account", "Accounts and people"],
  ["settings", "Settings"],
  ["fix", "When something goes wrong"],
  ["safe", "Keeping it safe"],
] as const;

function Section({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section id={id} className="help-sec" style={{ marginTop: 30, scrollMarginTop: 80 }}>
      <h2>{title}</h2>
      {children}
    </section>
  );
}

export default function Help() {
  return (
    <>
      <section className="hero" style={{ paddingBottom: 0 }}>
        <div className="eyebrow">Help</div>
        <h1>How Music Grabber works</h1>
        <p>It finds songs in a public catalogue, downloads the ones your library is missing, tags them and files them in your music folder.</p>
      </section>

      <nav aria-label="On this page" className="row" style={{ margin: "16px 0 0", gap: 8, flexWrap: "wrap" }}>
        {SECTIONS.map(([id, label]) => <a key={id} className="btn" href={`#${id}`}>{label}</a>)}
      </nav>

      <div style={{ maxWidth: 720 }}>
        <Section id="start" title="Getting started">
          <ol>
            <li><b>Sign in</b> with your username and password. The very first visit asks you to create the administrator account, using the server's <code>API_TOKEN</code> to prove you own the installation. This device stays signed in (also as an installed app) until you sign out or leave it unused for 14 days; <b>Sign out</b> (on your <Link to="/account">Account</Link> page) ends it. The API token still works as a sign-in for scripts and recovery.</li>
            <li>Open <Link to="/settings">Settings</Link> and add your <b>Deezer ARL</b> (the login cookie from your own Deezer account). Press <i>Test</i> to check it. Without it, downloads fall back to YouTube, which sounds worse.</li>
            <li>Check the <b>output format</b> and the <b>music folder layout</b>. Files are converted to one format so your library stays consistent.</li>
            <li>Optional: connect <b>Spotify</b> to watch playlists, and set a ntfy topic to get a phone notification when a song needs your decision.</li>
          </ol>
          <p>If <b>Dry run</b> is on (a banner says so), searching and scoring happen but nothing is downloaded. Turn it off in Settings when you're ready.</p>
        </Section>

        <Section id="find" title="Finding and queueing music">
          <ul>
            <li>Type in the search box on <Link to="/discover">Discover</Link> (press <kbd>/</kbd> on any page to jump to the search box). Results are grouped into songs, artists and albums.</li>
            <li>Open an <b>artist</b> to see top songs, albums and related artists. Open an <b>album</b> to see every track.</li>
            <li>Press <b>▶</b> on a song for a 30-second preview. Only one plays at a time.</li>
            <li>Press the <b>download</b> button on a song, or <b>Queue album</b> on an album. You get an instant confirmation with an <b>Undo</b> for a few seconds.</li>
            <li>Tick several songs to queue them together.</li>
            <li>Songs already in your library are marked and are not queued twice.</li>
          </ul>
        </Section>

        <Section id="suggest" title="New music for you">
          <p><Link to="/">For you</Link> suggests songs, artists and albums from what you <b>played</b> in the last three months (recent plays count more), what you <b>starred</b> (songs, albums and artists; recent stars count double), who you follow and what you own. It appears once an administrator turns on <i>New releases and suggestions</i> in Settings.</p>
          <ul>
            <li>To have it follow your listening, add your <b>ListenBrainz</b> user name on <Link to="/account">Account</Link>, or your <b>Navidrome</b> login there. ListenBrainz is the better source: it knows when each play was, also of music you stream elsewhere, and adds its own recommendations of songs you haven't heard.</li>
            <li><b>Songs to try</b> changes once a day. Press ▶ to hear one, and <i>Queue</i> to get it.</li>
            <li>Every suggestion says why it is there. <i>Not interested</i> and <i>Hide artist</i> teach it what to leave out; <i>Hidden suggestions</i> at the bottom brings them back.</li>
            <li>Nothing is downloaded until you queue it.</li>
          </ul>
        </Section>

        <Section id="states" title="What the badges mean">
          <dl>
            <dt><b>In library</b></dt><dd>Already in your music folder. Nothing to do.</dd>
            <dt><b>Queued / Downloading</b></dt><dd>Waiting its turn, or being fetched and converted. The activity tray at the bottom shows live progress.</dd>
            <dt><b>Needs review</b></dt><dd>The match wasn't certain. Open the <Link to="/inbox">Inbox</Link> and pick the right version.</dd>
            <dt><b>Done</b></dt><dd>Downloaded, tagged and filed.</dd>
            <dt><b>Failed</b></dt><dd>Something went wrong; the reason is shown. Retry it from the <Link to="/queue">Queue</Link>.</dd>
          </dl>
        </Section>

        <Section id="inbox" title="Queue and Inbox">
          <ul>
            <li>The <b>Queue</b> lists everything in progress, waiting, finished or failed. You can retry, cancel or remove items, and <i>First</i> puts one ahead of everything that waits. Cancelling also stops a download that is running.</li>
            <li>The <b>Inbox</b> holds songs where several candidates scored close. Press <b>▶</b> on a candidate to hear 30 seconds of it (and the ▶ next to the title for the original), then pick <i>Download this</i> on the right one, search with different words, or skip it. A YouTube candidate takes a few seconds, because the server cuts a 30-second clip for it; if that fails the button becomes a <i>Listen</i> link that opens the video in a new tab.</li>
            <li>Removing something from the queue never deletes a file that was already filed in your library.</li>
          </ul>
        </Section>

        <Section id="playlists" title="Watching Spotify playlists">
          <p>In <Link to="/playlists">Library</Link>, paste a Spotify playlist link and press <i>Watch playlist</i>. Music Grabber checks the playlist regularly, compares it with your library and queues what's missing. Use <i>Sync</i> to check now, or <i>Queue missing</i> to queue the gaps by hand. Connecting Spotify (Settings) is only needed for private playlists and automatic syncing.</p>
        </Section>

        <Section id="listen" title="Listening to your library">
          <p>When Music Grabber is connected to Navidrome, your own tracks play right here. Albums and artists in <Link to="/library/artists">Library</Link> get <i>Play</i>, <i>Shuffle</i> and <i>Add to queue</i>; tap a track to play from there, or <i>+</i> to queue just that one. <i>Shuffle all</i> (next to the Library tabs) plays the whole library in random order and keeps going.</p>
          <p>The player sits above the tabs: tap the list icon to see the queue, jump to a track or remove one. It plays through Navidrome, so plays count there (and on to ListenBrainz or Last.fm if Navidrome sends them), and the lock screen and headphone buttons work on a phone. A track Navidrome hasn't picked up yet is skipped with a note; it plays once Navidrome has scanned it. Add your own Navidrome user name and password in <Link to="/account">Account</Link> so it plays and scrobbles as you (your plays count as yours, and your starred songs shape your suggestions); without one it uses the installation's Navidrome login. The buttons only appear when one of the two is set up.</p>
          <p>Open the full-screen player from the bar for the lyrics, what plays next, and <b>Similar</b>: artists like the one playing, yours to make a mix from and the others to grab. The sliders button at the top holds the volume, an equalizer with presets, crossfade between tracks and the visualizer, all kept in this browser; volume levelling there evens out loud and quiet tracks using their ReplayGain. Drag a track by its handle to move it in the queue; the queue comes back after a reload. The heart and stars above the seek bar star and rate the track on your music server. Keys while something plays: Space plays or pauses, ←/→ skip 5 seconds, Shift+←/→ go to the previous or next track, M mutes.</p>
          <p><b>Listening</b>, the last Library tab, shows what your music server knows about your listening: albums you played lately, added, play most and rate highest, your favourites (starred songs, albums and artists), its genres and its playlists. They play from your library like everything else; a song the library index doesn't have is left out, with a count. The heart on an album or artist page stars it on the server. <i>Add to playlist</i>, on an album page and in the full-screen player, puts tracks in one of your playlists there or in a new one; a playlist's page renames it, removes tracks or deletes it. Playlists mirrored from Spotify are changed on Spotify, not here. The next track is buffered shortly before the current one ends, so it starts at once.</p>
          <p>Listening also shows who is playing what on your music server right now, its library scan, its internet radio stations (they play straight from the station; a page on https can't play an http stream) and your share links. <i>Share</i> on a track (in the full-screen player), an album or a playlist makes a public link on the server and copies it, if the server allows sharing. The full-screen player can also download the track's original file, and its Similar tab has <i>Server radio</i>: songs like this one chosen by the server. Artist pages show the biography, the most played songs you have, similar artists and <i>Artist radio</i>, and album pages their notes, when the server has them from Last.fm.</p>
          <p>The queue is kept on your music server as well: another browser with no queue of its own starts from it, and <i>From another device</i> in the queue takes over the one another device or Subsonic app saved last. Tracks of ten minutes or more remember where you stopped. <i>Streaming</i> in the sound panel lowers the quality (the server converts to MP3) to use less data; seeking such a track takes a moment while the server starts again from there.</p>
        </Section>

        <Section id="insights" title="Me: your weeks">
          <p><Link to="/me">Me</Link> (your picture at the top of every page) opens with your Wrapped, then shows what you listened to this week, Monday to Sunday: minutes and plays, how that compares with the week before (up to the same day and time while the week is still going), each day, your top artists, tracks and albums, and the artists that were new to you. The tracks you have in your library can be played from there, and the others can be looked up. Below it are the <b>previous weeks</b>, back to the start of last year; tap one to open it.</p>
          <p>It reads the same <a href="https://listenbrainz.org" target="_blank" rel="noreferrer">ListenBrainz</a> history as Wrapped, so it needs your ListenBrainz user name, and the first visit takes a minute or so. New plays show up within half an hour, or with <i>Refresh</i>.</p>
        </Section>

        <Section id="wrapped" title="Wrapped">
          <p><Link to="/wrapped">Wrapped</Link> is your year of listening: minutes, top artists, tracks and albums, your busiest month and hour, your longest streak, and how much of it Music Grabber filed. It reads your plays from <a href="https://listenbrainz.org" target="_blank" rel="noreferrer">ListenBrainz</a>, so add your ListenBrainz user name on the Wrapped page or on <Link to="/account">Account</Link> (listens there are public: no password needed). This year's Wrapped opens on 1 December and is on top of your <Link to="/me">Me</Link> page; earlier years are always on the page. The first visit to a year reads it from ListenBrainz, which takes a minute for a busy year. <i>Refresh</i> reads it again, for example after importing older plays.</p>
          <p>A minute or two later, more cards appear: your <b>sonic age</b> (how old your music sounds), how many <b>genres</b> you played and what kind of listener that makes you, the <b>languages</b> your albums are sung in, <b>where your music is from</b>, your <b>discoveries</b> (artists new to you that year), your longest <b>listening session</b>, and <b>a song from your soulmate</b>, the closest listener to you on ListenBrainz. These come from ListenBrainz and MusicBrainz; a card is left out when they know too little about your plays.</p>
          <p><i>Play your year</i> shows it as a full-screen story with previews of your top songs: tap the right side for the next card and the left side to go back, hold to pause, and swipe down (or press Escape) to close. It also tells you which artist you are the biggest fan of on ListenBrainz, who your taste twins are there, and how close your year was to the other people here who added a ListenBrainz name.</p>
        </Section>

        <Section id="account" title="Accounts and people">
          <ul>
            <li>On <Link to="/me">Me</Link> (your picture in the header) you can add a photo. On <Link to="/account">Account settings</Link>, a button there, you can pick a light or dark theme, set the preview volume and change your password. Changing it signs your other devices out.</li>
            <li><b>Administrators</b> can also add people, make someone an administrator or a regular user, reset a password and delete an account. Regular users can search, queue and handle the Inbox, but can't open Settings.</li>
            <li>Forgot the only administrator's password? On the server run <code>python -m music_grabber users passwd NAME</code>.</li>
          </ul>
        </Section>

        <Section id="settings" title="Settings">
          <ul>
            <li><b>Sources:</b> Deezer first, then YouTube, in the order you choose; Deezer quality (MP3 128, MP3 320 or FLAC; 320 and FLAC need a paid Deezer account).</li>
            <li><b>Matching:</b> two thresholds. Above the higher one a match is accepted automatically; between them it goes to your Inbox; below the lower it's ignored.</li>
            <li><b>Notifications:</b> a ntfy server and topic. Secrets are shown masked and never sent back to your browser.</li>
            <li>Changes apply immediately unless Settings says a restart is needed.</li>
          </ul>
        </Section>

        <Section id="fix" title="When something goes wrong">
          <ul>
            <li><b>"Can't reach Music Grabber":</b> the server is down or restarting. The page retries on its own.</li>
            <li><b>Signed out suddenly:</b> your session expired (after 14 days without use), someone reset your password, or the server's <code>API_TOKEN</code> changed. Sign in again.</li>
            <li><b>Too many attempts:</b> several wrong passwords or tokens in a row lock the address for a minute. Wait, then try again.</li>
            <li><b>Everything fails on Deezer:</b> the ARL probably expired. Get a fresh one and test it in Settings.</li>
            <li><b>No previews or covers:</b> a browser extension or network is blocking the catalogue's image/audio servers.</li>
            <li><b>Deezer's catalogue is gone:</b> Deezer is closing its public catalogue in January 2027. Searching, new releases and suggestions then use MusicBrainz, ListenBrainz and iTunes by themselves; downloads come from YouTube. Pages can be a little slower, and artist photos need Spotify connected.</li>
            <li><b>A song was matched wrongly:</b> press <i>Wrong song?</i> next to it in the <Link to="/queue">Queue</Link>, then pick another candidate or search with different words. The old file stays in your library until you delete it.</li>
          </ul>
        </Section>

        <Section id="safe" title="Keeping it safe">
          <ul>
            <li>Use a long, unique password. Anyone with the <code>API_TOKEN</code> is an administrator, so keep it private too.</li>
            <li>Serve it over <b>HTTPS</b> (a reverse proxy such as Caddy or Traefik) if it's reachable outside your home network. Don't expose it directly to the internet without that.</li>
            <li>Use only your own Deezer account, and download music you're entitled to have.</li>
          </ul>
        </Section>
      </div>
    </>
  );
}
