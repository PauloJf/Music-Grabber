# The stack behind one address

BPM Tagger and Music Grabber as one deployment: a small gateway (Caddy) serves BPM Tagger at
`/` and Music Grabber at `/grabber/`, on one port. Navidrome is optional.

```bash
cd ecosystem
cp .env.example .env        # fill in MUSIC_PATH and the three secrets
docker compose up -d        # add --profile navidrome to run Navidrome too
```

Open <http://127.0.0.1:8080>: BPM Tagger. <http://127.0.0.1:8080/grabber/>: Music Grabber.

| Address | Goes to |
|---|---|
| `/` | BPM Tagger (web UI, `/api`, `/rest` for Subsonic clients) |
| `/grabber/` | Music Grabber (web UI, `/grabber/api`); Spotify's redirect URI is `PUBLIC_URL/grabber/callback` |
| `/navidrome/` | Navidrome, only with `--profile navidrome` |
| `/gateway/healthz` | the gateway itself |

## How it fits together

- **One music folder**, mounted into both apps. Music Grabber files new tracks into
  `Music-raw/` inside it; BPM Tagger's watcher picks them up, detects the BPM and tags them.
- **Only the gateway publishes a port**, on loopback by default. Set `GATEWAY_BIND=0.0.0.0` to
  serve your network, and put TLS in front before going further than that.
- **Data** lives in `./data/<service>/`. Moving an existing install here: stop it, copy its data
  folder to `./data/bpm-tagger/` or `./data/music-grabber/`, start the bundle. Nothing is
  migrated or rewritten by the bundle itself; going back is copying the folder back.
- **Requests from BPM Tagger**: create an API key with the `request` scope in Music Grabber's
  Settings, put it in `.env` as `MG_REQUEST_KEY`, `docker compose up -d` again.
- **`UI_BASE_PATH`** is what lets Music Grabber live below `/grabber`: the gateway strips the
  prefix, and the page Music Grabber serves links below it. Unset, it serves at the root as always.

## Single sign-on

Optional: sign in once, to BPM Tagger, and Music Grabber knows who you are.

1. Set `ECOSYSTEM_SECRET` in `.env` once (32+ characters,
   `python -c "import secrets; print(secrets.token_urlsafe(32))"`); the compose file hands the same value
   to both apps. `docker compose up -d` again.
2. Sign in to BPM Tagger at `/`.
3. Open `/grabber/`: you are signed in.

BPM Tagger's admin is an admin in Music Grabber (`SSO_ADMIN_USERNAME` picks which account, else the first
admin), a member is a regular user, and players (kiosk accounts) have no access. A Music Grabber session
made this way lasts an hour. The first time, a member is matched to the Music Grabber user with the same
username (never to a local administrator), else a new user is created; follows and hides stay with the account. The local username and password login keeps working; unset
`ECOSYSTEM_SECRET` to go back to it alone.

## Health

Each container has a health check (`docker compose ps`); the gateway starts once both apps
answer `/healthz`.

## Contracts

`contracts/` holds the versioned JSON schemas of the APIs the two apps call on each other, and
`tests/test_contracts.py` checks this side against them. BPM Tagger keeps its own copy and tests.
