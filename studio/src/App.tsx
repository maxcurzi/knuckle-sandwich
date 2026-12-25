import { Component, Suspense, useEffect, useLayoutEffect, useRef, useState, type ErrorInfo, type ReactNode } from "react";
import { layerFacts } from "./data/facts";
import { KIND, layerById, LAYERS, type LayerId } from "./data/layers";
import { getRoute, go, routeHref, useRoute } from "./data/route";
import { hasFile, useArtifact, useDesign, useStore, useThreads } from "./data/store";
import type { DesignPoint } from "./data/types";
import { RichText } from "./pair/bits";
import { select, useEntity, useSelected } from "./pair/entity";
import { KnockOnMap } from "./pair/KnockOn";
import { Panel } from "./pair/Panel";
import { StatusBlock, VariantSwitch, verdict } from "./shell/Band";
import { Compare } from "./shell/Compare";
import { BuildStrip, PromptBar } from "./shell/Dock";
import { Ground } from "./shell/Ground";
import { LayerHead, ToolHead } from "./shell/Head";
import { LookButton, LookSwitch } from "./shell/Look";
import { play, skipMove } from "./shell/moves";
import { Stack, useLitLayers, Wordmark } from "./shell/Stack";
import { release } from "./data/metrics";
import { calm } from "./skins/look";
import { Plate, usePaper } from "./skins/Plate";
import { useArt } from "./stage/press";
import { Ledger } from "./views/_ledger/Ledger";
import { viewById, viewHere, viewsOf, type ViewDef } from "./views/registry";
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

/** Which slab and which tab an address means. Both "#/…/reducer" and "#/…/mechanics" work. */
function resolve(view: string): { layer: LayerId | null; tab: ViewDef | "ledger" | null } {
  if (view === "overview") return { layer: null, tab: viewById("overview") ?? null };
  if (view.endsWith(".all")) { const l = layerById(view.slice(0, -4)); if (l) return { layer: l.id, tab: "ledger" }; }
  const l = layerById(view);
  if (l) return { layer: l.id, tab: viewsOf(l.id)[0] ?? "ledger" };
  const v = viewById(view);
  return v ? { layer: v.layer, tab: v } : { layer: null, tab: null };
}
const Lone = ({ children }: { children: ReactNode }) => <div className="view k-scrollbar"><div className="view-pad"><Plate className="view-sheet" hold={false}>{children}</Plate></div></div>;

function Stage({ view }: { view: string }) {
  const { manifest, error, info, variant } = useDesign();
  const indexError = useStore((s) => s.indexError), index = useStore((s) => s.index);
  const { layer, tab } = resolve(view), scroll = useRef<HTMLDivElement>(null);
  if (!info) return <Lone><div className="page"><div className="k-empty"><b>{index == null ? "Loading…" : indexError ? "No designs to show" : "No joint here yet"}</b><p className="k-prose">{indexError ? `${indexError}. The studio reads data/index.json next to this page.` : index != null && "Describe one in the bar below and choose “New joint”."}</p></div></div></Lone>;
  if (!manifest && (info.draft || variant?.status === "building" || variant?.built === false)) return <InTheMaking />;
  if (!manifest) return error ? <Lone><div className="page"><div className="k-empty"><b>This version cannot be opened.</b><p className="k-prose">{error}</p></div></div></Lone> : <div className="view" />;
  if (!tab) return <Lone><div className="page"><div className="k-empty"><b>There is no view called “{view}”.</b><a className="k-link" href={routeHref({ view: "overview", at: undefined })}>Back to the {KIND.noun}</a></div></div></Lone>;
  const L = layer ? layerById(layer)! : null, tabs = layer ? viewsOf(layer) : [];
  const missing = tab !== "ledger" ? (tab.needs ?? []).filter((f) => !hasFile(manifest, f)) : [];
  const Body = tab === "ledger" ? null : tab.component, key = tab === "ledger" ? `${layer}.all` : tab.id;
  const body = (
    <Guard name={key}>
      <Suspense fallback={<div className="page"><p className="k-note">Loading…</p></div>}>
        {missing.length > 0 ? <div className="page"><div className="k-empty"><b>Not built yet for this version.</b><p className="k-prose">This view needs {missing.join(", ")}. The strip at the bottom shows how far the pipeline got.</p></div></div>
          : Body ? <Body /> : <Ledger layer={layer!} />}
      </Suspense>
    </Guard>
  );
  if (tab !== "ledger" && tab.fill) return <div className="view view-fill" key={key}>{body}</div>;
  return (
    <div className="view k-scrollbar" ref={scroll} key={layer ?? key}>
      <div className="view-pad">
        {L ? <LayerHead layer={L} /> : tab !== "ledger" && tab.lead && <ToolHead title={tab.title} lead={tab.lead} />}
        {L && <nav className="view-tabs" aria-label={`Inside ${L.word}`}>
          {tabs.map((t) => <button key={t.id} aria-pressed={tab !== "ledger" && t.id === tab.id} onClick={() => go({ view: t.id })}>{t.title}</button>)}
          <button aria-pressed={tab === "ledger"} onClick={() => go({ view: `${L.id}.all` })}>All numbers</button>
        </nav>}
        <Plate className="view-sheet" hold={false} seed={key} key={key}><div className="view-in">{body}</div></Plate>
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
    <Lone><div className="page making">
      <h1 className="k-h1">{info?.title || "New joint"}</h1>
      {info?.brief && <p className="k-lead">{info.brief}</p>}
      <div className="working" role="status">{draft?.doing || (job?.state === "running" ? (job.stages.findLast((s) => s.state === "running") ? "The pipeline is running" : "Knuckle is working on it") : "Waiting for the first build")}</div>
      {draft?.text && <div className="k-prose"><RichText text={draft.text} /></div>}
      {job && job.lines.length > 0 && <div className="joblog k-scrollbar" role="log">{job.lines.slice(-12).map((l, i) => <p key={i}><b>{l.from === "knuckle" ? "Knuckle" : l.from}</b> {l.text}</p>)}</div>}
      <p className="k-note">Each layer fills in as its steps finish, and the strip at the bottom shows how far it is. You can leave this page and the work goes on.</p>
    </div></Lone>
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

const ALL = LAYERS.map((l) => l.id);
/** The page on screen follows the address, but a new layer gets an entrance first. */
function useShown(box: React.RefObject<HTMLElement | null>): string {
  const r = useRoute(), [shown, setShown] = useState(r.view), { layer } = resolve(r.view), { manifest } = useDesign(), size = useArtifact<DesignPoint>("sizing.json").data;
  const tones = useLitLayers(), arts = useArt(ALL, tones, layer), now = useRef({ shown, arts, manifest, size });
  now.current = { shown, arts, manifest, size };
  useEffect(() => {
    const { shown: was, arts: a, manifest: m, size: s } = now.current;
    if (r.view === was) return;
    const from = resolve(was), to = resolve(r.view), el = box.current, view = el?.querySelector<HTMLElement>(":scope > .view") ?? null;
    if (calm() || !el || !m || !from.tab || (from.layer === to.layer && !!to.layer) || document.visibilityState !== "visible") { skipMove(); setShown(r.view); return; }
    void play({ layer: to.layer ? layerById(to.layer)! : null, from: from.layer ? layerById(from.layer)! : null, art: to.layer ? a[to.layer] : undefined, facts: to.layer ? layerFacts(to.layer, m, s) : [], box: el, view, swap: () => setShown(getRoute().view) });
  }, [r.view]);
  // whatever happens to an entrance, the address wins
  useEffect(() => { if (shown === r.view) return; const t = setTimeout(() => setShown(getRoute().view), 1500); return () => clearTimeout(t); }, [r.view, shown]);
  // the page of the design before may not exist in this one
  return resolve(shown).tab ? shown : r.view;
}

export function App() {
  const r = useRoute(), main = useRef<HTMLElement>(null), shown = useShown(main);
  const { info, manifest } = useDesign();
  const panel = useStore((s) => s.panel), notice = useStore((s) => s.notice), sel = useSelected();
  const [map, setMap] = useState(false), [stack, setStack] = useState(false);
  const { layer } = resolve(r.view), side = usePaper<HTMLDivElement>("side", 5);
  // the version menu and old links keep the view when the design changes, also from a joint to a robot
  useLayoutEffect(() => { const view = viewHere(r.view); if (info && view !== r.view) go({ view, at: undefined }, true); }, [info, r.view]);
  // a link with a selection opens its panel
  useEffect(() => { if (sel && !useStore.getState().panel) useStore.setState({ panel: "talk" }); }, [sel]);
  useEffect(() => { if (panel !== "knock") setMap(false); }, [panel]);
  useEffect(() => { document.title = [layer ? layerById(layer)!.word : r.view === "broke" ? "What broke?" : null, info?.title, "KnuckleSandwich"].filter(Boolean).join(", "); }, [layer, r.view, info?.title]);
  useEffect(() => {
    const f = (e: KeyboardEvent) => {
      if ((e.target as Element).closest("input,textarea,select") || e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === "Escape") { if (stack) setStack(false); else if (!map) select(undefined); }
      const n = Number(e.key);
      if (e.key === "0") go({ view: "overview", vs: undefined, at: undefined }); else if (n >= 1 && n <= LAYERS.length) go({ view: LAYERS[n - 1].id, vs: undefined, at: undefined });
    };
    addEventListener("keydown", f);
    return () => removeEventListener("keydown", f);
  }, [stack, map]);
  const home = routeHref({ view: "overview", vs: undefined, at: undefined }), broke = routeHref({ view: "broke", vs: undefined, at: undefined });
  const tone = manifest ? verdict(release(manifest)).tone : "idle";
  return (
    <div className="app" data-panel={panel ? "" : undefined} data-view={shown === "overview" ? "overview" : layer ? "layer" : "tool"} data-tone={tone}>
      <a className="skip" href="#main" onClick={(e) => { e.preventDefault(); document.getElementById("main")?.focus(); }}>Skip to the content</a>
      <Ground />
      <div className="rail">
        <a className="rail-top" href={home} aria-label="KnuckleSandwich, back to the overview" aria-current={r.view === "overview" ? "page" : undefined}><RailMark /></a>
        <Stack active={layer} />
        {viewById("broke") && <a className="broke" href={broke} aria-current={r.view === "broke" ? "page" : undefined}>What broke?</a>}
        <div className="rail-foot"><LookButton /><button className="foot-btn" onClick={() => useStore.setState({ panel: panel ? null : "talk" })} aria-pressed={!!panel}>Talk</button></div>
      </div>
      <header className="band">
        <button className="band-stack" aria-label="Open the layers" aria-expanded={stack} onClick={() => setStack(!stack)}><svg viewBox="0 0 34 30" width="34" height="30" aria-hidden="true" fill="currentColor"><path d="M1 5 33 1l-1 6L2 10zM2 13l30-3-1 7-28 3zM3 23l27-2-1 6L4 30z" /></svg></button>
        <StatusBlock />
        {info?.fixture && <span className="example" title="Generated by studio/fixture/make_fixture.py so the studio can be tried without the pipeline">Example data, not a real design</span>}
        <VariantSwitch />
      </header>
      <main className="main" id="main" tabIndex={-1} ref={main}>
        <Stage view={shown} />
        {r.vs && manifest && <Compare vs={r.vs} />}
        {map && <MapSheet onClose={() => setMap(false)} />}
      </main>
      <div className={`side pp pp-side ${panel ? "" : "shut"}`} ref={side}>{panel && <Panel onMap={() => setMap(true)} />}</div>
      <footer className="dock"><PromptBar /><BuildStrip /></footer>
      {stack && (
        <div className="stack-full">
          <Ground />
          <div className="stack-full-top"><a href={home} onClick={() => setStack(false)}><Wordmark w={170} /></a><button className="k-btn solid" onClick={() => setStack(false)}>Close</button></div>
          <Stack active={layer} full onPick={() => setStack(false)} />
          {viewById("broke") && <a className="broke" href={broke} onClick={() => setStack(false)}>What broke?</a>}
          <LookSwitch />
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
  return <Wordmark w={compact && narrow ? 66 : 196} small={compact && narrow} />;
}
