/** Which tool said what: its version, what went in, what came out, what it warned about, the files it left, and the checks that rest on it. */
import { useCallback, useMemo, useState } from "react";
import { Box3, Vector3 } from "three";
import { Commentable, duration, EntityLink, entityIndex, fileUrl, go, JointStage, num, plural, sortChecks, StatusMark, unitText, value, type Check, type JointScene, type Manifest, type ToolRun } from "../../kit";
import { groupsOf, named, restsOn, useHere, useRuns } from "../_open/data";
import { Files } from "../_open/Files";
import "./ev.css";

export default function View() {
  const { manifest: m, group, key, checks } = useHere(), { data, error, loading } = useRuns(), [stage, setStage] = useState<string | null>(null);
  const [mine, rest] = useMemo(() => { const a: ToolRun[] = [], b: ToolRun[] = []; for (const r of data ?? []) (!key || (m && groupsOf(m, r).has(key)) ? a : b).push(r); return [a, b]; }, [data, m, key]);
  if (!m) return null;
  if (!data) return <div className="page"><p className="k-note">{loading ? "Loading…" : error}</p></div>;
  const held = checks.filter((c) => data.some((r) => restsOn(m, r).includes(c))).length, card = (r: ToolRun) => <Run key={r.id} r={r} m={m} stage={stage} open={setStage} />;
  return (
    <div className="page ev">
      {!data.length ? <div className="k-empty"><b>No engineering tool has run for this design.</b><p className="k-prose">Every check rests on formulas in the design program. The program calls a tool in its full part, with <code>d.tools</code>.</p><button className="k-btn small" onClick={() => go({ view: "program" })}>Read the program</button></div> : <>
        {checks.length > 0 && <p className="k-lead">{held ? <><b className="k-num">{held} of {plural(checks.length, "check")}</b> here {held === 1 ? "rests" : "rest"} on a run of an engineering tool. </> : <>No check here rests on an engineering tool. </>}{held < checks.length && <>{held ? "The others are" : "They are all"} worked out with formulas in <button className="k-link" onClick={() => go({ view: "program" })}>the design program</button>.</>}</p>}
        {mine.length > 0 && <section className="k-section"><header><h2 className="k-h2">{mine.length === 1 ? "One tool was asked" : `Tools were asked ${mine.length} times`}</h2></header><div className="ev-runs">{mine.map(card)}</div></section>}
        {rest.length > 0 && (mine.length ? <details className="op-rest"><summary>Other runs of this design <span className="k-note">{rest.length}</span></summary><div className="ev-runs">{rest.map(card)}</div></details>
          : <section className="k-section"><header><h2 className="k-h2">Runs for the rest of the design</h2>{group && <span className="k-note">None of them names something of {group.title}.</span>}</header><div className="ev-runs">{rest.map(card)}</div></section>)}
      </>}
    </div>
  );
}

const PICTURE = /\.(png|jpe?g|webp|gif|svg)$/i, MODEL = /\.glb$/i;
function Run({ r, m, stage, open }: { r: ToolRun; m: Manifest; stage: string | null; open: (f: string | null) => void }) {
  const on = sortChecks(restsOn(m, r)), files = Object.entries(r.files), pics = files.filter(([, f]) => PICTURE.test(f)), models = files.filter(([, f]) => MODEL.test(f)), by = entityIndex(m), about = r.entities.filter((id) => !on.some((c: Check) => c.id === id) && by.byId.has(id));
  return (
    <article className="ev-run">
      <Commentable entity={r.id} className="ev-head"><h3 className="ev-title">{r.title || r.tool}</h3><p className="k-note">{[r.engine || r.tool, r.cached ? "taken from an earlier build" : r.seconds ? `took ${duration(r.seconds)}` : ""].filter(Boolean).join(", ")}</p></Commentable>
      {r.warnings.map((w, i) => <p key={i} className="op-mind"><StatusMark status="warn" bare /><span>{w.charAt(0).toUpperCase() + w.slice(1)}</span></p>)}
      <div className="ev-body" data-pics={pics.length > 0 || models.length > 0 || undefined}>
        {(pics.length > 0 || models.length > 0) && <div className="ev-pics">
          {pics.map(([name, f]) => <figure key={f}><a href={fileUrl(m, f)} target="_blank" rel="noreferrer"><img src={fileUrl(m, f)} alt={`${name}, from ${r.title || r.tool}`} loading="lazy" /></a><figcaption className="k-note">{caption(name)}</figcaption></figure>)}
          {models.map(([name, f]) => <figure key={f}>{stage === f ? <><div className="ev-stage"><Model file={f} /></div><figcaption className="k-note">{caption(name)}. <button className="k-link" onClick={() => open(null)}>Close it</button></figcaption></> : <button className="k-btn ev-3d" onClick={() => open(f)}>See {caption(name).toLowerCase()} in 3D</button>}</figure>)}
        </div>}
        <div className="ev-facts">
          {(on.length > 0 || about.length > 0) && <section><h4 className="k-h3">What rests on it</h4><ul className="ev-on">{on.map((c) => <li key={c.id}><StatusMark status={c.status} bare /><EntityLink id={c.id} /></li>)}{about.map((id) => <li key={id}><i /><EntityLink id={id} /></li>)}</ul></section>}
          {!on.length && <p className="k-note">No check names this run as its evidence.</p>}
          <section><h4 className="k-h3">What came out</h4><Tree of={r.outputs} empty="The tool wrote down no numbers." /></section>
          <section><h4 className="k-h3">What went in</h4><Tree of={r.inputs} empty="Nothing was written down." /></section>
          {files.length > 0 && <section><h4 className="k-h3">Files</h4><Files m={m} files={files} /></section>}
        </div>
      </div>
    </article>
  );
}
const caption = (f: string) => { const s = f.split("/").pop()!.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " "); return s.charAt(0).toUpperCase() + s.slice(1); };

/** A model that a tool left behind, by itself: the parts of the design step aside. */
function Model({ file }: { file: string }) {
  const extra = useMemo(() => [{ file }], [file]);
  const loaded = useCallback((s: JointScene) => {
    const its = new Set([...s.nodes.values()].filter((n) => n.model === file).map((n) => n.id)); if (!its.size) return;
    s.setVisible((id) => its.has(id));
    const b = new Box3(); for (const n of s.nodes.values()) if (its.has(n.id)) b.union(n.box);
    const c = b.getCenter(new Vector3()); s.closeUp([c.x, c.y, c.z], Math.max(5, (b.getSize(new Vector3()).length() / 2) * 1.05), [0.6, -0.9, 0.55]);
  }, [file]);
  return <JointStage explode={0} extra={extra} controls={["zoom"]} onLoaded={loaded} tones={none} label="What the tool worked out, in 3D" />;
}
const none = () => "none" as const;

type Any = unknown;
const flat = (v: Any) => v == null || typeof v !== "object" || (Array.isArray(v) && v.length <= 6 && v.every((x) => x == null || typeof x !== "object"));
const say = (k: string, v: Any) => { const { unit } = named(k), s = v == null ? "none" : Array.isArray(v) ? v.map(value).join(", ") : value(v); return unit && v != null && typeof v !== "string" && typeof v !== "boolean" ? `${s} ${unitText(unit)}`.replace(/ ([°%])$/, "$1") : s; };
/** Whatever a tool was given or gave back. Plain values are rows; things inside things stand indented, and long lists fold away. */
function Tree({ of, empty, depth = 0 }: { of: Record<string, Any>; empty?: string; depth?: number }) {
  const rows = Object.entries(of), [all, setAll] = useState(false), cut = all || rows.length <= 12 ? rows : rows.slice(0, 10);
  if (!rows.length) return empty ? <p className="k-note">{empty}</p> : null;
  return (
    <><dl className="ev-tree">{cut.map(([k, v]) => { const { label } = Array.isArray(of) ? { label: String(Number(k) + 1) } : named(k); return flat(v) ? <div key={k}><dt>{label}</dt><dd>{say(k, v)}</dd></div>
      : small(v) ? <div key={k}><dt>{label}</dt><dd>{Object.entries(v as object).map(([a, b]) => `${named(a).label.toLowerCase()} ${say(a, b)}`).join(", ")}</dd></div>
      : <div key={k} className="deep">{depth < 3 ? <details open={depth === 0 && size(v) <= 8}><summary>{label} <span className="k-note">{Array.isArray(v) ? plural(v.length, "entry", "entries") : plural(Object.keys(v as object).length, "entry", "entries")}</span></summary><Tree of={v as Record<string, Any>} depth={depth + 1} /></details> : <><dt>{label}</dt><dd className="k-id">{JSON.stringify(v).slice(0, 300)}</dd></>}</div>; })}</dl>
      {cut.length < rows.length && <button className="k-link k-note" onClick={() => setAll(true)}>{num(rows.length - cut.length)} more</button>}</>
  );
}
const small = (v: Any) => { const e = Object.values(v as object); return !Array.isArray(v) && e.length > 0 && e.length <= 4 && e.every((x) => x == null || typeof x !== "object"); };
const size = (v: Any): number => (v == null || typeof v !== "object" ? 1 : Object.values(v).reduce<number>((a, x) => a + size(x), 0));
