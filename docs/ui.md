# The web UI: rules and pieces

Read this before adding a page or a button. `frontend/src/styles/framework.test.ts` checks the parts a machine can.

## What it is for

Two things, in this order on every page: **find music you don't have and get it** (a song, or the rest of an album),
and **play what you have**. Anything else (accounts, connections, thresholds, logs) stays one step away.

- A song always offers its next step. Yours: play. Not yours: hear 30 seconds, download. On the way: how far it is.
  No row is a dead end, wherever it appears.
- An album is one page, whole: the songs you have and the ones you don't, in order, with one button for the rest.
- Four places: **Home**, **Search**, **Library**, **Downloads**. They are the same on a phone and a desktop.

## Colour says one thing

| Token | Means | Use it for |
|---|---|---|
| `--have` (petrol) | music you have | Play, the owned mark, the current page, focus |
| `--get` (marigold) | music you can get, or that waits for you | Download, progress, counts |
| `--err` | it failed, or it can't be undone | errors, delete |
| `--bg*`, `--ink*`, `--line` | everything else | grey, so the covers bring the colour |

Only one filled `.btn.get` on a page: its main action. Downloads that repeat in a list are plain `.btn.sm.dl`, with a
marigold icon. Text in marigold uses `--get-text` (the plain one is too light to read on white). Text needs a contrast
of 4.5 to 1 in both themes. No colour is written outside the tokens, except in the Wrapped story.

## Type and shape

One family, Archivo, in two widths: wide for names and headings, normal for the rest. `--code` is for file paths and
keys only. Sentence case everywhere. Two corners: `--r-cover` for covers, `--r` for controls. A shadow (`--lift`) means
the thing floats above the page; sections are separated by space and headings, not boxes.

The **strip** (`Strip`) is the one distinctive mark: an album drawn as its songs, each as long as it lasts, petrol
when it is yours and hollow when it isn't. Use it only for that.

## Pieces

| Need | Use | In |
|---|---|---|
| a song that may not be yours | `TrackRow` | `components/rows.tsx` |
| songs you have | `OwnList` | `components/rows.tsx` |
| any other line about a song | `SongRow` | `components/rows.tsx` |
| an album or artist in a grid | `AlbumTile`, `Tile` | `components/albums.tsx`, `tiles.tsx` |
| the rest of an album | `GetRest` | `components/GetRest.tsx` |
| top of a page; of an album, artist or playlist | `PageHead`; `EntityHead` | `components/ui.tsx` |
| pages of one place; a choice in place | `Tabs`; `.seg` | `components/ui.tsx` |
| facts side by side | `Meta` | `components/ui.tsx` |
| less used actions | `Menu`, `MenuItem`, `MenuLink` | `components/Menu.tsx` |
| nothing here, failed, loading | `Empty`, `ErrorState`, `Skeleton` | `components/ui.tsx` |

A new kind of row, card or button needs a reason these don't cover.

## Words

- **Download** is getting music; the page is **Downloads**, what needs a decision is **To review**. **Play queue** is
  what plays next. Never "queue" on its own: it once meant both.
- **Song**, **album**, **artist**, **your library**. Not track, index, grab, item. (Settings may name a technical
  thing when it is one.)
- A button says what happens, and the message after it uses the same verb: *Download*, then *Downloading X*, then
  *Downloaded X*.
- An error says what went wrong and what to do. An empty page says how to fill it.
- Leave out slogans, labels above headings, arrows in buttons, dots or dashes between facts, and icons as decoration.

## Working for everyone

- Everything works from the keyboard, with a visible focus; menus take arrows and Escape and give the focus back.
- An icon on its own has an `aria-label` that names the song ("Download Physical"), not only the action.
- Targets are 40 px or more on a touch screen. Nothing scrolls sideways at 360 px.
- Motion answers a press, or shows progress. It stops with *reduce motion*.
- Sign-in and password fields are the browser's own, with the names and `autocomplete` words password managers look
  for, and the form reads them when it is sent. Fields that hold other services' secrets carry `data-bwignore`, so
  Bitwarden doesn't offer to fill or save them.
