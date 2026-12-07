import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent, type ReactNode } from "react";
import { Link, Navigate, useLocation, useNavigate, useParams } from "react-router-dom";
import { Banner, Cover, Empty, ErrorState, Pill, Skeleton } from "../components/ui";
import { ApiError, errorText, get, patch, post } from "../lib/api";
import { ago, useMe } from "../lib/hooks";
import { useToast } from "../lib/toast";
import type { Wrapped as W, WrappedTrack, WrappedYear, WrappedYears } from "../lib/types";
import WrappedStory from "./WrappedStory";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const DAYPART: Record<string, string> = { morning: "a morning listener", afternoon: "an afternoon listener", evening: "an evening listener", night: "a night owl" };
const n = (v?: number) => (v ?? 0).toLocaleString("en-GB");
const day = (iso?: string) => (iso ? new Date(`${iso.slice(0, 10)}T12:00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "long" }) : "");
const hour = (h?: number) => (h == null ? "" : `${String(h).padStart(2, "0")}:00`);

/** Ask for the ListenBrainz user name: saved on the account, like the theme. */
export function ListenBrainzName({ current, onSaved }: { current?: string; onSaved?: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [name, setName] = useState(current ?? "");
  const save = useMutation({
    mutationFn: () => patch("/api/me/prefs", { listenbrainz_user: name.trim() }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["me"] }); qc.invalidateQueries({ queryKey: ["wrapped"] }); toast.push({ kind: "ok", text: name.trim() ? "ListenBrainz name saved" : "ListenBrainz name removed" }); onSaved?.(); },
    onError: (e) => toast.push({ kind: "err", text: errorText(e) }),
  });
  const submit = (e: FormEvent) => { e.preventDefault(); save.mutate(); };
  return (
    <form className="stack" onSubmit={submit} aria-label="Your ListenBrainz account">
      <label className="field"><span>ListenBrainz user name</span>
        <input autoComplete="off" autoCapitalize="off" spellCheck={false} maxLength={64} value={name} onChange={(e) => setName(e.target.value)} placeholder="as in listenbrainz.org/user/…" /></label>
      <div><button className="btn primary" disabled={save.isPending}>{save.isPending ? "Saving…" : "Save"}</button></div>
    </form>
  );
}

function Card({ eyebrow, tone = "", wide = false, children }: { eyebrow: string; tone?: "ink" | "signal" | ""; wide?: boolean; children: ReactNode }) {
  return <section className={`wr-card ${tone} ${wide ? "wide" : ""}`}><div className="eyebrow">{eyebrow}</div>{children}</section>;
}

function TrackList({ items, round = false }: { items: WrappedTrack[]; round?: boolean }) {
  return (
    <ol className="list wr-list">
      {items.map((t, i) => (
        <li key={`${t.title}-${t.artist}`} className="item" style={{ gridTemplateColumns: "28px 44px 1fr auto" }}>
          <span className="ord">{i + 1}</span>
          <Cover src={t.cover_url} name={t.title} round={round} />
          <div className="wrap"><div className="t">{t.title}</div><div className="s">{t.artist}</div></div>
          <div className="row tight">{t.grabbed && <Pill kind="ok" title="Music Grabber filed this one">grabbed</Pill>}<span className="mono muted">{n(t.plays)}×</span></div>
        </li>
      ))}
    </ol>
  );
}

function Bars({ values, labels, mark }: { values: number[]; labels: string[]; mark?: number }) {
  const top = Math.max(1, ...values);
  return (
    <div className="wr-bars" style={{ gridTemplateColumns: `repeat(${values.length}, 1fr)` }} role="img" aria-label={labels.map((l, i) => `${l}: ${values[i]}`).join(", ")}>
      {values.map((v, i) => (
        <div key={i} className="wr-bar"><i className={i === mark ? "on" : ""} style={{ height: `${Math.max(2, (v / top) * 100)}%` }} /><span>{labels[i]}</span></div>
      ))}
    </div>
  );
}

const when = (range: string, year: number) => (range === "this_year" ? "this year" : range === "year" ? `in ${year}` : "of all time");

function Social({ w }: { w: W }) {
  const s = w.social;
  if (!s || (!s.fan && !s.similar_users.length && !s.household.length)) return null;
  return (
    <>
      {s.fan && (
        <Card eyebrow="Biggest fan" tone="signal">
          <div className="wr-big sm">{s.fan.rank ? `#${s.fan.rank}` : `${Math.round((s.fan.share ?? 0) * 100)}%`}</div>
          <p>{s.fan.rank
            ? <>You were <b>{s.fan.name}</b>'s number {s.fan.rank} listener on ListenBrainz {when(s.fan.range, w.year)}, out of {n(s.fan.listeners)}.</>
            : <>of every <b>{s.fan.name}</b> play on ListenBrainz {when(s.fan.range, w.year)} was yours, among {n(s.fan.listeners)} listeners.</>}</p>
        </Card>
      )}
      {(s.household.length > 0 || s.similar_users.length > 0) && (
        <Card eyebrow="Taste twins">
          {s.household.map((m) => (
            <p key={m.account}><b>{m.account}</b>: {Math.round(m.similarity * 100)}% alike{m.shared.length ? `, you both played ${m.shared.join(", ")}` : ""}.</p>))}
          {s.similar_users.length > 0 && <p className="muted">On ListenBrainz: {s.similar_users.map((u, i) => (
            <span key={u.user_name}>{i ? ", " : ""}<a href={`https://listenbrainz.org/user/${encodeURIComponent(u.user_name)}/`} target="_blank" rel="noreferrer">{u.user_name}</a> ({Math.round(u.similarity * 100)}%)</span>))}.</p>}
        </Card>
      )}
    </>
  );
}

function Story({ w }: { w: W }) {
  const lead = w.top_artists?.[0];
  const peakMonth = w.months ? w.months.indexOf(Math.max(...w.months)) : -1;
  const late = w.first_day && !w.first_day.endsWith("-01-01") && w.first_day > `${w.year}-01-07`;
  return (
    <div className="wr-cards">
      <Card eyebrow={`${w.year} in minutes`} tone="ink" wide>
        <div className="wr-big">{n(w.minutes)}</div>
        <p>minutes of music{w.minutes_estimated ? " (about: some plays had no length)" : ""}, {n(w.total_listens)} plays of {n(w.tracks)} tracks by {n(w.artists)} artists, on {n(w.days_listened)} days.</p>
        {late && <p className="wr-note">Counting from {day(w.first_day)}, the first play ListenBrainz has for {w.year}.</p>}
      </Card>

      {lead && (
        <Card eyebrow="Your artist of the year" tone="signal">
          <div className="wr-spot">
            <Cover src={lead.image_url} name={lead.name} size="lg" round />
            <div>
              <h2 className="wr-name">{lead.dz_id ? <Link to={`/artist/${lead.dz_id}`}>{lead.name}</Link> : lead.name}</h2>
              <p>{n(lead.plays)} plays, {n(lead.minutes)} minutes.</p>
            </div>
          </div>
        </Card>
      )}

      <Social w={w} />

      {w.on_repeat && (
        <Card eyebrow="On repeat">
          <h2 className="wr-name">{w.on_repeat.title}</h2>
          <p className="ink2">{w.on_repeat.artist}</p>
          <p>{n(w.on_repeat.plays)} times on {day(w.on_repeat.date)}.</p>
        </Card>
      )}

      {!!w.top_artists?.length && (
        <Card eyebrow="Top artists" wide>
          <ol className="list wr-list">
            {w.top_artists.map((a, i) => (
              <li key={a.name} className="item" style={{ gridTemplateColumns: "28px 44px 1fr auto" }}>
                <span className="ord">{i + 1}</span><Cover src={a.image_url} name={a.name} round />
                <div className="t wrap">{a.dz_id ? <Link to={`/artist/${a.dz_id}`}>{a.name}</Link> : a.name}</div>
                <span className="mono muted">{n(a.plays)}×</span>
              </li>))}
          </ol>
        </Card>
      )}

      {!!w.top_tracks?.length && <Card eyebrow="Top tracks" wide><TrackList items={w.top_tracks} /></Card>}

      {!!w.top_albums?.length && (
        <Card eyebrow="Top albums" wide>
          <div className="grid">{w.top_albums.map((a) => (
            <div key={`${a.title}-${a.artist}`} className="tile"><Cover src={a.cover_url} name={a.title} size="xl" /><div><div className="tn">{a.title}</div><div className="ts">{a.artist} · {n(a.plays)} plays</div></div></div>))}
          </div>
        </Card>
      )}

      {w.months && (
        <Card eyebrow="Month by month" wide>
          <Bars values={w.months} labels={MONTHS} mark={peakMonth} />
          {peakMonth >= 0 && <p>Your biggest month was <b>{new Date(2000, peakMonth, 1).toLocaleDateString("en-GB", { month: "long" })}</b>.</p>}
        </Card>
      )}

      {w.hours && (
        <Card eyebrow="When you listen">
          <Bars values={w.hours} labels={w.hours.map((_, h) => (h % 6 === 0 ? String(h) : ""))} mark={w.peak_hour} />
          <p>You are {DAYPART[w.daypart ?? ""] ?? "a listener"}: most plays around {hour(w.peak_hour)}, and on {w.peak_weekday}s.</p>
        </Card>
      )}

      <Card eyebrow="Small records">
        <dl className="kv wr-kv">
          {w.streak && <><dt>Longest streak</dt><dd>{n(w.streak.days)} days in a row{w.streak.days > 1 ? ` (${day(w.streak.start)} to ${day(w.streak.end)})` : ""}</dd></>}
          {w.busiest_day && <><dt>Busiest day</dt><dd>{day(w.busiest_day.date)}, {n(w.busiest_day.plays)} plays</dd></>}
          {w.first_listen && <><dt>First play</dt><dd>{w.first_listen.title} <span className="muted">· {w.first_listen.artist}</span></dd></>}
          <dt>Albums</dt><dd>{n(w.albums)} different ones</dd>
        </dl>
      </Card>

      <Card eyebrow="Music Grabber's part" tone="ink">
        <div className="wr-big sm">{n(w.grabber.filed)}</div>
        <p>tracks filed in {w.year}. You played tracks it grabbed {n(w.grabber.plays)} times ({n(w.grabber.tracks)} different ones){w.grabber.top_tracks ? `, and ${w.grabber.top_tracks} of your top ${w.top_tracks?.length ?? 10} came through it` : ""}.</p>
      </Card>
    </div>
  );
}

function YearView({ year }: { year: number }) {
  const nav = useNavigate();
  const story = useLocation().pathname.endsWith("/story");
  const qc = useQueryClient();
  const toast = useToast();
  const q = useQuery({
    queryKey: ["wrapped", year], queryFn: () => get<WrappedYear>(`/api/wrapped/${year}`),
    refetchInterval: (query) => (query.state.data && (query.state.data.state === "fetching" || query.state.data.refreshing) ? 2000 : false),
  });
  const refresh = useMutation({
    mutationFn: () => post<WrappedYear>(`/api/wrapped/${year}/refresh`),
    onSuccess: (d) => { qc.setQueryData(["wrapped", year], d); toast.push({ kind: "ok", text: `Reading ${year} from ListenBrainz again…` }); },
    onError: (e) => toast.push({ kind: "err", text: errorText(e) }),
  });
  if (q.isLoading) return <Skeleton rows={4} />;
  if (q.isError) {
    const e = q.error;
    if (e instanceof ApiError && e.code === "not_yet") return <Empty title={`${year} isn't wrapped yet`}>{e.message}.</Empty>;
    return <ErrorState error={e} retry={() => q.refetch()} />;
  }
  const d = q.data!;
  if (d.state === "error") return <Banner kind="err" action={<button className="btn sm" onClick={() => refresh.mutate()}>Try again</button>}>ListenBrainz: {d.error}</Banner>;
  if (d.state === "fetching")
    return <div className="wr-fetch" aria-busy="true"><h2>Reading {year} from ListenBrainz…</h2><p className="muted mono">{n(d.fetched)} plays so far. ListenBrainz hands them out a thousand a second, so a busy year takes a minute.</p><Skeleton rows={3} /></div>;
  const w = d.wrapped!;
  return (
    <>
      <div className="row" style={{ justifyContent: "space-between", margin: "4px 0 16px" }}>
        <span className="muted mono">{d.refreshing ? "Updating from ListenBrainz…" : d.updated_at ? `Read from ListenBrainz ${ago(d.updated_at)}` : ""}{d.error ? ` · last update failed: ${d.error}` : ""}</span>
        <button className="btn sm" onClick={() => refresh.mutate()} disabled={refresh.isPending || d.refreshing}>Refresh</button>
      </div>
      {w.total_listens === 0
        ? <Empty title={`No plays in ${year}`}>ListenBrainz has nothing for <b>{d.listenbrainz_user}</b> that year. Plays from BPM Tagger or Navidrome show up once they are sent to ListenBrainz.</Empty>
        : <>
          <button className="btn primary wr-play" onClick={() => nav(`/wrapped/${year}/story`)}>▶ Play your {year}</button>
          <Story w={w} />
          {story && <WrappedStory w={w} onClose={() => nav(`/wrapped/${year}`, { replace: true })} />}
        </>}
    </>
  );
}

export default function Wrapped() {
  const { year: param } = useParams();
  const me = useMe();
  const years = useQuery({ queryKey: ["wrapped"], queryFn: () => get<WrappedYears>("/api/wrapped"), staleTime: 60_000 });
  const via = me.data?.via;
  const y = years.data;
  const year = param ? Number(param) : y?.years[0];
  if (param && y && !y.years.includes(Number(param)) && y.listenbrainz_user) return <Navigate to="/wrapped" replace />;
  return (
    <>
      <section className="hero">
        <div className="eyebrow">Wrapped</div>
        <h1>{year ? `Your ${year},` : "Your year,"}<br />played back.</h1>
        <p>What you listened to, read from your <a href="https://listenbrainz.org" target="_blank" rel="noreferrer">ListenBrainz</a> history. This year's opens on 1 December; earlier years are always here.</p>
      </section>
      {via === "token" && <Banner kind="warn">You are signed in with the shared API token, which has no ListenBrainz name. Sign in with an account.</Banner>}
      {years.isLoading && <Skeleton rows={3} />}
      {years.isError && (years.error instanceof ApiError && years.error.code === "listenbrainz_user_unknown"
        ? <div style={{ maxWidth: 560 }}><Banner kind="err">ListenBrainz has no user called <b>{me.data?.user.prefs.listenbrainz_user}</b>. Check the spelling.</Banner>
          <ListenBrainzName key={me.data?.user.prefs.listenbrainz_user} current={me.data?.user.prefs.listenbrainz_user} /></div>
        : <ErrorState error={years.error} retry={() => years.refetch()} />)}
      {y && !y.listenbrainz_user && via !== "token" && (
        <div style={{ maxWidth: 560 }}>
          <p>Tell Music Grabber whose listens to read. ListenBrainz listens are public, so the user name is enough: no password or token.</p>
          <ListenBrainzName />
        </div>
      )}
      {y?.listenbrainz_user && (
        <>
          {y.years.length > 1 && (
            <nav className="seg wr-years" aria-label="Year">
              {y.years.map((v) => <Link key={v} to={`/wrapped/${v}`} className={v === year ? "on" : ""} aria-current={v === year ? "page" : undefined}>{v}</Link>)}
            </nav>
          )}
          {!y.current_open && <p className="muted">Your {y.current_year} Wrapped opens on {day(y.current_opens)}.</p>}
          {year ? <YearView key={year} year={year} /> : <Empty title="Nothing to wrap yet">ListenBrainz has no plays for <b>{y.listenbrainz_user}</b> in an earlier year.</Empty>}
          <p className="muted" style={{ margin: "30px 0 70px" }}>Reading <b>{y.listenbrainz_user}</b> on ListenBrainz. <Link to="/account">Change it in Account</Link>.</p>
        </>
      )}
    </>
  );
}
