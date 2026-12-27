import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type ChangeEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { Bars, Card, DAYPART, ListenBrainzName, day, hour, n } from "../components/insights";
import { Banner, Cover, Empty, ErrorState, SectionHead, Skeleton } from "../components/ui";
import { ApiError, errorText, get, post, put } from "../lib/api";
import { ago, plural, useMe, usePlayerOn } from "../lib/hooks";
import { useMusic, type PlayTrack } from "../lib/music";
import { PlayButtons } from "../components/ServerActions";
import { Back, Forward } from "../components/icons";
import { useToast } from "../lib/toast";
import type { User, Week, WeekList, WrappedTopTrack, WrappedYears } from "../lib/types";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const SHOWN = 8;                 // previous weeks listed before "Show more"

/** "15 to 21 December", "29 December to 4 January 2026": the year only where it isn't this one. */
export function weekName(start: string, end: string, thisYear = new Date().getFullYear()) {
  const [a, b] = [day(start), day(end)];
  const from = start.slice(5, 7) === end.slice(5, 7) ? a.split(" ")[0] : a;
  return `${from} to ${b}${Number(end.slice(0, 4)) === thisYear ? "" : ` ${end.slice(0, 4)}`}`;
}

function Change({ w }: { w: Week }) {
  const now = w.stats?.minutes ?? 0, was = w.previous?.minutes;
  if (was == null) return null;
  const than = w.in_progress ? "by this point last week" : "the week before";
  if (!was) return <p>You played nothing {than}.</p>;
  const pct = Math.round(((now - was) / was) * 100);
  return <p>{pct === 0 ? <>About the same as {than}</> : <><b>{n(Math.abs(pct))}% {pct > 0 ? "more" : "less"}</b> than {than}</>} ({n(was)} minutes).</p>;
}

function Tracks({ items, label }: { items: WrappedTopTrack[]; label: string }) {
  const on = usePlayerOn();
  const m = useMusic();
  const playable = items.filter((t) => t.play).map((t): PlayTrack => ({ ...t.play!, cover_url: t.play!.cover_url || t.cover_url || undefined }));
  return (
    <Card title="Top songs" wide>
      <ol className="list">
        {items.map((t) => {
          const text = <div className="wrap"><div className="t clamp2">{t.title}</div><div className="s"><span>{t.artist}</span><span>{plural(t.plays, "play")}</span></div></div>;
          const at = t.play ? playable.findIndex((p) => p.path === t.play!.path) : -1;
          return (
            <li key={t.rank} className="song ranked">
              <span className="ord">{t.rank}</span>
              <Cover src={t.play?.cover_url || t.cover_url} name={t.title} />
              {on && at >= 0 ? <button className="playt" aria-label={`Play ${t.title}`} onClick={() => m.play(playable, at)}>{text}</button> : text}
              {t.play ? <span /> : <Link className="btn sm" to={`/discover?q=${encodeURIComponent(`${t.artist} ${t.title}`)}`} aria-label={`Find ${t.title}`}>Find it</Link>}
            </li>);
        })}
      </ol>
      {playable.length > 0 && <div className="row tight" style={{ marginTop: 12 }}><PlayButtons label={label} load={async () => playable} /></div>}
    </Card>
  );
}

function Story({ w }: { w: Week }) {
  const s = w.stats!;
  const name = weekName(w.start, w.end);
  if (!s.total_listens)
    return <Empty title={w.in_progress ? "Nothing played yet this week" : "Nothing played that week"}>Plays show up here once they reach ListenBrainz.</Empty>;
  const lead = s.top_artists?.[0];
  const best = s.weekdays ? s.weekdays.indexOf(Math.max(...s.weekdays)) : -1;
  return (
    <div className="wr-cards">
      <Card title={w.in_progress ? "This week so far" : "Minutes"} tone="ink" wide>
        <div className="wr-big">{n(s.minutes)}</div>
        <p>minutes of music{s.minutes_estimated ? " (about: some plays had no length)" : ""}, {n(s.total_listens)} plays of {n(s.tracks)} songs by {n(s.artists)} artists.</p>
        <Change w={w} />
      </Card>

      {lead && (
        <Card title="Your artist of the week" tone="signal">
          <div className="wr-spot">
            <Cover src={lead.image_url} name={lead.name} round size="lg" />
            <div><h2 className="wr-name">{lead.dz_id ? <Link to={`/artist/${lead.dz_id}`}>{lead.name}</Link> : lead.name}</h2>
              <p>{n(lead.plays)} plays, {n(lead.minutes)} minutes.</p></div>
          </div>
        </Card>
      )}

      {s.weekdays && (
        <Card title="Plays per day">
          <Bars values={s.weekdays} labels={DAYS} mark={best} />
          <p>Most on <b>{s.peak_weekday}</b> ({n(s.weekdays[best])}), mostly around {hour(s.peak_hour)}: {DAYPART[s.daypart ?? ""] ?? "a listener"}.</p>
        </Card>
      )}

      {!!w.tracks?.length && <Tracks items={w.tracks} label={`the top songs of ${name}`} />}

      {(s.top_artists?.length ?? 0) > 1 && (
        <Card title="Top artists">
          <ol className="list">
            {s.top_artists!.map((a, i) => (
              <li key={a.name} className="song ranked">
                <span className="ord">{i + 1}</span><Cover src={a.image_url} name={a.name} round />
                <div className="t wrap">{a.dz_id ? <Link to={`/artist/${a.dz_id}`}>{a.name}</Link> : a.name}</div>
                <span className="muted small num">{plural(a.plays, "play")}</span>
              </li>))}
          </ol>
        </Card>
      )}

      {!!s.top_albums?.length && (
        <Card title="Top albums">
          <ol className="list">
            {s.top_albums.map((a, i) => (
              <li key={`${a.title}-${a.artist}`} className="song ranked">
                <span className="ord">{i + 1}</span><Cover src={a.cover_url} name={a.title} />
                <div className="wrap"><div className="t clamp2">{a.title}</div><div className="s">{a.artist}</div></div>
                <span className="muted small num">{plural(a.plays, "play")}</span>
              </li>))}
          </ol>
        </Card>
      )}

      {w.new && w.new.count > 0 && (
        <Card title="New to you" wide>
          <div className="wr-big sm">{n(w.new.count)}</div>
          <p>{w.new.count === 1 ? "artist" : "artists"} you hadn't played before, going back to {day(w.new.since)} {w.new.since.slice(0, 4)}: {w.new.top.map((a) => a.name).join(", ")}{w.new.count > w.new.top.length ? " and more" : ""}.</p>
        </Card>
      )}
    </div>
  );
}

function Previous({ list, open }: { list: WeekList; open: string }) {
  const [all, setAll] = useState(false);
  const weeks = list.weeks.filter((x) => x.start !== list.current);
  const top = Math.max(1, ...weeks.map((x) => x.minutes));
  if (!weeks.length) return list.reading ? <p className="muted">Reading your earlier weeks…</p> : null;
  // The open week stays in the list even when it is further back than the first few.
  const shown = all || weeks.findIndex((x) => x.start === open) >= SHOWN ? weeks : weeks.slice(0, SHOWN);
  return (
    <section aria-label="Previous weeks">
      <SectionHead title="Previous weeks" />
      <ol className="list">
        {shown.map((x) => (
          <li key={x.start}>
            <Link to={`/me/${x.start}`} className={x.start === open ? "wk on" : "wk"} aria-current={x.start === open ? "page" : undefined}>
              <span className="wrap"><span className="t">{weekName(x.start, x.end)}</span><span className="s">{x.top_artist && `Mostly ${x.top_artist}`}</span></span>
              <span className="num">{n(x.minutes)} min</span>
              <i aria-hidden style={{ width: `${Math.max(1, (x.minutes / top) * 100)}%` }} />
            </Link>
          </li>))}
      </ol>
      {shown.length < weeks.length && <button className="btn sm" onClick={() => setAll(true)}>Show all {n(weeks.length)} weeks</button>}
      {list.reading && <p className="muted">Still reading from ListenBrainz: more weeks may appear.</p>}
    </section>
  );
}

function WeekView({ list, start }: { list: WeekList; start: string }) {
  const q = useQuery({
    queryKey: ["weeks", start, list.updated_at], queryFn: () => get<Week>(`/api/weeks/${start}`), placeholderData: (old) => (old?.start === start ? old : undefined),
    refetchInterval: (query) => (query.state.data?.state === "fetching" ? 3000 : false),
  });
  // Previous and next among the weeks with plays, plus the current one.
  const starts = [...new Set([list.current, ...list.weeks.map((x) => x.start)])].sort();
  const older = starts.filter((x) => x < start).pop(), newer = starts.find((x) => x > start);
  const to = (x: string) => (x === list.current ? "/me" : `/me/${x}`);
  const w = q.data;
  return (
    <>
      <div className="wk-head">
        {older ? <Link className="btn quiet icon" to={to(older)} aria-label="Earlier week"><Back /></Link> : <span />}
        <h2>{w ? weekName(w.start, w.end) : "…"}</h2>
        {newer ? <Link className="btn quiet icon" to={to(newer)} aria-label="Later week"><Forward /></Link> : <span />}
      </div>
      {q.isLoading ? <Skeleton rows={4} />
        : q.isError ? (q.error instanceof ApiError && q.error.code === "invalid_week"
          ? <Empty title="No such week"><Link to="/me">Back to this week</Link></Empty> : <ErrorState error={q.error} retry={() => q.refetch()} />)
          : w!.state === "error" ? <Banner kind="err">ListenBrainz: {w!.error}</Banner>
            : w!.state === "fetching" ? <p className="muted" aria-busy="true">Reading this week from ListenBrainz…</p> : <Story w={w!} />}
    </>
  );
}

/** A square, 256 px JPEG of the chosen picture: small to keep, and without the original's location and camera data. */
export async function shrinkPhoto(file: File, size = 256): Promise<string> {
  const src = await new Promise<string>((ok, bad) => { const r = new FileReader(); r.onload = () => ok(String(r.result)); r.onerror = bad; r.readAsDataURL(file); });
  const img = await new Promise<HTMLImageElement>((ok, bad) => { const i = new Image(); i.onload = () => ok(i); i.onerror = () => bad(new Error("That file isn't a picture this browser can open.")); i.src = src; });
  const side = Math.min(img.naturalWidth, img.naturalHeight);
  const c = document.createElement("canvas");
  c.width = c.height = size;
  const g = c.getContext("2d")!;
  g.fillStyle = "#fff"; g.fillRect(0, 0, size, size);                 // a transparent PNG would turn black
  g.drawImage(img, (img.naturalWidth - side) / 2, (img.naturalHeight - side) / 2, side, side, 0, 0, size, size);
  return c.toDataURL("image/jpeg", 0.85);
}

function Profile({ user, token }: { user: User; token: boolean }) {
  const qc = useQueryClient();
  const toast = useToast();
  const save = useMutation({
    mutationFn: async (file: File | null) => put("/api/me/avatar", { image: file ? await shrinkPhoto(file) : "" }),
    onSuccess: (_, file) => { qc.invalidateQueries({ queryKey: ["me"] }); toast.push({ kind: "ok", text: file ? "Photo saved" : "Photo removed" }); },
    onError: (e) => toast.push({ kind: "err", text: errorText(e) }),
  });
  const pick = (e: ChangeEvent<HTMLInputElement>) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) save.mutate(f); };
  return (
    <section className="me-head">
      <Cover src={user.avatar} name={user.username} round size="lg" />
      <div className="wrap">
        <h1>{user.username}</h1>
        <div className="row tight">
          {!token && <label className="btn sm">{save.isPending ? "Saving…" : user.avatar ? "Change photo" : "Add a photo"}
            <input type="file" accept="image/*" className="sr" disabled={save.isPending} onChange={pick} /></label>}
          {!token && user.avatar && <button className="btn quiet sm" disabled={save.isPending} onClick={() => save.mutate(null)}>Remove photo</button>}
          <Link className="btn sm" to="/account">Account</Link>
          {user.role === "admin" && <Link className="btn sm phone-only" to="/settings">Settings</Link>}
          <Link className="btn sm phone-only" to="/help">Help</Link>
        </div>
      </div>
    </section>
  );
}

/** The way to Wrapped, on top: this year's while it is open, else the latest one there is. */
function WrappedCard() {
  const y = useQuery({ queryKey: ["wrapped"], queryFn: () => get<WrappedYears>("/api/wrapped"), staleTime: 10 * 60_000, retry: false }).data;
  if (!y?.listenbrainz_user || !y.years.length) return null;
  const year = y.years[0], now = y.current_open && year === y.current_year;
  return (
    <Link to={`/wrapped/${year}`} className="wr-card signal me-wrapped">
      <b className="wr-name">{now ? `Your ${year} Wrapped is ready` : `Your ${year} Wrapped`}</b>
      <span>{now ? "Your year in minutes, artists and songs." : `Your ${y.current_year} opens on ${day(y.current_opens)}.`}</span>
    </Link>
  );
}

export default function MePage() {
  const { start } = useParams();
  const me = useMe();
  const qc = useQueryClient();
  const toast = useToast();
  const q = useQuery({
    queryKey: ["weeks"], queryFn: () => get<WeekList>("/api/weeks"), staleTime: 60_000,
    refetchInterval: (query) => { const d = query.state.data; return d && (d.state === "fetching" || d.reading) ? 3000 : false; },
  });
  const refresh = useMutation({
    mutationFn: () => post<WeekList>("/api/weeks/refresh"),
    onSuccess: (d) => qc.setQueryData(["weeks"], d),
    onError: (e) => toast.push({ kind: "err", text: errorText(e) }),
  });
  const d = q.data;
  const token = me.data?.via === "token";
  return (
    <>
      {me.data && <Profile user={me.data.user} token={token} />}
      <WrappedCard />
      {token && <Banner kind="warn">You are signed in with the shared API token, which has no ListenBrainz name. Sign in with an account.</Banner>}
      {q.isLoading && <Skeleton rows={4} />}
      {q.isError && <ErrorState error={q.error} retry={() => q.refetch()} />}
      {d && !d.listenbrainz_user && !token && (
        <div className="form">
          <p>Your weeks are read from your <a href="https://listenbrainz.org" target="_blank" rel="noreferrer">ListenBrainz</a> history. Listens there are public, so the user name is enough: no password or token.</p>
          <ListenBrainzName />
        </div>
      )}
      {d?.listenbrainz_user && (d.state === "error"
        ? <Banner kind="err" action={<button className="btn sm" disabled={refresh.isPending} onClick={() => refresh.mutate()}>Try again</button>}>ListenBrainz: {d.error}</Banner>
        : d.state === "fetching"
          ? <div className="wr-fetch" aria-busy="true"><h2>Reading your plays from ListenBrainz…</h2><p className="muted num">{n(d.fetched)} plays so far. The first time takes a minute or so.</p><Skeleton rows={3} /></div>
          : <>
            <WeekView key={start ?? d.current} list={d} start={start ?? d.current} />
            <Previous list={d} open={start ?? d.current} />
            <div className="row between" style={{ marginTop: 24 }}>
              <span className="muted">{d.reading ? "Updating from ListenBrainz…" : `Read from ListenBrainz ${ago(d.updated_at)}`}{d.error ? `. The last update failed: ${d.error}` : ""}</span>
              <button className="btn sm" disabled={refresh.isPending || d.reading} onClick={() => refresh.mutate()}>Refresh</button>
            </div>
          </>)}
    </>
  );
}
