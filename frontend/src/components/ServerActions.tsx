import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { errorText, get, post, patch } from "../lib/api";
import { usePlayerOn } from "../lib/hooks";
import { useMusic, type PlayTrack } from "../lib/music";
import { useToast } from "../lib/toast";
import type { ServerPlaylist } from "../lib/types";
import { Down, Heart, ListIcon, Plus, Radio, ShareIcon } from "./icons";

const enc = encodeURIComponent;

/** A heart for an album or an artist, kept on your music server. Hidden while the player is off, and for an album or
 * artist the server does not have (yet). */
export function ItemStar({ kind, artist, album = "" }: { kind: "album" | "artist"; artist: string; album?: string }) {
  const on = usePlayerOn();
  const qc = useQueryClient();
  const toast = useToast();
  const key = ["player-item", kind, artist, album];
  const q = useQuery({ queryKey: key, enabled: on, retry: false, staleTime: 60_000,
    queryFn: () => get<{ id: string; starred: boolean }>(`/api/player/item?kind=${kind}&artist=${enc(artist)}${kind === "album" ? `&album=${enc(album)}` : ""}`) });
  if (!on || !q.data) return null;
  const d = q.data;
  const toggle = () => {
    qc.setQueryData(key, { ...d, starred: !d.starred });                  // at once; undone if the server says no
    post("/api/player/item/star", { kind, artist, album, starred: !d.starred })
      .then(() => qc.invalidateQueries({ queryKey: ["player-starred"] }))
      .catch(() => { qc.setQueryData(key, d); toast.push({ kind: "err", text: "Couldn't save that on your music server" }); });
  };
  const what = kind === "album" ? album : artist;
  return (
    <button className={`btn quiet icon np-heart ${d.starred ? "on" : ""}`} aria-pressed={d.starred} onClick={toggle}
      aria-label={d.starred ? `Remove ${what} from favourites` : `Add ${what} to favourites`} title={d.starred ? "In your favourites" : "Add to favourites"}>
      <Heart width={20} height={20} />
    </button>
  );
}

/** Add library tracks to one of your playlists on the music server, or to a new one. */
export function AddToPlaylist({ paths, label, small = false }: { paths: () => string[]; label: string; small?: boolean }) {
  const on = usePlayerOn();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const box = useRef<HTMLDivElement>(null);
  const qc = useQueryClient();
  const toast = useToast();
  const lists = useQuery({ queryKey: ["player-playlists"], enabled: on && open,
    queryFn: () => get<{ playlists: ServerPlaylist[] }>("/api/player/playlists") });
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", away); document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  const done = (r: { added: number; missing: number }, where: string) => {
    setOpen(false); setName("");
    qc.invalidateQueries({ queryKey: ["player-playlists"] });
    qc.invalidateQueries({ queryKey: ["player-playlist"] });
    const skipped = r.missing ? ` (${r.missing} not on the server yet)` : "";
    toast.push({ kind: r.added ? "ok" : "info", text: `${r.added ? `Added ${r.added === 1 ? "1 track" : `${r.added} tracks`} to` : "Nothing added to"} “${where}”${skipped}` });
  };
  const fail = (e: unknown) => toast.push({ kind: "err", text: errorText(e) });
  const addTo = useMutation({ mutationFn: (p: ServerPlaylist) => patch<{ added: number; missing: number }>(`/api/player/playlists/${enc(p.id)}`, { add: paths() }),
    onSuccess: (r, p) => done(r, p.name), onError: fail });
  const create = useMutation({ mutationFn: (n: string) => post<{ added: number; missing: number }>("/api/player/playlists", { name: n, paths: paths() }),
    onSuccess: (r, n) => done(r, n), onError: fail });
  if (!on) return null;
  const busy = addTo.isPending || create.isPending;
  const mine = (lists.data?.playlists ?? []).filter((p) => p.mine && !p.managed);
  const submit = (e: FormEvent) => { e.preventDefault(); if (name.trim()) create.mutate(name.trim()); };
  return (
    <div className="addpl" ref={box}>
      <button className={`btn ${small ? "quiet icon sm" : "quiet"}`} aria-label={`Add ${label} to a playlist`} aria-expanded={open} onClick={() => setOpen(!open)}>
        <ListIcon width={small ? 16 : 18} height={small ? 16 : 18} />{small ? null : "Add to playlist"}
      </button>
      {open && (
        <div className="addpl-menu" role="menu" aria-label="Your playlists">
          <form className="row tight" onSubmit={submit}>
            <input aria-label="New playlist name" placeholder="New playlist" value={name} onChange={(e) => setName(e.target.value)} />
            <button className="btn sm primary" disabled={busy || !name.trim()}>Create</button>
          </form>
          {lists.isLoading && <p className="muted" style={{ margin: "8px 4px" }}>Loading…</p>}
          {lists.isError && <p className="muted" style={{ margin: "8px 4px" }}>{errorText(lists.error)}</p>}
          {mine.map((p) => (
            <button key={p.id} role="menuitem" className="addpl-item" disabled={busy} onClick={() => addTo.mutate(p)}>
              <span className="wrap">{p.name}</span><span className="muted mono">{p.songs}</span>
            </button>
          ))}
          {lists.isSuccess && mine.length === 0 && <p className="muted" style={{ margin: "8px 4px" }}>No playlists of yours yet.</p>}
        </div>
      )}
    </div>
  );
}

/** A public link to a track, an album or a playlist, made on the music server (it must allow sharing) and copied. */
export function ShareButton({ body, label, small = false }: { body: Record<string, unknown>; label: string; small?: boolean }) {
  const on = usePlayerOn();
  const qc = useQueryClient();
  const toast = useToast();
  const make = useMutation({
    mutationFn: () => post<{ share: { url: string } }>("/api/player/shares", body),
    onSuccess: async ({ share }) => {
      qc.invalidateQueries({ queryKey: ["player-shares"] });
      let copied = false;
      try { await navigator.clipboard?.writeText(share.url); copied = !!navigator.clipboard; } catch { /* not allowed here */ }
      toast.push({ kind: "ok", text: copied ? `Link copied: ${share.url}` : `Share link: ${share.url}` });
    },
    onError: (e) => toast.push({ kind: "err", text: errorText(e) }),
  });
  if (!on) return null;
  return (
    <button className={`btn ${small ? "quiet icon sm" : "quiet"}`} disabled={make.isPending} aria-label={`Share ${label}`} title="Make a public link on your music server" onClick={() => make.mutate()}>
      <ShareIcon width={small ? 16 : 18} height={small ? 16 : 18} />{small ? null : "Share"}
    </button>
  );
}

/** Save the track's original file from the music server. */
export function DownloadButton({ path, label }: { path: string; label: string }) {
  const on = usePlayerOn();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  if (!on) return null;
  const go = () => {
    setBusy(true);
    post<{ url: string }>("/api/player/download", { path })
      .then(({ url }) => { const a = document.createElement("a"); a.href = url; a.download = ""; document.body.appendChild(a); a.click(); a.remove(); })
      .catch((e) => toast.push({ kind: "err", text: errorText(e) }))
      .finally(() => setBusy(false));
  };
  return (
    <button className="btn quiet icon sm" disabled={busy} aria-label={`Download ${label}`} title="Download the original file" onClick={go}>
      <Down width={16} height={16} />
    </button>
  );
}

interface ArtistInfoData {
  id: string; name: string; bio: string; lastfm_url: string; similar: { id: string; name: string; local: boolean }[];
  top: PlayTrack[]; top_missing: number;
}

/** What the music server knows about an artist (from Last.fm, through it): a biography, its radio, their most played
 *  songs you have, and artists like them. Nothing shows when the server has nothing. */
export function ArtistInfo({ name }: { name: string }) {
  const on = usePlayerOn();
  const m = useMusic();
  const toast = useToast();
  const [more, setMore] = useState(false);
  const q = useQuery({ queryKey: ["player-artist-info", name], enabled: on, retry: false, staleTime: 10 * 60_000,
    queryFn: () => get<ArtistInfoData>(`/api/player/artist-info?name=${enc(name)}`) });
  if (!on || !q.data) return null;
  const d = q.data;
  const radio = () => get<{ tracks: PlayTrack[] }>(`/api/player/radio?artist=${enc(name)}`)
    .then(({ tracks }) => (tracks.length ? m.play(tracks) : toast.push({ kind: "info", text: "Your music server knows no songs like these that you have" })))
    .catch((e) => toast.push({ kind: "err", text: errorText(e) }));
  return (
    <section className="artist-info">
      <div className="row tight" style={{ margin: "0 0 10px" }}>
        <button className="btn sm" onClick={radio}><Radio width={16} height={16} />Artist radio</button>
      </div>
      {d.bio && (
        <div className="bio">
          <p className={more ? "" : "clamp3"}>{d.bio}</p>
          <div className="row tight">
            <button className="btn quiet sm" onClick={() => setMore(!more)}>{more ? "Less" : "More"}</button>
            {d.lastfm_url && <a className="btn quiet sm" href={d.lastfm_url} target="_blank" rel="noreferrer">Last.fm</a>}
          </div>
        </div>
      )}
      {d.top.length > 0 && (
        <>
          <div className="sectionhead"><h2>Most played</h2></div>
          <ol className="list">
            {d.top.map((t, i) => (
              <li key={t.path} className="item" style={{ gridTemplateColumns: "auto 1fr auto" }}>
                <span className="ord">{i + 1}</span>
                <button className="qjump" aria-label={`Play ${t.title}`} onClick={() => m.play(d.top, i)}>
                  <span className="t wrap">{t.title}</span><span className="s wrap">{t.album}</span>
                </button>
                <button className="btn quiet icon sm" aria-label={`Add ${t.title} to the queue`} onClick={() => m.add([t])}><Plus width={16} height={16} /></button>
              </li>
            ))}
          </ol>
        </>
      )}
      {d.similar.length > 0 && (
        <>
          <div className="sectionhead"><h2>Similar artists</h2></div>
          <div className="row tight" style={{ flexWrap: "wrap" }}>
            {d.similar.map((a) => a.local
              ? <Link key={a.id || a.name} className="btn sm" to={`/library/artists/${enc(a.name)}`}>{a.name}</Link>
              : <Link key={a.id || a.name} className="btn quiet sm" to={`/discover?q=${enc(a.name)}&t=artist`} title="Not in your library: look for it">{a.name}</Link>)}
          </div>
        </>
      )}
    </section>
  );
}

/** An album's notes from the music server (Last.fm's description, through it), when it has any. */
export function AlbumNotes({ artist, album }: { artist: string; album: string }) {
  const on = usePlayerOn();
  const [more, setMore] = useState(false);
  const q = useQuery({ queryKey: ["player-album-info", artist, album], enabled: on, retry: false, staleTime: 10 * 60_000,
    queryFn: () => get<{ notes: string; lastfm_url: string }>(`/api/player/album-info?artist=${enc(artist)}&album=${enc(album)}`) });
  if (!on || !q.data?.notes) return null;
  return (
    <div className="bio" style={{ margin: "0 0 14px" }}>
      <p className={more ? "" : "clamp3"}>{q.data.notes}</p>
      <button className="btn quiet sm" onClick={() => setMore(!more)}>{more ? "Less" : "More"}</button>
    </div>
  );
}
