/** The steps, one at a time, with the parts of each one lit in the model. Bench mode shows one thought at a time, for a phone that leans against the vice. */
import { useCallback, useEffect, useMemo, useState } from "react";
import { Box3, Vector3 } from "three";
import { Bench, Commentable, EntityLink, entityIndex, hasFile, hours, JointStage, num, plural, StatusMark, thoughts, type BenchPage, type JointScene, type Manifest } from "../../kit";
import type { Step, Steps } from "./types";

interface Progress { done: string[]; at: number }
function useProgress(key: string): [Progress, (f: (p: Progress) => Progress) => void] {
  const read = (): Progress => { try { const p = JSON.parse(localStorage.getItem(key) || "null"); if (p && Array.isArray(p.done)) return p; } catch { /* no storage */ } return { done: [], at: 0 }; };
  const [p, set] = useState<Progress>(read);
  useEffect(() => { set(read()); }, [key]);
  return [p, useCallback((f: (p: Progress) => Progress) => set((prev) => { const n = f(prev); try { localStorage.setItem(key, JSON.stringify(n)); } catch { /* stays on screen only */ } return n; }), [key])];
}

/** One step cut into pages for the bench: its name, what you need, the warnings, then one action at a time. */
function pages(s: Step, need: string[]): BenchPage[] {
  const out: BenchPage[] = [{ key: `${s.id}t`, say: s.minutes ? plural(s.minutes, "minute") : "Next", text: s.title }];
  const list = (say: string, xs: string[]) => { for (let i = 0, k = 0; i < xs.length; k++) { let t = xs[i++]; while (i < xs.length && t.length + xs[i].length < 78) t += `, ${xs[i++]}`; out.push({ key: `${s.id}${say}${k}`, say, text: t }); } };
  list("Take these", need); list("Tools", s.tools);
  s.warnings.forEach((w, i) => thoughts(w).forEach((t, k) => out.push({ key: `${s.id}w${i}.${k}`, say: "Careful", text: t, tone: "warn" })));
  s.instructions.forEach((l, i) => thoughts(l).forEach((t, k, all) => out.push({ key: `${s.id}i${i}.${k}`, say: `Do ${i + 1} of ${s.instructions.length}${all.length > 1 ? `, part ${k + 1}` : ""}`, text: t })));
  if (s.check) thoughts(s.check).forEach((t, k) => out.push({ key: `${s.id}c${k}`, say: "It is right when", text: t }));
  return out;
}

/** The model at one step: everything that is on by now, and the parts of this step lit. */
function StepStage({ s, m, bare }: { s: Step; m: Manifest; bare?: boolean }) {
  const [scene, setScene] = useState<JointScene | null>(null), known = useMemo(() => new Set(m.parts.map((p) => p.id)), [m]);
  const shown = useMemo(() => new Set(s.parts_shown), [s]), lit = useMemo(() => new Set(s.parts_highlighted), [s]), focus = useMemo(() => [...lit].filter((x) => known.has(x)), [lit, known]);
  const tones = useMemo(() => (id: string) => (lit.has(id) ? ("hover" as const) : ("none" as const)), [lit]), loaded = useCallback((x: JointScene) => { setScene(x); return () => setScene(null); }, []);
  useEffect(() => {
    if (!scene) return;
    // a step that names no part shows the whole thing; so does one whose parts have no shape
    const some = [...scene.nodes.keys()].some((id) => shown.has(id)), on = (id: string) => !some || shown.has(id);
    scene.setVisible(on); scene.setExplode(some ? s.explode.explode_amount : 0, true);
    const az = (s.explode.azimuth_deg * Math.PI) / 180, el = (s.explode.elevation_deg * Math.PI) / 180, b = new Box3(); for (const n of scene.nodes.values()) if (on(n.id)) b.union(n.box);
    if (b.isEmpty()) return scene.closeUp(null);
    const c = b.getCenter(new Vector3()), r = b.getSize(new Vector3()).length() / 2;
    scene.closeUp([c.x, c.y, c.z], Math.max(8, r * 1.08), [Math.sin(az) * Math.cos(el), -Math.cos(az) * Math.cos(el), Math.sin(el)]);
  }, [scene, s, shown]);
  return <JointStage explode={0} focus={focus.length ? focus : null} tones={tones} extra={NONE} controls={bare ? [] : ["explode", "zoom"]} label={`The model at step ${s.n}`} onLoaded={loaded} padding={bare ? [0.02, 0.02] : undefined} />;
}
const NONE: never[] = [];

export function Assemble({ guide, m }: { guide: Steps; m: Manifest }) {
  const [prog, upd] = useProgress(`kn.guide.${m.design}.${m.variant}`), steps = guide.steps, total = steps.length, done = useMemo(() => new Set(prog.done), [prog]), first = Math.max(0, steps.findIndex((s) => !done.has(s.id)));
  const [i, setI] = useState(() => Math.min(prog.at || first, total - 1)), [bench, setBench] = useState(false), [leaf, setLeaf] = useState(0), drawn = hasFile(m, "assembly.glb"), [show, setShow] = useState(true);
  const k = Math.min(i, total - 1), s = steps[k], last = k === total - 1, by = entityIndex(m).byId, part = useMemo(() => new Map(m.parts.map((p) => [p.id, p])), [m]);
  const to = useCallback((x: number) => { const n = Math.max(0, Math.min(total - 1, x)); setI(n); setLeaf(0); upd((p) => ({ ...p, at: n })); }, [total, upd]);
  const finish = () => { upd((p) => ({ ...p, done: p.done.includes(s.id) ? p.done : [...p.done, s.id] })); if (!last) to(k + 1); };
  const count = (st: Step, id: string) => st.fasteners.find((f) => f.id === id)?.qty ?? part.get(id)?.qty ?? 1, title = (id: string) => part.get(id)?.name ?? by.get(id)?.title ?? id;
  const need = (st: Step) => st.parts_highlighted.map((id) => `${count(st, id) > 1 ? `${num(count(st, id))} × ` : ""}${title(id)}`);
  const leaves = useMemo(() => pages(s, need(s)), [s]), L = leaves[Math.min(leaf, leaves.length - 1)], end = leaf >= leaves.length - 1;
  const next = () => { if (!end) setLeaf(leaf + 1); else { finish(); if (last) setBench(false); } }, back = () => { if (leaf > 0) setLeaf(leaf - 1); else if (k > 0) { to(k - 1); setLeaf(pages(steps[k - 1], need(steps[k - 1])).length - 1); } };
  const nDone = steps.filter((x) => done.has(x.id)).length, left = steps.filter((x) => !done.has(x.id)).reduce((a, x) => a + x.minutes, 0), on = drawn && show;
  return (
    <div className="mk-asm">
      {guide.notice && <p className="op-mind"><StatusMark status="warn" bare /><span>{guide.notice}</span></p>}
      <ol className="mk-line" aria-label="All steps, as wide as they are long">{steps.map((x, n) => <li key={x.id} style={{ flexGrow: Math.max(1, x.minutes) }}><button data-done={done.has(x.id) || undefined} aria-current={n === k ? "step" : undefined} aria-label={`Step ${x.n}: ${x.title}${x.minutes ? `, ${plural(x.minutes, "minute")}` : ""}${done.has(x.id) ? ", done" : ""}`} title={`${x.n}. ${x.title}`} onClick={() => to(n)}><span>{x.n}</span></button></li>)}</ol>
      <div className="mk-atop"><span className="mk-count"><b>Step {s.n}</b> of {total}</span><span className="k-note">{nDone === total ? "Every step is done" : left > 0 ? `${nDone ? `${nDone} done, about ` : "About "}${hours(left * 60)} to go` : nDone ? `${nDone} done` : ""}</span>
        <span className="mk-abtn">{drawn && <button className="k-btn small" onClick={() => setShow(!show)}>{show ? "Hide 3D" : "Show 3D"}</button>}<button className="k-btn small solid" onClick={() => { setLeaf(0); setBench(true); }}>Bench mode</button></span></div>
      <div className="mk-abody" data-3d={on || undefined}>
        {on && <div className="mk-3d">{!bench && <StepStage s={s} m={m} />}</div>}
        <Commentable entity={s.id} className="mk-step">
          <header><h3 className="mk-stitle">{s.title}</h3>{s.minutes > 0 && <p className="k-note">{plural(s.minutes, "minute")}</p>}</header>
          {(s.parts_highlighted.length > 0 || s.tools.length > 0) && <dl className="mk-need">{s.parts_highlighted.length > 0 && <div><dt>Parts</dt><dd>{s.parts_highlighted.map((id, n) => <span key={id}>{n > 0 && ", "}{count(s, id) > 1 && `${num(count(s, id))} × `}<EntityLink id={id}>{title(id)}</EntityLink></span>)}</dd></div>}{s.tools.length > 0 && <div><dt>Tools</dt><dd>{s.tools.join(", ")}</dd></div>}</dl>}
          {s.warnings.map((w, n) => <p key={n} className="op-mind"><StatusMark status="warn" bare /><span>{w}</span></p>)}
          <ol className="mk-do">{s.instructions.map((t, n) => <li key={n}>{t}</li>)}</ol>
          {s.check && <p className="mk-right"><b>It is right when</b> {s.check.replace(/^[A-Z](?=[a-z ])/, (x) => x.toLowerCase())}</p>}
        </Commentable>
      </div>
      <div className="mk-nav"><button className="k-btn" onClick={() => to(k - 1)} disabled={k === 0}>Back</button>
        {done.has(s.id) ? <button className="k-btn" onClick={() => upd((p) => ({ ...p, done: p.done.filter((x) => x !== s.id) }))}>Done. Press to undo</button> : <button className="k-btn solid" onClick={finish}>{last ? "Done, that was the last" : "Done, next step"}</button>}
        <button className="k-btn" onClick={() => to(k + 1)} disabled={last}>Skip</button></div>
      <details className="mk-all"><summary>All {plural(total, "step")}{guide.minutes_total > 0 && `, ${hours(guide.minutes_total * 60)}`}</summary><ol>{steps.map((x, n) => <li key={x.id}><button aria-current={n === k || undefined} onClick={() => to(n)}><b>{x.n}</b><span>{x.title}</span><span className="k-num k-note">{x.minutes ? `${num(x.minutes)} min` : ""}</span>{done.has(x.id) ? <StatusMark status="pass" bare /> : <i />}</button></li>)}</ol>
        <button className="k-btn small" disabled={!nDone} onClick={() => { upd(() => ({ done: [], at: 0 })); to(0); }}>Start again</button><span className="k-note"> Your progress stays in this browser.</span></details>
      {guide.tools.length > 0 && <p className="mk-tools"><b>Tools for all of it:</b> {guide.tools.join(", ")}.</p>}
      {bench && <Bench where={`Step ${s.n} of ${total}`} title={s.title} page={L} done={(k + leaf / leaves.length) / total} onNext={next} onBack={back} onClose={() => setBench(false)} canBack={k > 0 || leaf > 0} next={end ? (last ? "Done, that was the last" : "Done, next step") : "Next"}>{drawn ? <StepStage s={s} m={m} bare /> : undefined}</Bench>}
    </div>
  );
}
