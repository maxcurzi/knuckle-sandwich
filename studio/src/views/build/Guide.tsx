/** The assembly guide. Big type, one step at a time, driving the 3D model. Built to be read from a phone propped against the vise. */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Commentable, go, JointStage, num, plural, useDesign, type JointScene, type Part } from "../../kit";
import { useArtifact } from "../../kit";
import type { Guide as GuideDoc, GuideStep } from "./types";

interface Progress { done: string[]; at: number }
function useProgress(key: string): [Progress, (f: (p: Progress) => Progress) => void] {
  const read = (): Progress => { try { const p = JSON.parse(localStorage.getItem(key) || "null"); if (p && Array.isArray(p.done)) return p; } catch { /* no storage */ } return { done: [], at: 0 }; };
  const [p, set] = useState<Progress>(read);
  useEffect(() => { set(read()); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [key]);
  const upd = useCallback((f: (p: Progress) => Progress) => set((prev) => { const n = f(prev); try { localStorage.setItem(key, JSON.stringify(n)); } catch { /* progress stays on screen only */ } return n; }), [key]);
  return [p, upd];
}

/** Put the camera where the step wants it: azimuth from the front, elevation above the horizon, looking at a point. */
function aim(s: JointScene, st: GuideStep) {
  const c = st.explode, az = (c.azimuth_deg * Math.PI) / 180, el = (c.elevation_deg * Math.PI) / 180, t = s.controls.target;
  t.set(...c.target_mm);
  s.camera.position.set(c.target_mm[0] + c.distance_mm * Math.sin(az) * Math.cos(el), c.target_mm[1] - c.distance_mm * Math.cos(az) * Math.cos(el), c.target_mm[2] + c.distance_mm * Math.sin(el));
  s.camera.lookAt(t); s.controls.update(); s.setExplode(c.explode_amount, true); s.run(0);
}

export function Guide({ guide }: { guide: GuideDoc }) {
  const { design, variantId } = useDesign();
  const [prog, upd] = useProgress(`kn.guide.${design}.${variantId}`);
  const steps = guide.steps, total = steps.length;
  const first = Math.max(0, steps.findIndex((s) => !prog.done.includes(s.id)));
  const [i, setI] = useState(() => Math.min(prog.at || first, total - 1));
  const [bench, setBench] = useState(false), [scene, setScene] = useState<JointScene | null>(null), [show3d, setShow3d] = useState(true);
  const st = steps[Math.min(i, total - 1)];
  const asm = useArtifact<{ parts: Part[] }>("assembly.json").data;
  const known = useMemo(() => new Set((asm?.parts ?? []).map((p) => p.id)), [asm]);
  const done = new Set(prog.done);
  const move = useCallback((d: number) => setI((k) => { const n = Math.max(0, Math.min(total - 1, k + d)); upd((p) => ({ ...p, at: n })); return n; }), [total, upd]);
  const finish = () => { upd((p) => ({ ...p, done: p.done.includes(st.id) ? p.done : [...p.done, st.id] })); if (i < total - 1) move(1); };
  const undo = () => upd((p) => ({ ...p, done: p.done.filter((x) => x !== st.id) }));

  // what the 3D model shows: everything installed so far, this step's parts solid
  const shown = useMemo(() => new Set([...st.parts_shown, ...st.wires_shown]), [st]);
  const lit = useMemo(() => new Set([...st.parts_highlighted, ...st.wires_highlighted]), [st]);
  const focus = useMemo(() => [...lit].filter((x) => known.has(x) || x.startsWith("wire:")), [lit, known]);
  useEffect(() => {
    if (!scene) return;
    scene.setVisible((id) => shown.has(id) || lit.has(id) || (!id.startsWith("wire:") && st.parts_shown.length === 0));
    scene.setTint((id) => (lit.has(id) ? "hover" : "none"));
    aim(scene, st);
  }, [scene, st, shown, lit, bench]);
  useEffect(() => { if (!scene) return; const t = setTimeout(() => aim(scene, st), 350); return () => clearTimeout(t); }, [scene, bench]);
  // keys, and the screen stays awake at the bench
  useEffect(() => {
    const f = (e: KeyboardEvent) => { if ((e.target as HTMLElement)?.closest("input,textarea,select")) return; if (e.key === "ArrowRight") move(1); else if (e.key === "ArrowLeft") move(-1); else if (e.key === "Escape") setBench(false); };
    window.addEventListener("keydown", f); return () => window.removeEventListener("keydown", f);
  }, [move]);
  const lock = useRef<{ release: () => Promise<void> } | null>(null);
  useEffect(() => {
    if (!bench) return;
    const wl = (navigator as unknown as { wakeLock?: { request: (t: string) => Promise<{ release: () => Promise<void> }> } }).wakeLock;
    const take = () => wl?.request("screen").then((l) => { lock.current = l; }).catch(() => { /* not allowed here */ });
    take(); const vis = () => { if (document.visibilityState === "visible") take(); };
    document.addEventListener("visibilitychange", vis); document.body.classList.add("bu-benching");
    return () => { document.removeEventListener("visibilitychange", vis); document.body.classList.remove("bu-benching"); void lock.current?.release(); lock.current = null; };
  }, [bench]);

  const phaseSteps = useMemo(() => guide.phases.map((p) => ({ p, n: steps.filter((s) => s.phase === p).length, d: steps.filter((s) => s.phase === p && done.has(s.id)).length })).filter((x) => x.n), [guide, steps, prog]);
  const nDone = steps.filter((s) => done.has(s.id)).length;
  const ready = useCallback((s: JointScene) => { setScene(s); return () => setScene(null); }, []);
  return (
    <div className={`bu-guide ${bench ? "bench" : ""}`}>
      <div className="bu-gtop">
        <div className="bu-bar" role="progressbar" aria-valuemin={0} aria-valuemax={total} aria-valuenow={nDone} aria-label="Steps done"><i style={{ width: `${(nDone / total) * 100}%` }} /></div>
        <span className="k-num bu-gcount"><b>Step {st.n}</b> of {total}</span>
        <span className="k-note bu-gphase">{st.phase}</span>
        <button className="k-btn small" onClick={() => setShow3d((v) => !v)} aria-pressed={show3d}>{show3d ? "Hide 3D" : "Show 3D"}</button>
        <button className="k-btn small solid" onClick={() => setBench((b) => !b)}>{bench ? "Leave bench mode" : "Bench mode"}</button>
      </div>
      <div className="bu-gbody">
        {show3d && <div className="bu-g3d"><JointStage explode={st.explode.explode_amount} focus={focus.length ? focus : null} controls={bench ? [] : ["zoom"]} wheel={bench} label={`The model at step ${st.n}`} onReady={ready} padding={[0.02, 0.02]} extra={[{ file: "wires.glb", follow: "part:carrier" }]} /></div>}
        <Commentable entity={st.id} className="bu-gstep" as="div">
          <h3 className="bu-gtitle">{st.title}</h3>
          <p className="k-note">About {plural(st.minutes, "minute")}. {st.workspace === "bench" ? "Work on the bench, the carrier is out of the joint." : "In the joint."}</p>
          <ol className="bu-instr">{st.instructions.map((t, k) => <li key={k}>{t}</li>)}</ol>
          {st.warnings.map((w, k) => <p key={k} className="bu-warn1">{w}</p>)}
          {(st.tools.length > 0 || st.fasteners.length > 0) && <p className="bu-tools"><b>You need:</b> {[...st.tools, ...st.fasteners.map((f) => `${f.qty} × ${f.name}`)].join(", ")}.</p>}
          {st.check && <p className="bu-check"><b>You know it is right when</b> {st.check}</p>}
          {st.phase === "wiring" && <p><button className="k-link" onClick={() => go({ view: "electronics" })}>Open the wire sheet in Circuit</button> for cut lengths and bends.</p>}
          {st.measure.length > 0 && <p className="k-note">Measure: {st.measure.join("; ")}.</p>}
        </Commentable>
      </div>
      <div className="bu-gnav">
        <button className="k-btn" onClick={() => move(-1)} disabled={i === 0}>Back</button>
        {done.has(st.id) ? <button className="k-btn bu-ok" onClick={undo} title="Mark as not done">Done. Tap to undo</button> : <button className="k-btn solid bu-ok" onClick={finish}>{i === total - 1 ? "Done, finish" : "Done, next step"}</button>}
        <button className="k-btn" onClick={() => move(1)} disabled={i === total - 1}>Skip</button>
      </div>
      {!bench && <div className="bu-gmore">
        <div className="bu-phases">{phaseSteps.map((x) => <button key={x.p} className="k-link" onClick={() => { const k = steps.findIndex((s) => s.phase === x.p); setI(k); upd((p) => ({ ...p, at: k })); }}>{x.p} <span className="k-num k-note">{x.d}/{x.n}</span></button>)}</div>
        <details><summary>All {total} steps ({num(guide.minutes_total / 60)} hours in all)</summary><ol className="bu-all">{steps.map((s, k) => <li key={s.id} data-done={done.has(s.id) || undefined}><button className="k-link" aria-current={k === i} onClick={() => { setI(k); upd((p) => ({ ...p, at: k })); }}>{s.title}</button></li>)}</ol></details>
        <details><summary>Tools for the whole build</summary><p>{guide.tools.join(", ")}.</p><p className="k-note">{guide.solder_rule}</p></details>
        <button className="k-btn small" disabled={nDone === 0} onClick={() => { upd(() => ({ done: [], at: 0 })); setI(0); }}>Start again</button>
        <span className="k-note"> Progress stays in this browser only.</span>
        {guide.issues.length > 0 && <details><summary>Problems the guide found in itself ({guide.issues.length})</summary><ul>{guide.issues.map((x, k) => <li key={k} className="k-note">{x}</li>)}</ul></details>}
      </div>}
    </div>
  );
}

export function BenchTests({ guide }: { guide: GuideDoc }) {
  return (
    <div className="bu-tests">{guide.bench_tests.map((t) => (
      <Commentable as="article" key={t.id} entity={t.verifies[0] ?? "file:guide.json"} className="bu-test">
        <h3 className="k-h3">{t.title} <span className="k-note">{t.minutes} min. Needs {t.tools.join(", ")}</span></h3>
        <ol>{t.how.map((h, k) => <li key={k}>{h}</li>)}</ol>
        <p><b>Expect</b> {t.expected}. <b>Passes if</b> {t.pass_if}.</p>
      </Commentable>))}</div>
  );
}
