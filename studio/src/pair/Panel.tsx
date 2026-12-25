/** The right-hand panel: talk about the selected element, see its knock-on effects, or read every check. */
import { useEffect, useRef } from "react";
import { api } from "../data/api";
import { sortChecks, statusText, type Check } from "../data/types";
import { counted, gateOf, others, release } from "../data/metrics";
import { layerById } from "../data/layers";
import { plural, value, withUnit } from "../data/format";
import { act, loadLocks, useDesign, useMode, useStore, useTalk, useThreads } from "../data/store";
import { go } from "../data/route";
import { byOthers, ConfidenceMark, EntityLink, Explain, limitText, Plain, roomText, StatusMark } from "./bits";
import { select, useEntity, useSelected } from "./entity";
import { KnockOnList } from "./KnockOn";
import { NewThread, ThreadView } from "./Threads";
import { calm } from "../skins/look";

export function CheckLine({ c, link = true }: { c: Check; link?: boolean }) {
  return (
    <div className="chk">
      <span style={{ display: "flex", gap: 8, alignItems: "start" }}><StatusMark status={c.status} bare />{link ? <EntityLink id={c.id}>{c.title}</EntityLink> : <b>{c.title}</b>}</span>
      <span className="v"><b>{withUnit(c.value, c.unit)}</b>{c.limit != null && c.sense !== "info" && <><br /><span className="k-note">{limitText(c)}</span></>}</span>
      <span className="m">{c.margin != null && <span className={c.status === "warn" ? "warned" : undefined}>{roomText(c)}. </span>}<Explain c={c} /></span>
    </div>
  );
}

function LockLine({ id }: { id: string }) {
  const e = useEntity(id);
  const { design } = useDesign();
  const live = useMode() === "live";
  if (!/^(param|req):/.test(id)) return null;
  if (e.lock) return (
    <p className="lockline"><span>Locked by you{e.lock.reason ? `: ${e.lock.reason}` : ""}</span>
      <button className="k-btn small" disabled={!live} onClick={() => act(() => api.unlock(design, id), "Unlocked. The agent may change it again.").then(() => loadLocks(design))}>Unlock</button></p>
  );
  return <button className="k-btn small" style={{ justifySelf: "start" }} disabled={!live} title={live ? "The agent will not change it" : undefined} onClick={() => act(() => api.lock(design, id, e.entity?.value, ""), "Locked. The agent will leave it alone.").then(() => loadLocks(design))}>Lock this value</button>;
}

/** Name, value, what it means, and whatever is wrong with it: the head of the panel for any element. */
function Who({ id }: { id: string }) {
  const e = useEntity(id), c = e.check, v = c ? c.value : e.entity?.value, bad = c ? [] : sortChecks(e.checks.filter((x) => x.status !== "pass"));
  return (
    <div className="who">
      <div className="who-top"><h2>{e.title}</h2></div>
      {v != null && <p className={`who-val ${typeof v === "string" ? "word" : ""}`}>{withUnit(v, c?.unit ?? e.entity?.unit)}</p>}
      {c && <p style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}><StatusMark status={c.status} label={`${statusText(c)}${c.margin != null && c.limit != null ? `, ${roomText(c)}` : ""}`} /></p>}
      {c ? <div className="k-prose" style={{ fontSize: 14 }}><Explain c={c} /></div> : e.entity?.note && <p className="k-prose" style={{ fontSize: 14 }}><Plain c={{ method: e.entity.note }} /></p>}
      {bad.length > 0 && <div>{bad.map((x) => <CheckLine key={x.id} c={x} />)}</div>}
    </div>
  );
}
/** Where it comes from, what it belongs to, and the checks it passes. */
function Facts({ id }: { id: string }) {
  const e = useEntity(id), { manifest } = useDesign(), c = e.check, L = e.layer ? layerById(e.layer) : null, sure = c?.confidence ?? e.entity?.confidence, source = c?.evidence ?? e.entity?.source;
  const fine = c ? [] : sortChecks(e.checks.filter((x) => x.status === "pass")), again = c && manifest ? others(manifest, c) : [];
  return (
    <div className="who">
      <dl>
        {sure && <><dt>How sure</dt><dd><ConfidenceMark confidence={sure} source={source} />{byOthers(sure, source) && <span className="k-note who-by">Another project measured this part on its own bench. Yours may differ.</span>}</dd></>}
        {c?.limit != null && c.sense !== "info" && <><dt>Limit</dt><dd>{limitText(c)}</dd></>}
        {e.entity?.source && <><dt>Source</dt><dd>{/^https?:/.test(e.entity.source) ? <a className="k-link" href={e.entity.source} target="_blank" rel="noreferrer noopener">{e.entity.source.replace(/^https?:\/\//, "")}</a> : value(e.entity.source)}</dd></>}
        {L && <><dt>Belongs to</dt><dd><button className="k-link" onClick={() => go({ view: L.id })}>{L.word}</button></dd></>}
        <dt>Id</dt><dd className="k-id">{id}</dd>
      </dl>
      <LockLine id={id} />
      {again.length > 0 && <div><p className="k-note">Other steps worked out the same thing. The last step has the most detail, so its number is the one the pages show.</p>{again.map((x) => <p key={x.id} className="who-again"><EntityLink id={x.id}>{x.title}</EntityLink><b>{withUnit(x.value, x.unit)}</b></p>)}</div>}
      {fine.length > 0 && <div>{fine.map((x) => <CheckLine key={x.id} c={x} />)}</div>}
      {c && c.entities.length > 0 && <p className="k-note">About {c.entities.map((x, i) => <span key={x}>{i > 0 && ", "}<EntityLink id={x} /></span>)}</p>}
    </div>
  );
}
/** Everything about one element in one piece, for a view that wants it outside the panel. */
export const Inspector = ({ id }: { id: string }) => <><Who id={id} /><Facts id={id} /></>;

function TalkTab() {
  const sel = useSelected();
  const anchor = useStore((s) => s.anchor);
  const all = useThreads(), live = useTalk() === "live";
  const mine = sel ? all.filter((t) => t.entity === sel).sort((a, b) => Number(a.status === "resolved") - Number(b.status === "resolved")) : [];
  // what was just said comes into sight, so the answer is seen when it starts
  const last = useRef<HTMLDivElement>(null), said = mine.reduce((n, t) => n + t.messages.length, 0), was = useRef({ sel, said });
  useEffect(() => { const w = was.current; was.current = { sel, said }; if (w.sel === sel && said > w.said) last.current?.scrollIntoView({ block: "start", behavior: calm() ? "auto" : "smooth" }); }, [sel, said]);
  if (!sel) {
    const open = all.filter((t) => t.status !== "resolved");
    const flags = open.filter((t) => t.messages.at(-1)?.kind === "flag"), rest = open.filter((t) => !flags.includes(t));
    return (
      <div className="panel-body k-scrollbar">
        <p className="k-prose" style={{ fontSize: 14 }}>Click anything on the screen, a gear, a wire, a number or a spot on a plot, and talk about it here.</p>
        {!open.length && <p className="k-note">No open threads.</p>}
        {[...rest.filter((t) => t.status === "working"), ...flags, ...rest.filter((t) => t.status !== "working")].map((t) => <ThreadView key={t.id} thread={t} showEntity />)}
      </div>
    );
  }
  // the newest open thread is the one that may just have grown
  const newest = mine.reduce<string>((a, t) => { const x = mine.find((m) => m.id === a), at = (y?: typeof t) => y?.messages.at(-1)?.ts ?? ""; return at(t) >= at(x) ? t.id : a; }, ""), box = <NewThread entity={sel} anchor={anchor} />;
  return (
    <div className="panel-body k-scrollbar" key={sel}>
      <Who id={sel} />
      {mine.map((t) => <div key={t.id} ref={t.id === newest ? last : undefined} className="talk-one"><ThreadView thread={t} /></div>)}
      {live && box}
      <Facts id={sel} />
      {!live && box}
    </div>
  );
}

function KnockTab({ onMap }: { onMap: () => void }) {
  const sel = useSelected();
  const e = useEntity(sel ?? "");
  return (
    <div className="panel-body k-scrollbar">
      {sel ? <><div className="who"><h2>{e.title}</h2></div><KnockOnList id={sel} onMap={onMap} /></> : <p className="k-prose" style={{ fontSize: 14 }}>Click a number, a part or a check to see everything that leans on it.</p>}
    </div>
  );
}

function ChecksTab() {
  const { manifest } = useDesign();
  if (!manifest) return null;
  const cs = sortChecks(counted(manifest)), r = release(manifest), broken = manifest.stages.filter((s) => !s.ok), gate = gateOf(manifest);
  const rest = [r.fails.length && `${r.fails.length} ${r.fails.length === 1 ? "fails" : "fail"}`, r.unknowns.length && `${r.unknowns.length} not known yet`, r.over.length && `${r.over.length} over ${r.over.length === 1 ? "its" : "their"} own limit`, r.warns.length && plural(r.warns.length, "other warning")].filter(Boolean).join(", ");
  return (
    <div className="panel-body k-scrollbar">
      <p className="k-prose" style={{ fontSize: 14 }}><b>{r.passed} of {plural(r.total, "check")} pass.</b> {rest && `${rest}. `}Checks that need you come first, then the tightest ones. A limit is never loosened to make a check pass.</p>
      {broken.length > 0 && <div>{broken.map((s) => <div className="chk" key={s.name}><span style={{ display: "flex", gap: 8 }}><StatusMark status="fail" bare /><b>Step “{s.name}” did not finish</b></span><span className="m">{s.error}</span></div>)}</div>}
      <div>{cs.map((c) => <CheckLine key={c.id} c={c} />)}</div>
      {gate && gate.status !== "pass" && <div><p className="k-note">The pipeline's own summary, which repeats the above and is not counted:</p><CheckLine c={gate} /></div>}
    </div>
  );
}

export function Panel({ onMap }: { onMap: () => void }) {
  const panel = useStore((s) => s.panel) ?? "talk";
  const show = (p: "talk" | "knock" | "checks") => useStore.setState({ panel: p });
  return (
    <aside className="panel" aria-label="Talk, knock-on effects and checks">
      <div className="panel-tabs" role="tablist">
        <button role="tab" aria-selected={panel === "talk"} onClick={() => show("talk")}>Talk</button>
        <button role="tab" aria-selected={panel === "knock"} onClick={() => show("knock")}>Knock-on</button>
        <button role="tab" aria-selected={panel === "checks"} onClick={() => show("checks")}>Checks</button>
        <button className="close" aria-label="Close the panel" onClick={() => select(undefined)}><svg viewBox="0 0 14 14" width="14" height="14" aria-hidden="true"><path d="M2 2l10 10M12 2 2 12" stroke="currentColor" strokeWidth="2.4" /></svg></button>
      </div>
      {panel === "talk" ? <TalkTab /> : panel === "knock" ? <KnockTab onMap={onMap} /> : <ChecksTab />}
    </aside>
  );
}
