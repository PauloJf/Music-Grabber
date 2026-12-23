import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type ReactNode } from "react";
import { ApiKeys, Users } from "../components/AdminSections";
import { Banner, ErrorState, Pill, Section, Skeleton, Switch } from "../components/ui";
import { errorText, get, post } from "../lib/api";
import { ago, useMe, useStatus } from "../lib/hooks";
import { useToast } from "../lib/toast";
import type { Status } from "../lib/types";

interface Settings { settings: Record<string, string | number | boolean | null>; editable: Record<string, { kind: string; options: string[] | null }> }
const MASK = "********";
function catalogHint(c: Status["catalog"]) {
  if (c?.deezer === "closed") return "Deezer has closed its public catalogue: MusicBrainz, ListenBrainz and iTunes are used.";
  if (c?.deezer === "down") return "Deezer isn't answering at the moment.";
  return "Where searches, new releases and suggestions come from. Deezer is closing its public catalogue in January 2027.";
}
const PROVIDERS = [["deezer,ytdlp", "Deezer, then YouTube"], ["ytdlp", "YouTube only"], ["deezer", "Deezer only"]];

/** The page's sections, in order: who can use it, what it connects to, how it downloads and files, what it tells
 *  you, then keys for other apps and the server itself. */
const SECTIONS: [string, string][] = [["people", "People"], ["connections", "Connections"], ["downloads", "Downloads"], ["filing", "Filing"],
  ["notifications", "Notifications"], ["discovery", "New releases"], ["api-keys", "API keys"], ["system", "System"]];
const Field = ({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) => (
  <label className="field"><span>{label}</span>{children}{hint && <small className="muted">{hint}</small>}</label>
);

export default function SettingsPage() {
  const qc = useQueryClient();
  const toast = useToast();
  const status = useStatus();
  const me = useMe();
  const q = useQuery({ queryKey: ["settings"], queryFn: () => get<Settings>("/api/settings") });
  const [draft, setDraft] = useState<Record<string, string | number | boolean | null>>({});
  useEffect(() => { if (q.data) setDraft(q.data.settings); }, [q.data]);

  // A stored secret shows as the mask. Focusing it clears the box to type a new one; leaving it empty puts the mask
  // back, so clicking in and out never erases it (clearing on purpose is the Clear button).
  const secretProps = (k: string, placeholder: string) => ({
    type: "password", autoComplete: "off", value: String(draft[k] ?? ""), placeholder,
    onFocus: (e: { target: HTMLInputElement }) => { if (e.target.value === MASK) set(k, ""); },
    onBlur: (e: { target: HTMLInputElement }) => { if (!e.target.value && q.data?.settings[k] === MASK) set(k, MASK); },
    onChange: (e: { target: HTMLInputElement }) => set(k, e.target.value),
  });
  const dirty = q.data ? Object.keys(draft).filter((k) => String(draft[k] ?? "") !== String(q.data!.settings[k] ?? "")) : [];
  const set = (k: string, v: string | number | boolean) => setDraft((d) => ({ ...d, [k]: v }));
  const save = useMutation({
    mutationFn: () => post<{ applied: string[]; restart_required: string[]; spotify_reconnect?: boolean }>("/api/settings", Object.fromEntries(dirty.map((k) => [k, draft[k]]))),
    onSuccess: (r) => {
      if (r.restart_required.length) setNeedsRestart(r.restart_required);
      toast.push({ kind: "ok", text: r.restart_required.length ? `Saved. Restart to apply: ${r.restart_required.join(", ")}` : "Saved and applied" });
      if (r.spotify_reconnect) toast.push({ kind: "info", text: "New Spotify app: connect Spotify again" }); qc.invalidateQueries({ queryKey: ["settings"] }); qc.invalidateQueries({ queryKey: ["status"] }); },
    onError: (e) => toast.push({ kind: "err", text: errorText(e) }),
  });
  const test = useMutation({
    mutationFn: (which: "deezer" | "ntfy" | "tagger") => post<{ ok: boolean; message?: string; error?: string }>(`/api/settings/test-${which}`, testBody(which)),
    onSuccess: (r) => toast.push({ kind: r.ok ? "ok" : "err", text: r.message ?? r.error ?? (r.ok ? "Works" : "Failed") }),
    onError: (e) => toast.push({ kind: "err", text: errorText(e) }),
  });
  function testBody(which: "deezer" | "ntfy" | "tagger") {
    if (which === "deezer") return draft.deezer_arl && draft.deezer_arl !== MASK ? { deezer_arl: draft.deezer_arl } : {};
    if (which === "tagger") return { bpm_tagger_url: draft.bpm_tagger_url || undefined,
      bpm_tagger_api_key: draft.bpm_tagger_api_key && draft.bpm_tagger_api_key !== MASK ? draft.bpm_tagger_api_key : undefined };
    return {};
  }
  const [needsRestart, setNeedsRestart] = useState<string[]>([]);
  const restart = useMutation({
    mutationFn: () => post("/api/settings/restart"),
    onSuccess: () => { setNeedsRestart([]); toast.push({ kind: "info", text: "Restarting… back in a few seconds" });
      window.setTimeout(() => { qc.invalidateQueries({ queryKey: ["status"] }); qc.invalidateQueries({ queryKey: ["settings"] }); }, 6000); },
    onError: (e) => toast.push({ kind: "err", text: errorText(e) }),
  });
  const askRestart = () => { if (window.confirm("Restart Music Grabber now? Downloads in progress start again after the restart.")) restart.mutate(); };
  const connect = useMutation({ mutationFn: () => get<{ url: string }>("/api/spotify/authorize-url"), onSuccess: ({ url }) => window.open(url, "_blank", "noopener"), onError: (e) => toast.push({ kind: "err", text: errorText(e) }) });
  const disconnect = useMutation({ mutationFn: () => post("/api/spotify/disconnect"), onSuccess: () => { toast.push({ kind: "info", text: "Spotify disconnected" }); qc.invalidateQueries({ queryKey: ["status"] }); }, onError: (e) => toast.push({ kind: "err", text: errorText(e) }) });
  // Leaving with unsaved changes asks first: closing the tab, and any link inside the app.
  const unsaved = dirty.length > 0;
  useEffect(() => {
    if (!unsaved) return;
    const onUnload = (e: BeforeUnloadEvent) => e.preventDefault();
    const onClick = (e: MouseEvent) => {
      const a = (e.target as HTMLElement).closest?.("a[href]");
      if (!a || a.getAttribute("href")!.startsWith("#") || a.getAttribute("target") === "_blank" || e.ctrlKey || e.metaKey || e.shiftKey) return;
      if (!window.confirm("Leave without saving your changes?")) { e.preventDefault(); e.stopPropagation(); }
    };
    window.addEventListener("beforeunload", onUnload);
    document.addEventListener("click", onClick, true);
    return () => { window.removeEventListener("beforeunload", onUnload); document.removeEventListener("click", onClick, true); };
  }, [unsaved]);

  if (q.isLoading) return <Skeleton rows={4} />;
  if (q.isError) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const opts = (k: string) => q.data!.editable[k]?.options ?? [];
  const sp = status.data?.spotify;
  const str = (k: string) => String(draft[k] ?? "");
  const example = str("path_template").replace("{AlbumArtist}", "Dua Lipa").replace("{Album}", "Future Nostalgia").replace("{TrackNo:02d}", "05").replace("{Title}", "Levitating").replace("{ext}", str("output_format").split("-")[0]);

  return (
    <>
      <section className="hero" style={{ paddingBottom: 0 }}><div className="eyebrow">Settings</div><h1>Set it up once</h1>{!dirty.length && <div style={{ marginTop: 8 }}><Pill kind="ok">All saved</Pill></div>}</section>
      {needsRestart.length > 0 && (
        <Banner kind="warn" action={<button className="btn sm" disabled={restart.isPending} onClick={askRestart}>Restart now</button>}>
          Saved. Restart Music Grabber to apply: {needsRestart.join(", ")}.
        </Banner>
      )}

      <nav className="row tight secnav" aria-label="Settings sections">
        {SECTIONS.map(([id, label]) => <a key={id} className="chip" href={`#${id}`}>{label}</a>)}
      </nav>

      <Users meId={me.data?.user.id ?? null} />

      <Section id="connections" title="Connections">
        <div className="row" style={{ justifyContent: "space-between" }}>
          <div><b>Spotify</b> <span className="muted">(for watching playlists)</span><div className="muted" style={{ fontSize: 13 }}>{!sp ? "…" : !sp.configured ? "Client not configured: add the Spotify app below (and SPOTIFY_REDIRECT_URI)" : sp.connected ? "Connected" : "Not connected"}{sp?.last_error ? ` · ${sp.last_error}` : ""}</div></div>
          {sp?.configured && (sp.connected ? <button className="btn" onClick={() => { if (window.confirm("Disconnect Spotify? Watched playlists stop syncing until you connect it again.")) disconnect.mutate(); }}>Disconnect</button> : <button className="btn signal" disabled={connect.isPending} onClick={() => connect.mutate()}>Connect Spotify</button>)}
        </div>
        <Field label="Spotify app" hint={`From your app at developer.spotify.com. Add ${sp?.redirect_uri || "the redirect URI (SPOTIFY_REDIRECT_URI)"} as a redirect URI there. The secret is stored on this server and never shown again; a different client ID means connecting again. Empty: the environment's value.`}>
          <div className="row" style={{ flexWrap: "nowrap" }}>
            <input value={str("spotify_client_id")} placeholder="Client ID" autoComplete="off" aria-label="Spotify client ID" onChange={(e) => set("spotify_client_id", e.target.value)} />
            <input {...secretProps("spotify_client_secret", "Client secret")} aria-label="Spotify client secret" />
            {q.data!.settings.spotify_client_secret === MASK && <button type="button" className="btn quiet" onClick={() => set("spotify_client_secret", "")}>Clear</button>}
          </div>
        </Field>
        <Field label="Deezer ARL" hint="Your own session cookie. Stored on this server, never shown again. A free account downloads at 128 kbps. Empty: the environment's value.">
          <div className="row" style={{ flexWrap: "nowrap" }}>
            <input {...secretProps("deezer_arl", "Paste a new ARL")} aria-label="Deezer ARL" />
            <button className="btn" disabled={test.isPending} onClick={() => test.mutate("deezer")}>Test</button>
          </div>
        </Field>
        <Field label="BPM Tagger" hint="Each person's music joins their library on BPM Tagger (pick their account under People above). The address Music Grabber calls, and an API key with the ingest scope from BPM Tagger's Settings → Integrations → API keys. The key is stored on this server and never shown again. Empty: the environment's value.">
          <div className="row" style={{ flexWrap: "nowrap" }}>
            <input value={str("bpm_tagger_url")} placeholder="http://bpm-tagger:5000" aria-label="BPM Tagger address" onChange={(e) => set("bpm_tagger_url", e.target.value)} />
            <input {...secretProps("bpm_tagger_api_key", "API key (bpt_…)")} aria-label="BPM Tagger API key" />
            {q.data!.settings.bpm_tagger_api_key === MASK && <button type="button" className="btn quiet" onClick={() => set("bpm_tagger_api_key", "")}>Clear</button>}
            <button className="btn" disabled={test.isPending} onClick={() => test.mutate("tagger")}>Test</button>
          </div>
        </Field>
      </Section>

      <Section id="downloads" title="Downloads">
        <Field label="Sources, in order"><select value={str("provider_order")} onChange={(e) => set("provider_order", e.target.value)}>
          {PROVIDERS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}{!PROVIDERS.some(([v]) => v === str("provider_order")) && <option value={str("provider_order")}>{str("provider_order")}</option>}</select></Field>
        <div className="row" style={{ alignItems: "flex-start" }}>
          <div className="grow"><Field label="Output format"><select value={str("output_format")} onChange={(e) => set("output_format", e.target.value)}>{opts("output_format").map((o) => <option key={o}>{o}</option>)}</select></Field></div>
          <div className="grow"><Field label="Deezer quality" hint="320 and FLAC need a paid account"><select value={str("deezer_quality")} onChange={(e) => set("deezer_quality", e.target.value)}>{opts("deezer_quality").map((o) => <option key={o}>{o}</option>)}</select></Field></div>
        </div>
        <div className="row" style={{ alignItems: "flex-start" }}>
          <div className="grow"><Field label="Auto-download above" hint="A match at or above this score downloads without asking"><input type="number" step="0.01" min="0" max="1" value={str("auto_accept_threshold")} onChange={(e) => set("auto_accept_threshold", e.target.value)} /></Field></div>
          <div className="grow"><Field label="Ask below" hint="Below this there's nothing worth asking about"><input type="number" step="0.01" min="0" max="1" value={str("ask_threshold")} onChange={(e) => set("ask_threshold", e.target.value)} /></Field></div>
        </div>
        <Switch checked={!!draft.fill_metadata} onChange={(v) => set("fill_metadata", v)} label="Fill missing tags from the catalogue" hint="(track number, year, ISRC, genre; before each download)" />
        <Switch checked={!!draft.lyrics_enabled} onChange={(v) => set("lyrics_enabled", v)} label="Embed lyrics when available" />
        <Switch checked={!!draft.grab_dry_run} onChange={(v) => set("grab_dry_run", v)} label="Dry run" hint="(search and score, never download)" />
      </Section>

      <Section id="filing" title="Filing" hint="Where finished files go, relative to your music folder.">
        <Field label="Path template"><input value={str("path_template")} onChange={(e) => set("path_template", e.target.value)} /></Field>
        <div className="mono ink2" style={{ fontSize: 13 }}>→ {example}</div>
      </Section>

      <Section id="notifications" title="Notifications" hint="A ping through ntfy when a track needs you or a download fails.">
        <Field label="ntfy server and topic">
          <div className="row" style={{ flexWrap: "nowrap" }}>
            <input value={str("ntfy_url")} placeholder="https://ntfy.sh" aria-label="ntfy server" onChange={(e) => set("ntfy_url", e.target.value)} />
            <input {...secretProps("ntfy_topic", "topic")} aria-label="ntfy topic" />
            <button className="btn" disabled={test.isPending} onClick={() => test.mutate("ntfy")}>Send test</button>
          </div>
        </Field>
        <Switch checked={!!draft.ntfy_notify_done} onChange={(v) => set("ntfy_notify_done", v)} label="Ping for every finished track" hint="(off = only problems)" />
      </Section>

      <Section id="discovery" title="New releases and suggestions" hint="Reads the public catalogue in the background and your own library. Each part can be switched off; what is already learned is kept.">
        <Field label="Catalogue" hint={catalogHint(status.data?.catalog)}>
          <select value={str("catalog") || "auto"} onChange={(e) => set("catalog", e.target.value)}>
            <option value="auto">Automatic: Deezer while it answers</option>
            <option value="open">MusicBrainz, ListenBrainz and iTunes</option>
            <option value="deezer">Deezer only</option>
          </select>
        </Field>
        <Switch checked={!!draft.releases_enabled} onChange={(v) => set("releases_enabled", v)} label="New releases and suggestions" />
        {/* The parts only matter with the feature on: hidden until then. */}
        {!!draft.releases_enabled && (
          <div className="subopts">
            <Switch checked={!!draft.suggest_gaps} onChange={(v) => set("suggest_gaps", v)} label="Albums you're missing from artists you own" />
            <Switch checked={!!draft.suggest_artists} onChange={(v) => set("suggest_artists", v)} label="Artists you may like" />
            <Switch checked={!!draft.suggest_songs} onChange={(v) => set("suggest_songs", v)} label="Songs to try" hint="(from ListenBrainz's recommendations and mixes around your top artists)" />
            <Switch checked={!!draft.suggest_plays} onChange={(v) => set("suggest_plays", v)} label="Use what each person played lately" hint="(their ListenBrainz name or Navidrome login, from Account)" />
            <Switch checked={!!draft.suggest_stars} onChange={(v) => set("suggest_stars", v)} label="Use the songs, albums and artists you starred" hint="(in Navidrome, or BPM Tagger with the OpenSubsonic library index)" />
            <Switch checked={!!draft.releases_notify} onChange={(v) => set("releases_notify", v)} label="Send one ntfy ping when new releases turn up" hint="(needs ntfy above; one shared topic, so per-account hides don't apply)" />
          </div>
        )}
      </Section>

      <ApiKeys />

      <Section id="system" title="System">
        {status.data && (
          <dl className="kv" style={{ margin: 0 }}>
            <dt>Library index</dt><dd>{status.data.library.index}, {status.data.library.tracks} tracks</dd>
            <dt>BPM analysis</dt><dd>{status.data.analysis === "none" ? "off" : status.data.analysis}</dd>
            <dt>After filing</dt><dd>{status.data.hooks.join(", ") || "nothing"}</dd>
            <dt>Version</dt><dd className="mono">{status.data.version} <span className="muted">· up {ago(new Date(Date.now() - status.data.uptime_seconds * 1000).toISOString()).replace(" ago", "")}</span></dd>
          </dl>
        )}
        <Banner kind="warn">These are set by environment variables and need a restart to change: music folder, library index, BPM analysis, hooks.</Banner>
        <div className="row">
          <button className="btn" disabled={restart.isPending} onClick={askRestart}>{restart.isPending ? "Restarting…" : "Restart Music Grabber"}</button>
          <span className="muted" style={{ fontSize: 13 }}>Applies what is read only at start, e.g. the BPM Tagger address for BPM analysis over its API.</span>
        </div>
      </Section>

      <div style={{ height: 70 }} />
      {dirty.length > 0 && (
        <div className="selbar" role="region" aria-label="Save settings">
          <span className="grow">{dirty.length} unsaved change{dirty.length > 1 ? "s" : ""}</span>
          <button className="btn quiet sm" style={{ color: "inherit" }} onClick={() => q.data && setDraft(q.data.settings)}>Discard</button>
          <button className="btn signal sm" disabled={save.isPending} onClick={() => save.mutate()}>{save.isPending ? "Saving…" : "Save changes"}</button>
        </div>
      )}
    </>
  );
}
