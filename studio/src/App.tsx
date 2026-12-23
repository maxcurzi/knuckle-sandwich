import { Component, Suspense, useEffect, useState, type ErrorInfo, type ReactNode } from "react";
import { layerById, LAYERS, type LayerId } from "./data/layers";
import { go, routeHref, useRoute } from "./data/route";
import { hasFile, useDesign, useStore, useThreads } from "./data/store";
import { RichText } from "./pair/bits";
import { Panel } from "./pair/Panel";
import { KnockOnMap } from "./pair/KnockOn";
import { select, useEntity, useSelected } from "./pair/entity";
import { StatusBlock, VariantSwitch } from "./shell/Band";
import { Compare } from "./shell/Compare";
import { BuildStrip, PromptBar } from "./shell/Dock";
import { Stack, Wordmark } from "./shell/Stack";
import { Ledger } from "./views/_ledger/Ledger";
import { viewById, viewsOf, type ViewDef } from "./views/registry";
import "./shell/shell.css";

class Guard extends Component<{ name: string; children: ReactNode }, { error: string }> {
  state = { error: "" };
  static getDerivedStateFromError(e: unknown) { return { error: e instanceof Error ? e.message : String(e) }; }
  componentDidCatch(e: unknown, info: ErrorInfo) { console.error(`View "${this.props.name}" crashed`, e, info.componentStack); }
  componentDidUpdate(p: { name: string }) { if (p.name !== this.props.name && this.state.error) this.setState({ error: "" }); }
  render() {
    return this.state.error ? <div className="page"><div className="k-empty"><b>This view stopped with an error.</b><p className="k-prose">{this.state.error}</p><p className="k-note">The rest of the studio still works. The numbers behind this layer are under “All numbers”.</p></div></div> : this.props.children;
  }
}

function useTheme(): [string, () => void] {
  const [t, setT] = useState(() => document.documentElement.dataset.theme ?? "");
  const sys = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  const now = t || sys;
  const flip = () => {
    const n = now === "dark" ? "light" : "dark", keep = n === sys ? "" : n;
    if (keep) document.documentElement.dataset.theme = keep; else delete document.documentElement.dataset.theme;
    try { if (keep) localStorage.setItem("ks-theme", keep); else localStorage.removeItem("ks-theme"); } catch { /* private window */ }
    setT(keep);
  };
  return [now, flip];
}

/** Which slab and which tab an address means. Both "#/…/reducer" and "#/…/mechanics" work. */
function resolve(view: string): { layer: LayerId | null; tab: ViewDef | "ledger" | null } {
  if (view === "overview") return { layer: null, tab: viewById("overview") ?? null };
  if (view.endsWith(".all")) { const l = layerById(view.slice(0, -4)); if (l) return { layer: l.id, tab: "ledger" }; }
  const l = layerById(view);
  if (l) return { layer: l.id, tab: viewsOf(l.id)[0] ?? "ledger" };
  const v = viewById(view);
  return v ? { layer: v.layer, tab: v } : { layer: null, tab: null };
}

function Stage() {
  const { view } = useRoute();
  const { manifest, error, info, variant } = useDesign();
  const indexError = useStore((s) => s.indexError), index = useStore((s) => s.index);
  const { layer, tab } = resolve(view);
  if (!info) return <div className="page"><div className="k-empty"><b>{index == null ? "Loading…" : indexError ? "No designs to show" : "No joint here yet"}</b><p className="k-prose">{indexError ? `${indexError}. The studio reads data/index.json next to this page.` : index != null && "Describe one in the bar below and choose “New joint”."}</p></div></div>;
  if (!manifest && (info.draft || variant?.status === "building" || variant?.built === false)) return <InTheMaking />;
  if (!manifest) return <div className="page">{error ? <div className="k-empty"><b>This version cannot be opened.</b><p className="k-prose">{error}</p></div> : <p className="k-note">Loading…</p>}</div>;
  if (!tab) return <div className="page"><div className="k-empty"><b>There is no view called “{view}”.</b><a className="k-link" href={routeHref({ view: "overview" })}>Back to the joint</a></div></div>;
  const L = layer ? layerById(layer)! : null, tabs = layer ? viewsOf(layer) : [];
  const missing = tab !== "ledger" ? (tab.needs ?? []).filter((f) => !hasFile(manifest, f)) : [];
  const Body = tab === "ledger" ? null : tab.component;
  const key = tab === "ledger" ? `${layer}.all` : tab.id;
  return (
    <div className="view">
      {L && (
        <header className="view-head">
          <div><h1 className="view-word">{L.word}</h1><p>{L.does}</p></div>
          {tabs.length > 0 && <nav className="k-seg" aria-label={`Inside ${L.word}`}>
            {tabs.map((t) => <button key={t.id} aria-pressed={tab !== "ledger" && t.id === tab.id} onClick={() => go({ view: t.id })}>{t.title}</button>)}
            <button aria-pressed={tab === "ledger"} onClick={() => go({ view: `${L.id}.all` })}>All numbers</button>
          </nav>}
        </header>
      )}
      <div className={`view-body ${tab !== "ledger" && tab.fill ? "fill" : "k-scrollbar"}`} key={key}>
        <Guard name={key}>
          <Suspense fallback={<div className="page"><p className="k-note">Loading…</p></div>}>
            {missing.length > 0 ? <div className="page"><div className="k-empty"><b>Not built yet for this version.</b><p className="k-prose">This view needs {missing.join(", ")}. The build strip below shows how far the pipeline got.</p></div></div>
              : Body ? <Body /> : <Ledger layer={layer!} />}
          </Suspense>
        </Guard>
      </div>
    </div>
  );
}

/** A joint that is being designed right now: the brief, and what is happening to it. */
function InTheMaking() {
  const { info, design } = useDesign();
  const job = useStore((s) => Object.values(s.jobs).filter((j) => j.design === design).at(-1));
  const working = useThreads().find((t) => t.status === "working"), draft = useStore((s) => (working ? s.drafts[working.id] : undefined));
  return (
    <div className="view-body k-scrollbar"><div className="page making">
      <h1 className="k-h1">{info?.title || "New joint"}</h1>
      {info?.brief && <p className="k-lead">{info.brief}</p>}
      <div className="working" role="status">{draft?.doing || (job?.state === "running" ? (job.stages.findLast((s) => s.state === "running") ? "The pipeline is running" : "Knuckle is working on it") : "Waiting for the first build")}</div>
      {draft?.text && <div className="k-prose"><RichText text={draft.text} /></div>}
      {job && job.lines.length > 0 && <div className="joblog k-scrollbar" role="log">{job.lines.slice(-12).map((l, i) => <p key={i}><b>{l.from === "knuckle" ? "Knuckle" : l.from}</b> {l.text}</p>)}</div>}
      <p className="k-note">The layers fill up from the bottom strip as the steps finish. You can leave this page; the work goes on.</p>
    </div></div>
  );
}

function MapSheet({ onClose }: { onClose: () => void }) {
  const sel = useSelected(), { manifest } = useDesign(), e = useEntity(sel ?? "");
  useEffect(() => { const f = (ev: KeyboardEvent) => { if (ev.key === "Escape") onClose(); }; addEventListener("keydown", f); return () => removeEventListener("keydown", f); }, []);
  if (!sel || !manifest) return null;
  return (
    <section className="sheet map-sheet" aria-label={`Knock-on map of ${e.title}`}>
      <header className="map-head"><div><h2 className="k-h2">What moves with {e.title}</h2><p className="k-note">Read from left to right. Click a box to put it in the middle.</p></div><button className="k-btn small" onClick={onClose}>Close the map</button></header>
      <div className="map-scroll k-scrollbar" key={sel} ref={(el) => { const me = el?.querySelector<HTMLElement>(".node.me"); if (el && me) { el.scrollLeft = me.offsetLeft - 270; el.scrollTop = me.offsetTop - el.clientHeight / 2; } }}><KnockOnMap id={sel} manifest={manifest} /></div>
    </section>
  );
}

export function App() {
  const r = useRoute();
  const { info, manifest } = useDesign();
  const panel = useStore((s) => s.panel), notice = useStore((s) => s.notice), sel = useSelected();
  const [map, setMap] = useState(false), [stack, setStack] = useState(false);
  const [theme, flip] = useTheme();
  const { layer } = resolve(r.view);
  // a link with a selection opens its panel
  useEffect(() => { if (sel && !useStore.getState().panel) useStore.setState({ panel: "talk" }); }, [sel]);
  useEffect(() => { if (panel !== "knock") setMap(false); }, [panel]);
  useEffect(() => { document.title = [layer ? layerById(layer)!.word : null, info?.title, "KnuckleSandwich"].filter(Boolean).join(", "); }, [layer, info?.title]);
  useEffect(() => {
    const f = (e: KeyboardEvent) => {
      if ((e.target as Element).closest("input,textarea,select") || e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === "Escape") { if (stack) setStack(false); else if (!map) select(undefined); }
      const n = Number(e.key);
      if (e.key === "0") go({ view: "overview", vs: undefined }); else if (n >= 1 && n <= LAYERS.length) go({ view: LAYERS[n - 1].id, vs: undefined });
    };
    addEventListener("keydown", f);
    return () => removeEventListener("keydown", f);
  }, [stack, map]);
  return (
    <div className="app" data-panel={panel ? "" : undefined}>
      <a className="skip" href="#main" onClick={(e) => { e.preventDefault(); document.getElementById("main")?.focus(); }}>Skip to the content</a>
      <div className="rail">
        <a className="rail-top" href={routeHref({ view: "overview", vs: undefined })} aria-label="KnuckleSandwich, back to the whole joint" aria-current={r.view === "overview" ? "page" : undefined}><RailMark /></a>
        <Stack active={layer} />
        <div className="rail-foot"><button onClick={flip}>{theme === "dark" ? "Light" : "Dark"}</button><button onClick={() => useStore.setState({ panel: panel ? null : "talk" })} aria-pressed={!!panel}>Talk</button></div>
      </div>
      <header className="band">
        <button className="band-stack" aria-label="Open the layers" aria-expanded={stack} onClick={() => setStack(!stack)}><svg viewBox="0 0 26 26" width="26" height="26" aria-hidden="true"><path d="M2 3h22v5H2zM2 18h22v5H2z" fill="currentColor" /><path d="M0 10.500h26v5H0z" fill="var(--pink)" /></svg></button>
        <StatusBlock />
        {info?.fixture && <span className="example" title="Generated by studio/fixture/make_fixture.py so the studio can be tried without the pipeline">Example data, not a real design</span>}
        <VariantSwitch />
      </header>
      <main className="main" id="main" tabIndex={-1}>
        <Stage />
        {r.vs && manifest && <Compare vs={r.vs} />}
        {map && <MapSheet onClose={() => setMap(false)} />}
      </main>
      {panel && <div className="side"><Panel onMap={() => setMap(true)} /></div>}
      <footer className="dock"><BuildStrip /><PromptBar /></footer>
      {stack && (
        <div className="stack-full">
          <div className="stack-full-top"><a href={routeHref({ view: "overview", vs: undefined })} onClick={() => setStack(false)}><Wordmark w={150} /></a><button onClick={flip} className="k-btn small">{theme === "dark" ? "Light" : "Dark"}</button><button className="k-btn small solid" onClick={() => setStack(false)}>Close</button></div>
          <Stack active={layer} onPick={() => setStack(false)} />
        </div>
      )}
      {notice && <div className={`notice ${notice.bad ? "bad-n" : ""}`} role={notice.bad ? "alert" : "status"}>{notice.text}<button aria-label="Dismiss" onClick={() => useStore.setState({ notice: null })}>×</button></div>}
    </div>
  );
}
function RailMark() {
  const compact = useStore((s) => s.panel != null);
  const [narrow, setNarrow] = useState(() => matchMedia("(max-width: 1599px)").matches);
  useEffect(() => { const m = matchMedia("(max-width: 1599px)"), f = () => setNarrow(m.matches); m.addEventListener("change", f); return () => m.removeEventListener("change", f); }, []);
  return <Wordmark w={compact && narrow ? 68 : 210} small={compact && narrow} />;
}
