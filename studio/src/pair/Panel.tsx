/** The right-hand panel: talk about the selected element, see its knock-on effects, or read every check. */
import { api } from "../data/api";
import { sortChecks, STATUS_LABEL, type Check } from "../data/types";
import { layerById } from "../data/layers";
import { plural, value, withUnit } from "../data/format";
import { act, loadLocks, useDesign, useMode, useStore, useThreads } from "../data/store";
import { go } from "../data/route";
import { ConfidenceMark, EntityLink, marginText, StatusMark } from "./bits";
import { select, useEntity, useSelected } from "./entity";
import { KnockOnList } from "./KnockOn";
import { NewThread, ThreadView } from "./Threads";

export function CheckLine({ c, link = true }: { c: Check; link?: boolean }) {
  return (
    <div className="chk">
      <span style={{ display: "flex", gap: 8, alignItems: "start" }}><StatusMark status={c.status} bare />{link ? <EntityLink id={c.id}>{c.title}</EntityLink> : <b>{c.title}</b>}</span>
      <span className="v"><b>{withUnit(c.value, c.unit)}</b>{c.limit != null && c.sense !== "info" && <><br /><span className="k-note">{c.sense === "max" ? "at most" : "at least"} {withUnit(c.limit, c.unit)}</span></>}</span>
      <span className="m">{c.margin != null && <>{marginText(c.margin, c.sense)}. </>}{c.method} <ConfidenceMark confidence={c.confidence} /></span>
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

/** Name, value, confidence, checks: the head of the panel for any element. */
export function Inspector({ id }: { id: string }) {
  const e = useEntity(id);
  const c = e.check;
  const v = c ? c.value : e.entity?.value;
  const isWord = typeof v === "string";
  const L = e.layer ? layerById(e.layer) : null;
  return (
    <div className="who">
      <div className="who-top"><h2>{e.title}</h2></div>
      {v != null && <p className={`who-val ${isWord ? "word" : ""}`}>{withUnit(v, c?.unit ?? e.entity?.unit)}</p>}
      {c && <p style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}><StatusMark status={c.status} label={`${STATUS_LABEL[c.status]}${c.margin != null ? `, ${marginText(c.margin, c.sense)}` : ""}`} /></p>}
      {(c?.method || e.entity?.note) && <p className="k-prose" style={{ fontSize: 14 }}>{c?.method || e.entity?.note}</p>}
      <dl>
        {(c?.confidence ?? e.entity?.confidence) && <><dt>How sure</dt><dd><ConfidenceMark confidence={c?.confidence ?? e.entity?.confidence} /></dd></>}
        {c?.limit != null && <><dt>Limit</dt><dd>{c.sense === "min" ? "at least " : "at most "}{withUnit(c.limit, c.unit)}</dd></>}
        {e.entity?.source && <><dt>Source</dt><dd>{/^https?:/.test(e.entity.source) ? <a className="k-link" href={e.entity.source} target="_blank" rel="noreferrer noopener">{e.entity.source.replace(/^https?:\/\//, "")}</a> : value(e.entity.source)}</dd></>}
        {L && <><dt>Belongs to</dt><dd><button className="k-link" onClick={() => go({ view: L.id })}>{L.word}</button></dd></>}
        <dt>Id</dt><dd className="k-id">{id}</dd>
      </dl>
      <LockLine id={id} />
      {!c && e.checks.length > 0 && <div>{sortChecks(e.checks).map((x) => <CheckLine key={x.id} c={x} />)}</div>}
      {c && c.entities.length > 0 && <p className="k-note">About {c.entities.map((x, i) => <span key={x}>{i > 0 && ", "}<EntityLink id={x} /></span>)}</p>}
    </div>
  );
}

function TalkTab() {
  const sel = useSelected();
  const anchor = useStore((s) => s.anchor);
  const all = useThreads();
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
  const mine = all.filter((t) => t.entity === sel).sort((a, b) => Number(a.status === "resolved") - Number(b.status === "resolved"));
  return (
    <div className="panel-body k-scrollbar" key={sel}>
      <Inspector id={sel} />
      {mine.map((t) => <ThreadView key={t.id} thread={t} />)}
      <NewThread entity={sel} anchor={anchor} />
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
  const cs = sortChecks(manifest.checks);
  const ok = cs.filter((c) => c.status === "pass").length;
  const broken = manifest.stages.filter((s) => !s.ok);
  return (
    <div className="panel-body k-scrollbar">
      <p className="k-prose" style={{ fontSize: 14 }}>{ok} of {plural(cs.length, "check")} pass. The tightest come first. A limit is never loosened to make a check pass.</p>
      {broken.length > 0 && <div>{broken.map((s) => <div className="chk" key={s.name}><span style={{ display: "flex", gap: 8 }}><StatusMark status="fail" bare /><b>Step “{s.name}” did not finish</b></span><span className="m">{s.error}</span></div>)}</div>}
      <div>{cs.map((c) => <CheckLine key={c.id} c={c} />)}</div>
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
