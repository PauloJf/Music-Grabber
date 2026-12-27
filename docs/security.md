# Security review

Reviewed on branch `phase-7/security-help` with bandit, pip-audit, npm audit and a manual read of
the API, settings, OAuth, download and file-placement paths.

## Accounts and sign-in

Yes, since phase 8. The web UI signs people in with a **username and password**:

- First visit: the login page offers to create the first account (an administrator). That endpoint
  only works while no account exists **and** needs the server's `API_TOKEN`, so merely reaching the
  port is not enough to claim the installation.
- Passwords: 10 to 200 characters, hashed with scrypt (N=2^14, r=8, p=1, random 16-byte salt,
  parameters stored with the hash). Login takes the same time for unknown usernames.
- **Two-step sign-in** is optional per account (`totp.py`, RFC 6238). After the right password a 6-digit code is needed; each
  works once, a step early or late at most. Setting it up asks for the password again and starts only after a first code, which
  also signs the other devices out; turning it off, or new recovery codes, needs the password and a code. The key is shown
  once and kept in the database (mode 0600) as it is, because checking a code needs it: who can read that file can make codes.
  Recovery codes (10, 49 random bits, one use) are kept only as hashes. 10 wrong codes stop that account's second step for up to
  15 minutes from every address. It does not cover the `API_TOKEN`, API keys or sessions already open. Way back in:
  an administrator, or `users 2fa-off NAME` on the server.
- Sign-in returns a random 256-bit **session token**, stored server-side only as a SHA-256 hash,
  valid 14 days from the last use, revoked by Sign out, a password change (other devices) or an
  admin reset/delete. The browser keeps it in `localStorage` (so an installed PWA stays signed in across launches) and sends
  it as a bearer header; there are no cookies, so still no CSRF surface. Signing in with `API_TOKEN`
  keeps it in `sessionStorage` instead: that tab only.
- Roles: **admin** (everything, including Settings, Spotify and managing people) and **user**
  (browse, queue, Inbox, playlists, own account). The last administrator cannot be deleted or demoted.
- `API_TOKEN` stays: it is an always-admin machine key for the CLI `--remote`, scripts and as
  first-run/recovery proof. Lost the only admin password? `python -m music_grabber users passwd NAME`
  on the server.
- Wrong passwords and wrong tokens share one lockout (10 failures a minute per address). A session or an API key that
  is valid keeps working through it. The current password (Change password) and the Navidrome password have the same limit per account.
- The links the browser opens without a login (audio, server covers, saving a file) are signed with a key that depends on the
  account's password, so a password change or an admin reset ends them at once, on every device.

## Threat model

One owner, or a few trusted people, on a home network or a small VPS. The attacker is anyone who can reach the port,
a malicious or compromised remote catalogue (Deezer, Spotify, MusicBrainz, ListenBrainz or iTunes metadata and URLs), and malicious
web pages visited from the owner's browser.

## What is already sound

- Every `/api/*` route needs the token; only `/healthz` and the OAuth `/callback` are open.
- No cookies, so no CSRF; Spotify `state` is single-use with a 10-minute lifetime.
- Strict CSP (same-origin scripts, only the Deezer, Spotify, Cover Art Archive and iTunes image hosts, Deezer and iTunes previews), `nosniff`,
  `no-referrer`, `frame-ancestors 'none'`, `Cache-Control: no-store`.
- No `shell=True`, no `eval`/`pickle`, all SQL values parameterised; file names from the catalogue are
  sanitised and placement stays inside the music folder; React escapes all rendered text.
- Secrets are env-only (Spotify) or write-only (Deezer ARL, ntfy topic) and never logged (a failed ntfy push logs only its status or kind of error).

## Findings and fixes

| # | Severity | Finding | Fix |
|---|---|---|---|
| 1 | Medium | Wrong tokens could be guessed at unlimited speed | Per-address lockout: 10 wrong tokens in 60 s gives 429 with `Retry-After` (`AuthThrottle`) |
| 2 | Medium | Cover download followed any URL from the catalogue (SSRF to LAN/localhost/cloud metadata, unbounded size) | `fetch_cover` accepts public http(s) hosts only, re-checks every redirect, caps size at 15 MB and time at 60 s; see also 17 |
| 3 | Medium | Pillow 10.4 has known CVEs; streamrip 2.1.0 pins `Pillow<11` so a plain install resolves to it | Fixed: `requirements-pillow.txt` installs Pillow >=12.3 after `requirements.txt` (CI, the publish workflow and the image all do; the image build asserts the major version). Still in place as defence in depth: only JPEG/PNG/WEBP are decoded, decompression bombs capped at 40 MP, input only from the size-capped fetch above |
| 4 | Medium | `react-router` advisory in the UI bundle | Upgraded to 7.18.4, `npm audit` reports 0 vulnerabilities |
| 5 | Low | `update_grab(**fields)` built SQL column names from keyword names | Allowlist of real columns, else `ValueError` |
| 6 | Low | `ntfy_url` / `ui_public_url` settings accepted any string | Must be http(s) with a host and no embedded credentials |
| 7 | Low | `/healthz` disclosed the version | Returns `{"ok": true}` only; version stays behind the token at `/api/status` |
| 8 | Low | Unexpected errors returned an HTML error page | JSON `internal_error` with no detail; the traceback goes to the server log |
| 9 | Low | SQLite file (holds the Spotify refresh token) used the default umask | `chmod 0600` on the DB and its WAL/SHM files |
| 10 | Low | MD5/SHA-1 flagged by bandit | They are protocol/ID uses (Subsonic token auth, a cache key); marked `usedforsecurity=False` |
| 11 | Bug | ntfy pings with a non-Latin-1 character in the title (an en dash, é, ♫) were never sent (`UnicodeEncodeError` swallowed) | Headers are RFC 2047 encoded |
| 12 | Medium | The player's relay passed on whatever an account's own Subsonic server answered: an SVG cover with script was served from this app's address | Covers only as raster images, at most 10 MB; audio with any other type becomes `application/octet-stream` |
| 13 | Medium | The Subsonic client followed redirects anywhere, so an account's server could have this app fetch, and return, any internal URL | Redirects are followed only within the same host; see also 17 |
| 14 | Medium | Four stalled audio streams held every server thread: any signed-in user could freeze the app | 24 threads, at most 10 relayed streams at once, 4 for one account (then 503) |
| 15 | Low | A signed stream link outlived its deleted account and played through the installation's own login | Refused once the account is gone |
| 16 | Low | `react-router` advisories (SSR and turbo-stream code, not used here) | Upgraded to 7.18.8 |
| 17 | High | An address with a backslash (`http://a\@b/`) was checked as one host and requested as another, so a redirect could get past 2 and 13 and have this app fetch, and return, an internal page | The address checked is now the one `requests` will really open (`urls.py`), at the start and at every redirect. A cover must start like a JPEG, PNG, GIF or WebP. The Navidrome address cannot hold `\`, `?`, `#`, `@` or spaces |
| 18 | High | A long crafted title or artist name kept a pattern busy for minutes and stopped the whole app | Names are cut to 500 characters before any pattern sees them, and when they enter the queue |
| 19 | Medium | One account's slow or endless Subsonic server, or repeated Sync presses, could hold every thread or fill the memory | Server answers stop at 32 MB and 90 s; one account has at most 12 requests, 4 streams and 6 server covers going at once; a sync runs in the background and a second one is refused (409) |
| 20 | Medium | An account without its own Navidrome login could change the installation's playlists, shares, stars and ratings | Such an account can listen and scrobble, and nothing else (403 `own_login_needed`). Administrators and the API token still can |
| 21 | Medium | The BPM Tagger key was sent to addresses that only began like the saved one | Host, port and path are compared after parsing |
| 22 | Medium | Wrong tokens from one device locked out everybody behind the same reverse proxy | A valid session or key is accepted before the lockout is looked at |
| 23 | Low | The current password and the Navidrome password could be guessed without limit from an open session | 10 wrong ones a minute per account, then 429 |
| 24 | Low | Testing a new address with an empty password sent the saved one there (Navidrome login, BPM Tagger key) | The saved one is used only for the address it was saved for |
| 25 | Low | Lyrics from one account's own server were shown to the others | Kept per account |
| 26 | Low | The ntfy topic could end up in the log inside an error message | Only the HTTP status or the kind of error is logged |
| 27 | Low | A playlist id was pasted into a Spotify address unchecked | Letters and digits only |
| 28 | Low | Odd input at sign-in (a number, half a character) gave a server error, and did not count as a wrong attempt | Refused like any wrong password, and counted |
| 29 | Low | The release tag was pasted into the publish workflow's script | Passed as an environment variable |
| 30 | Low | Signed audio links kept working for 12 hours after a password reset | Signed with a key that depends on the password |

## Residual risks and advice

- **An account can still name any host** as its Navidrome address, on purpose (it is usually on the home network). The
  app then calls that host, at addresses ending in `/rest/...` only. Give accounts only to people you trust with that.
- **API keys** (for other apps) are scoped (`request`, `browse`, `library`), stored as SHA-256 hashes, shown
  once, revocable, and refused on every route outside `/api/v1`; wrong keys share the lockout. A leaked
  key can still queue downloads within its scopes: revoke it, and keep keys on a server, never in a browser.
- **Album covers** (`GET /api/library/cover/<name>`) are open like the preview clips: an `<img>` cannot send a bearer token.
  The link is an opaque bundle of up to three library paths plus an optional catalogue image address, signed with an HMAC of
  the API token and valid for 6 hours. A link we did not sign is refused; the path must also be in the library index and
  resolve inside the library folder (no `..`, no absolute paths, symlinks resolved); a redirect goes only to `https` on
  `dzcdn.net`. Thumbnails are cached under `covers/` beside the database; only JPEG, PNG and WEBP are decoded.
- The `API_TOKEN` is still a full-admin key. Use a long random value; rotate it by changing `API_TOKEN` and restarting.
- Plain HTTP exposes the token on the wire. Use TLS (reverse proxy) beyond loopback/LAN.
- The lockout is per source address; behind a reverse proxy all clients share the proxy's address, so a flood of wrong
  tokens also stops new sign-ins and the `API_TOKEN` for a minute (whoever is signed in stays so). Authenticate at the proxy too.
- **Covers and DNS**: a public name that answers with a private address only at the second lookup (DNS rebinding) could still
  make the cover download reach the home network. What comes back is used only if it is a picture.
- **The container runs as root** and the image has **no `HEALTHCHECK`** (the API is off unless `API_TOKEN` is
  set, so a check would have to be conditional). Mount only the music, config and data folders. If you
  want a non-root user, run it with `user:` / `--user` and make the data and music folders writable by
  that uid; the app only writes to `/data` and the music folder.
- The Deezer ARL is a session credential for your own account and is stored in `settings.json`
  (mode 0600). Anyone with filesystem access to the data volume can read it.

## Dependency audit (2026-10-23, before 1.0)

- **`pip-audit -r requirements.txt`: Pillow 10.4.0, 63 advisories, fixed in 12.1.1 and later. Resolved
  by `requirements-pillow.txt` (Pillow >=12.3).** `streamrip` 2.1.0 (the latest release) requires
  `Pillow<11`, so the two cannot be one `pip install`: pip would refuse to resolve them together. The
  override is a second step, `pip install -r requirements-pillow.txt`, run after `requirements.txt` in
  the Dockerfile (which then fails the build unless `PIL.__version__` is 12 or newer), `ci.yml` and
  `docker-publish.yml`. pip prints a "dependency conflict" note for `streamrip` at that point and exits 0;
  that note is expected. Why it is safe: Music Grabber calls Pillow for cover resizing (JPEG/PNG/WEBP
  checked on Pillow 13; a GIF is still not decoded). It uses only streamrip's `DeezerClient` and `Config`;
  streamrip's own Pillow code (`media/artwork.py`, a cover-downscale helper) belongs to its media
  pipeline, which is never called. The whole suite and the `DeezerClient` import were checked on Pillow 13. The real Deezer download path needs an ARL
  and cannot be exercised in tests, so check one real download after upgrading. `tests/test_workflows.py`
  guards that every environment installs the override. Nothing else in `requirements.txt` has an advisory.
- **`npm audit` (frontend): 13 findings (2 critical, 6 high, 5 moderate), all in build and test
  tooling**: `vitest`/`tinypool` (critical), `vite`/`esbuild`, `tailwindcss` and their transitive
  packages (`braces`, `micromatch`, `chokidar`, `fast-glob`, `postcss-*`). None of it ships in the
  bundle (the runtime dependencies are React, react-router and react-query, with no advisories) or runs
  in the container (it only serves the built files). The fixes are major upgrades (vite 8, vitest 5,
  tailwindcss 4) and `npm audit fix` without `--force` changes nothing. They affect whoever runs
  the dev server or the tests on their own machine; plan them as their own PR.
