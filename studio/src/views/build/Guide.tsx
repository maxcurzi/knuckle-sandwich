/** The assembly guide: one step at a time, driving the 3D model. Bench mode shows one thought at a time, for a phone that leans against the vice. */
import { useCallback, useEffect, useMemo, useState } from "react";
import { Box3, Vector3 } from "three";
import { Bench, Commentable, go, JointStage, num, plainly, plural, StatusMark, thoughts, useArtifact, useDesign, type BenchPage, type JointScene, type Part } from "../../kit";
import type { Guide as GuideDoc, GuideStep } from "./types";

interface Progress { done: string[]; at: number }
function useProgress(key: string): [Progress, (f: (p: Progress) => Progress) => void] {
  const read = (): Progress => { try { const p = JSON.parse(localStorage.getItem(key) || "null"); if (p && Array.isArray(p.done)) return p; } catch { /* no storage */ } return { done: [], at: 0 }; };
  const [p, set] = useState<Progress>(read);
  useEffect(() => { set(read()); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [key]);
  const upd = useCallback((f: (p: Progress) => Progress) => set((prev) => { const n = f(prev); try { localStorage.setItem(key, JSON.stringify(n)); } catch { /* progress stays on screen only */ } return n; }), [key]);
  return [p, upd];
}

/** Every sentence of the guide in the studio's words. Ids stay as they are. */
const inWords = (g: GuideDoc): GuideDoc => ({ ...g, notice: g.notice && plainly(g.notice), steps: g.steps.map((s) => ({ ...s, title: plainly(s.title), instructions: s.instructions.map(plainly), warnings: s.warnings.map(plainly), measure: s.measure.map(plainly), check: plainly(s.check ?? "") })), bench_tests: g.bench_tests.map((t) => ({ ...t, title: plainly(t.title), how: t.how.map(plainly), expected: plainly(t.expected), pass_if: plainly(t.pass_if) })) });
const NEED = /^you need:\s*/i, COUNT = /^\d+(\.\d+)? x /;
/** What has to lie on the bench before you start: the guide's own list, or tools and screws. */
const partsOf = (st: GuideStep) => (st.instructions.find((t) => NEED.test(t))?.replace(NEED, "").replace(/\.$/, "") ?? "").split(/;\s*/).filter(Boolean);
const toolsOf = (st: GuideStep) => { const seen = new Set<string>(); return st.tools.filter((t) => { const k = t.toLowerCase(); if (seen.has(k)) return false; seen.add(k); return true; }); };
const linesOf = (st: GuideStep) => st.instructions.filter((t) => !NEED.test(t));

const whereOf = (st: GuideStep, bench: string, joint: string) => (st.phase === "prepare" ? "" : st.workspace === "bench" ? bench : joint);

type Leaf = BenchPage;
function pages(st: GuideStep): Leaf[] {
  const out: Leaf[] = [{ key: `${st.id}t`, say: `${plural(st.minutes, "minute")}${whereOf(st, ", on the bench", ", on the joint")}`, text: st.title }], parts = partsOf(st), tools = toolsOf(st);
  const list = (say: string, xs: string[]) => { for (let i = 0, k = 0; i < xs.length; k++) { let t = xs[i++]; while (i < xs.length && t.length + xs[i].length < 78) t += `, ${xs[i++]}`; out.push({ key: `${st.id}${say}${k}`, say, text: t }); } };
  list("Parts for this step", parts); list("Tools", tools);
  st.warnings.forEach((w, i) => thoughts(w).forEach((t, k) => out.push({ key: `${st.id}w${i}.${k}`, say: "Careful", text: t, tone: "warn" })));
  // a list to tick off reads better a few at a time
  const lines = linesOf(st).reduce<string[]>((a, t) => { const last = a.at(-1); if (last && COUNT.test(last) && COUNT.test(t) && last.length + t.length < 96) a[a.length - 1] = `${last}, ${t}`; else a.push(t); return a; }, []);
  lines.forEach((l, i) => thoughts(l).forEach((t, k, all) => out.push({ key: `${st.id}i${i}.${k}`, say: `Do ${i + 1} of ${lines.length}${all.length > 1 ? `, part ${k + 1}` : ""}`, text: t })));
  list("Measure and write down", st.measure);
  if (st.check) thoughts(st.check).forEach((t, k) => out.push({ key: `${st.id}c${k}`, say: "It is right when", text: t }));
  return out;
}

/** The model at one step: everything installed so far, this step's parts lit. The guide says from which side and how far apart; how close follows from the size of the parts in hand. */
function StepStage({ st, bare }: { st: GuideStep; bare?: boolean }) {
  const [scene, setScene] = useState<JointScene | null>(null), asm = useArtifact<{ parts: Part[] }>("assembly.json").data;
  const known = useMemo(() => new Set((asm?.parts ?? []).map((p) => p.id)), [asm]);
  const shown = useMemo(() => new Set([...st.parts_shown, ...st.wires_shown]), [st]), lit = useMemo(() => new Set([...st.parts_highlighted, ...st.wires_highlighted]), [st]);
  const focus = useMemo(() => [...lit].filter((x) => known.has(x) || x.startsWith("wire:")), [lit, known]), tones = useMemo(() => (id: string) => (lit.has(id) ? ("hover" as const) : ("none" as const)), [lit]);
  const loaded = useCallback((s: JointScene) => { setScene(s); return () => setScene(null); }, []);
  useEffect(() => {
    if (!scene) return;
    const all = !st.parts_shown.length && !lit.size, on = (id: string) => (all ? !id.startsWith("wire:") : shown.has(id) || lit.has(id)), c = st.explode, amount = all ? 0 : c.explode_amount;
    scene.setVisible(on); scene.setExplode(amount, true);
    const az = (c.azimuth_deg * Math.PI) / 180, el = (c.elevation_deg * Math.PI) / 180, from = [Math.sin(az) * Math.cos(el), -Math.cos(az) * Math.cos(el), Math.sin(el)] as [number, number, number];
    const box = (ids: (id: string) => boolean) => { const b = new Box3(); for (const n of scene.nodes.values()) if (ids(n.id)) b.union(n.box.clone().translate(n.explode.clone().multiplyScalar(amount))); return b; };
    let b = box((id) => lit.has(id)); if (b.isEmpty()) b = box(on); if (b.isEmpty()) return scene.closeUp(null);
    const m = b.getCenter(new Vector3()), r = b.getSize(new Vector3()).length() / 2;
    scene.closeUp([m.x, m.y, m.z], Math.max(26, r * 1.12), from);
  }, [scene, st, shown, lit]);
  return <JointStage explode={0} focus={focus.length ? focus : null} tones={tones} controls={bare ? [] : ["zoom"]} label={`The model at step ${st.n}`} onLoaded={loaded} padding={[0.02, bare ? 0.02 : 0.1]} extra={WIRES} />;
}
const WIRES = [{ file: "wires.glb", follow: "part:carrier" }];

export function Guide({ guide: raw }: { guide: GuideDoc }) {
  // file names become the place on this page where the thing is
  const guide = useMemo(() => inWords(raw), [raw]);
  const { design, variantId } = useDesign();
  const [prog, upd] = useProgress(`kn.guide.${design}.${variantId}`);
  const steps = guide.steps, total = steps.length, done = useMemo(() => new Set(prog.done), [prog]), first = Math.max(0, steps.findIndex((s) => !done.has(s.id)));
  const [i, setI] = useState(() => Math.min(prog.at || first, total - 1)), [bench, setBench] = useState(false), [leaf, setLeaf] = useState(0), [show3d, setShow3d] = useState(true);
  const st = steps[Math.min(i, total - 1)], last = i === total - 1;
  const to = useCallback((k: number) => { const n = Math.max(0, Math.min(total - 1, k)); setI(n); setLeaf(0); upd((p) => ({ ...p, at: n })); }, [total, upd]);
  const finish = () => { upd((p) => ({ ...p, done: p.done.includes(st.id) ? p.done : [...p.done, st.id] })); if (!last) to(i + 1); };
  const undo = () => upd((p) => ({ ...p, done: p.done.filter((x) => x !== st.id) }));
  useEffect(() => {
    if (bench) return;
    const f = (e: KeyboardEvent) => { if ((e.target as HTMLElement)?.closest("input,textarea,select,[role=tab]")) return; if (e.key === "ArrowRight") to(i + 1); else if (e.key === "ArrowLeft") to(i - 1); };
    window.addEventListener("keydown", f); return () => window.removeEventListener("keydown", f);
  }, [to, i, bench]);

  const leaves = useMemo(() => pages(st), [st]), L = leaves[Math.min(leaf, leaves.length - 1)], end = leaf >= leaves.length - 1;
  const next = () => { if (!end) setLeaf(leaf + 1); else { finish(); if (last) setBench(false); } };
  const back = () => { if (leaf > 0) setLeaf(leaf - 1); else if (i > 0) { to(i - 1); setLeaf(pages(steps[i - 1]).length - 1); } };

  const nDone = steps.filter((s) => done.has(s.id)).length, left = steps.filter((s) => !done.has(s.id)).reduce((a, s) => a + s.minutes, 0);
  const runs = useMemo(() => { const out: { phase: string; steps: { s: GuideStep; k: number }[]; min: number }[] = []; steps.forEach((s, k) => { const l = out.at(-1); if (l && l.phase === s.phase) { l.steps.push({ s, k }); l.min += s.minutes; } else out.push({ phase: s.phase, steps: [{ s, k }], min: s.minutes }); }); return out; }, [steps]);
  const parts = partsOf(st), tools = toolsOf(st);
  return (
    <div className="bu-guide">
      {guide.notice && <p className="bu-real"><StatusMark status="warn" bare /><span>{guide.notice}</span></p>}
      {/* the whole job on one line: a block is a step, its width the time it takes */}
      <div className="bu-line" role="group" aria-label="All steps, as wide as they are long">{runs.map((r, n) => (
        <div key={n} className="bu-run" style={{ flexGrow: r.min }}><span>{r.phase}</span><div>{r.steps.map(({ s, k }) => <button key={s.id} style={{ flexGrow: s.minutes }} data-done={done.has(s.id) || undefined} aria-current={k === i ? "step" : undefined} aria-label={`Step ${s.n}: ${s.title}, ${s.minutes} min${done.has(s.id) ? ", done" : ""}`} title={`${s.n}. ${s.title}, ${s.minutes} min`} onClick={() => to(k)} />)}</div></div>))}</div>
      <div className="bu-gtop">
        <span className="bu-gcount"><b>Step {st.n}</b> of {total}</span><span className="k-note">{nDone === total ? "Every step is done" : `${nDone ? `${nDone} done, about ` : "About "}${num(left / 60)} hours to go`}</span>
        <button className="k-btn small" onClick={() => setShow3d((v) => !v)}>{show3d ? "Hide 3D" : "Show 3D"}</button>
        <button className="k-btn small solid" onClick={() => { setLeaf(0); setBench(true); }}>Bench mode</button>
      </div>
      <div className="bu-gbody" data-3d={show3d || undefined}>
        {show3d && <div className="bu-g3d">{!bench && <StepStage st={st} />}</div>}
        <Commentable entity={st.id} className="bu-gstep" as="div">
          <header><h3 className="bu-gtitle">{st.title}</h3><p className="k-note">{plural(st.minutes, "minute")}.{whereOf(st, " The carrier lies on the bench, outside the joint.", " Work on the joint.")}</p></header>
          {(parts.length > 0 || tools.length > 0) && <dl className="bu-need">{parts.length > 0 && <div><dt>Parts</dt><dd>{parts.join(", ")}</dd></div>}{tools.length > 0 && <div><dt>Tools</dt><dd>{tools.join(", ")}</dd></div>}</dl>}
          {st.warnings.filter((w) => w !== guide.notice).map((w, k) => <p key={k} className="bu-mind"><StatusMark status="warn" bare /><span>{w}</span></p>)}
          <ol className="bu-instr">{linesOf(st).map((t, k) => <li key={k}>{t}</li>)}</ol>
          {st.measure.length > 0 && <p><b>Measure:</b> {st.measure.join("; ")}.</p>}
          {st.check && <p className="bu-right"><b>It is right when</b> {st.check.charAt(0).toLowerCase() + st.check.slice(1)}</p>}
          {st.phase === "wiring" && <button className="k-btn small" onClick={() => go({ view: "electronics", at: "fit" })}>Fit these wires one by one</button>}
        </Commentable>
      </div>
      <div className="bu-gnav">
        <button className="k-btn" onClick={() => to(i - 1)} disabled={i === 0}>Back</button>
        {done.has(st.id) ? <button className="k-btn" onClick={undo}>Done. Press to undo</button> : <button className="k-btn solid" onClick={finish}>{last ? "Done, that was the last" : "Done, next step"}</button>}
        <button className="k-btn" onClick={() => to(i + 1)} disabled={last}>Skip</button>
      </div>
      <details><summary>All {total} steps, {num(guide.minutes_total / 60)} hours</summary><ol className="bu-all">{steps.map((s, k) => <li key={s.id}><button aria-current={k === i || undefined} onClick={() => to(k)}><b>{s.n}</b><span>{s.title}</span><span className="k-num k-note">{s.minutes} min</span>{done.has(s.id) ? <StatusMark status="pass" bare /> : <i />}</button></li>)}</ol>
        <button className="k-btn small" disabled={nDone === 0} onClick={() => { upd(() => ({ done: [], at: 0 })); to(0); }}>Start again</button><span className="k-note"> Your progress stays in this browser.</span></details>
      <details><summary>Tools for the whole build</summary><p className="k-prose">{guide.tools.join(", ")}.</p><p className="k-note">{guide.solder_rule}</p></details>
      {guide.issues.length > 0 && <details open><summary>Problems the guide found in itself ({guide.issues.length})</summary><ul className="bu-list">{guide.issues.map((x, k) => <li key={k}>{x}</li>)}</ul></details>}
      {bench && <Bench where={`Step ${st.n} of ${total}`} title={st.title} page={L} done={(i + leaf / leaves.length) / total} onNext={next} onBack={back} onClose={() => setBench(false)} canBack={i > 0 || leaf > 0} next={end ? (last ? "Done, that was the last" : "Done, next step") : "Next"}><StepStage st={st} bare /></Bench>}
    </div>
  );
}

export function BenchTests({ guide: raw }: { guide: GuideDoc }) {
  const guide = useMemo(() => inWords(raw), [raw]);
  return (
    <ul className="bu-tests">{guide.bench_tests.map((t) => (
      <Commentable as="li" key={t.id} entity={t.verifies[0] ?? "file:guide.json"}>
        <h3 className="k-h3">{t.title} <span className="k-note">{t.minutes} min</span></h3><p className="k-note">Needs {t.tools.join(", ")}</p>
        <ol>{t.how.map((h, k) => <li key={k}>{h}</li>)}</ol>
        <dl className="bu-need"><div><dt>Expect</dt><dd>{t.expected}</dd></div><div><dt>Passes</dt><dd>{t.pass_if}</dd></div></dl>
      </Commentable>))}</ul>
  );
}
