import { Link } from "react-router-dom";
import type { ReactNode } from "react";
import { PageHead } from "../components/ui";

const SECTIONS = [
  ["start", "Getting started"],
  ["find", "Finding music"],
  ["albums", "Completing albums"],
  ["home", "Home and suggestions"],
  ["listen", "Playing your library"],
  ["downloads", "Downloads and reviews"],
  ["states", "What the marks mean"],
  ["playlists", "Spotify playlists"],
  ["insights", "Your weeks"],
  ["wrapped", "Wrapped"],
  ["account", "Accounts and passwords"],
  ["settings", "Settings"],
  ["fix", "When something goes wrong"],
  ["safe", "Keeping it safe"],
] as const;

function Section({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return <section id={id} className="formsec help-sec"><h2>{title}</h2>{children}</section>;
}

export default function Help() {
  return (
    <>
      <PageHead title="Help">Music Grabber finds the songs you don't have, downloads them into your music folder, and plays the ones you do.</PageHead>
      <nav aria-label="On this page" className="secnav">
        {SECTIONS.map(([id, label]) => <a key={id} className="chip text" href={`#${id}`}>{label}</a>)}
      </nav>

      <Section id="start" title="Getting started">
        <ol>
          <li><b>Sign in</b> with your username and password. The very first visit asks you to create the administrator account, using the server's <code>API_TOKEN</code> to prove you own the installation. This device stays signed in (also as an installed app) until you sign out or leave it unused for 14 days.</li>
          <li>Open <Link to="/settings">Settings</Link> and add your <b>Deezer ARL</b> (the login cookie from your own Deezer account). Press <i>Test</i> to check it. Without it, downloads come from YouTube, which sounds worse.</li>
          <li>Check the <b>output format</b> and the <b>path template</b>. Files are converted to one format so your library stays consistent.</li>
          <li>To play music here, add your <b>music server</b> in <Link to="/account">Account</Link>: Navidrome, BPM Tagger, Browsy or another Subsonic server.</li>
          <li>Optional: connect <b>Spotify</b> to watch playlists, and set a ntfy topic to get a phone notification when a song needs your decision.</li>
        </ol>
        <p>If <b>Dry run</b> is on (a banner says so), nothing is downloaded. Turn it off in Settings when you're ready.</p>
      </Section>

      <Section id="find" title="Finding music">
        <ul>
          <li><Link to="/discover">Search</Link> looks in your library and in the public catalogue at once (press <kbd>/</kbd> on any page to get there). What you have comes first and plays; the rest can be previewed and downloaded.</li>
          <li>Press a song's name or cover to hear it: all of it when it's yours, 30 seconds when it isn't.</li>
          <li>Press <b>Download</b> on a song, or <b>Download album</b> on an album. You can undo it for a few seconds.</li>
          <li>Open an <b>artist</b> for popular songs, everything they released and artists like them. <i>Follow</i> puts their new releases on Home.</li>
        </ul>
      </Section>

      <Section id="albums" title="Completing albums">
        <p>The strip under an album has one band per song, filled where you have it. On the album's page the songs you have play and the others can be downloaded one by one, or all together with <b>Download missing</b>. <Link to="/">Home</Link> lists the albums you started and didn't finish.</p>
        <p>If an album can't be found in the catalogue with certainty, its page says so and shows only what you have.</p>
      </Section>

      <Section id="home" title="Home and suggestions">
        <p><Link to="/">Home</Link> has what you played lately, albums to finish, new releases, and songs, artists and albums to try. Suggestions come from what you <b>played</b> in the last three months (recent plays count more), what you marked as a <b>favourite</b>, who you follow and what you own. They appear once an administrator turns on <i>New releases and suggestions</i> in Settings.</p>
        <ul>
          <li>To have it follow your listening, add your <b>ListenBrainz</b> user name in <Link to="/account">Account</Link>, or your <b>music server</b> there. ListenBrainz is the better source: it knows when each play was, also of music you stream elsewhere.</li>
          <li><b>Songs to try</b> changes once a day.</li>
          <li>Every suggestion says why it is there. <i>Not interested</i> and <i>Hide artist</i>, in its menu, teach it what to leave out; the hidden ones are listed at the bottom of Home and can come back.</li>
          <li>Nothing is downloaded until you press Download.</li>
        </ul>
      </Section>

      <Section id="listen" title="Playing your library">
        <p>When Music Grabber is connected to a music server, your own songs play right here. <Link to="/library/albums">Library</Link> has them by album, artist and song. Press a song to play from there; <i>Play next</i>, <i>Add to play queue</i>, <i>Add to playlist</i>, <i>Share a link</i> and <i>Save file to this device</i> are in its menu. <i>Shuffle all</i> plays the whole library in random order and keeps going.</p>
        <p>It plays through your music server, so plays count there (and on to ListenBrainz or Last.fm if it sends them), and the lock screen and headphone buttons work on a phone. A song the server hasn't picked up yet is skipped with a note. With your own login there you play as yourself and can keep favourites, ratings, playlists and shared links; without one it plays with the installation's login, and those stay as they are.</p>
        <p>Press the bar to open the full-screen player: lyrics, the play queue, and <b>Similar</b>, with artists like the one playing. The sliders button holds the volume, an equalizer, crossfade, volume levelling and the visualizer, all kept in this browser. Drag a song by its handle to move it in the play queue. Keys while something plays: Space plays or pauses, the left and right arrows skip 5 seconds, with Shift they go to the previous or next song, M mutes.</p>
        <p>The other Library pages come from your music server: your playlists and favourites, what you played, added and rated, genres, internet radio (a page on https can't play an http station) and your shared links. A song the library index doesn't have is left out, with a count. Playlists copied from Spotify are changed on Spotify.</p>
        <p>The play queue is kept on your music server as well: <i>From another device</i> in it takes over the one another device or app saved last. Songs of ten minutes or more remember where you stopped. <i>Streaming</i> in the sound panel lowers the quality to use less data.</p>
      </Section>

      <Section id="downloads" title="Downloads and reviews">
        <ul>
          <li><Link to="/queue">Downloads</Link> lists what is downloading, waiting, failed and finished. Cancel, try again, or put one first from its menu.</li>
          <li><Link to="/inbox">To review</Link> holds songs whose best match wasn't certain. Listen to the original and to each version, then press Download on the right one, search with other words, or skip it. A YouTube version takes a few seconds, because the server cuts a 30-second clip of it.</li>
          <li>Got the wrong song? Find it under Finished, choose <i>Wrong song?</i> in its menu, and pick another version. The old file stays in your library until you delete it.</li>
          <li>Removing something from the list never deletes a file from your library.</li>
        </ul>
      </Section>

      <Section id="states" title="What the marks mean">
        <dl>
          <dt><b>A tick</b></dt><dd>In your library. Press the song to play it.</dd>
          <dt><b>Waiting</b> or <b>a ring</b></dt><dd>On its way. The button by the menu shows the progress on every page.</dd>
          <dt><b>To review</b></dt><dd>The match wasn't certain. Press it to choose the right version.</dd>
          <dt><b>Failed</b></dt><dd>Something went wrong; the reason is in <Link to="/queue">Downloads</Link>, where you can try again.</dd>
        </dl>
      </Section>

      <Section id="playlists" title="Spotify playlists">
        <p>In <Link to="/playlists">Spotify playlists</Link>, paste a playlist link and press <i>Watch playlist</i>. Music Grabber checks it regularly, compares it with your library and downloads what's missing. <i>Sync</i> checks now, and <i>Download missing</i> gets the gaps. An administrator connects Spotify in Settings.</p>
        <p>A watched playlist can also be copied to a playlist on Navidrome, from its menu.</p>
      </Section>

      <Section id="insights" title="Your weeks">
        <p><Link to="/me">Your page</Link> (your picture or initial) shows what you listened to this week, Monday to Sunday: minutes and plays, how that compares with the week before (up to the same day and time while the week is still going), each day, your top artists, songs and albums, and the artists that were new to you. Below it are the previous weeks, back to the start of last year.</p>
        <p>It reads your <a href="https://listenbrainz.org" target="_blank" rel="noreferrer">ListenBrainz</a> history, so it needs your ListenBrainz user name, and the first visit takes a minute or so. New plays show up within half an hour, or with <i>Refresh</i>.</p>
      </Section>

      <Section id="wrapped" title="Wrapped">
        <p><Link to="/wrapped">Wrapped</Link> is your year of listening: minutes, top artists, songs and albums, your busiest month and hour, your longest streak, and how much of it Music Grabber downloaded. It reads your plays from ListenBrainz (listens there are public: no password needed). This year's opens on 1 December; earlier years are always there.</p>
        <p>A minute or two later, more appears: your <b>sonic age</b> (how old your music sounds), your <b>genres</b>, the <b>languages</b> your albums are sung in, <b>where your music is from</b>, your <b>discoveries</b>, your longest <b>listening session</b>, and a song from the closest listener to you on ListenBrainz. A part is left out when ListenBrainz and MusicBrainz know too little about your plays.</p>
        <p><i>Play your year</i> shows it as a full-screen story with previews of your top songs: tap the right side for the next card and the left side to go back, hold to pause, and swipe down (or press Escape) to close.</p>
      </Section>

      <Section id="account" title="Accounts and passwords">
        <ul>
          <li>Add a photo on <Link to="/me">your page</Link>. In <Link to="/account">Account</Link> you can pick a light or dark theme, set the preview volume and change your password. Changing it signs your other devices out.</li>
          <li>Password managers such as Bitwarden can fill and save the sign-in form, and update the entry when you change your password. They leave the API token and the music server login alone.</li>
          <li><b>Two-step sign-in (2FA)</b> asks for a 6-digit code after your password. Turn it on in <Link to="/account">Account</Link>: scan the QR code with Bitwarden or any authenticator app, then keep the recovery codes somewhere safe. Lost your authenticator? Use a recovery code, or ask an administrator to turn it off for you in Settings.</li>
          <li><b>Administrators</b> can also add people, change their role, reset a password and delete an account, in Settings. Regular users can search, download, review and play, but can't open Settings.</li>
          <li>Forgot the only administrator's password? On the server run <code>python -m music_grabber users passwd NAME</code>. Lost their authenticator and recovery codes too? <code>python -m music_grabber users 2fa-off NAME</code>.</li>
        </ul>
      </Section>

      <Section id="settings" title="Settings">
        <ul>
          <li><b>Sources:</b> Deezer first, then YouTube, in the order you choose; Deezer quality (MP3 128, MP3 320 or FLAC; 320 and FLAC need a paid Deezer account).</li>
          <li><b>Matching:</b> two thresholds. Above the higher one a match is downloaded without asking; between them you review it; below the lower it's ignored.</li>
          <li><b>Notifications:</b> a ntfy server and topic. Secrets are shown masked and never sent back to your browser.</li>
          <li>Changes apply at once unless Settings says a restart is needed.</li>
        </ul>
      </Section>

      <Section id="fix" title="When something goes wrong">
        <ul>
          <li><b>"Can't reach Music Grabber":</b> the server is down or restarting. The page tries again on its own.</li>
          <li><b>Signed out suddenly:</b> your session expired (after 14 days without use), someone reset your password, or the server's <code>API_TOKEN</code> changed. Sign in again.</li>
          <li><b>Too many attempts:</b> several wrong passwords or tokens in a row lock the address for a minute. Wait, then try again.</li>
          <li><b>Everything fails on Deezer:</b> the ARL probably expired. Get a fresh one and test it in Settings.</li>
          <li><b>No previews or covers:</b> a browser extension or network is blocking the catalogue's image and audio servers.</li>
          <li><b>Deezer's catalogue is gone:</b> Deezer is closing its public catalogue in January 2027. Searching, new releases and suggestions then use MusicBrainz, ListenBrainz and iTunes by themselves; downloads come from YouTube. Pages can be a little slower, and artist photos need Spotify connected.</li>
        </ul>
      </Section>

      <Section id="safe" title="Keeping it safe">
        <ul>
          <li>Use a long, unique password. Anyone with the <code>API_TOKEN</code> is an administrator, so keep it private too.</li>
          <li>Serve it over <b>HTTPS</b> (a reverse proxy such as Caddy or Traefik) if it's reachable outside your home network.</li>
          <li>Use only your own Deezer account, and download music you're entitled to have.</li>
        </ul>
      </Section>
    </>
  );
}
