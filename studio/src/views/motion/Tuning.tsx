/** Three gains, the margins they leave, and the step they give, all recomputed while the slider moves. The live joint can fly them at once. */
import { useDeferredValue, useEffect, useMemo, useRef, useState } from "react";
import { BodePair, Figure, linear, LinePlot, num, StatusMark, useSize, type BodeData, type ControlData } from "../../kit";
import { designedGains, type Firmware, type Gains } from "./law";
import { LoopModel, type Answer, type Loop, type Ranges, type Values } from "./loop";
import { Knob, Row, Seg } from "./bits";
import { Post, setRig, useRig, type Twin } from "./twin";
import type { Lap, Scenario } from "./scenarios";

export type ControlFile = ControlData & { design?: { criteria?: { ms_max: number; pm_min: number; gm_min: number }; summary?: string }; robustness?: { n: number; success_rate: number; success_definition: string; rows: Record<string, number | null>[] } };
const STEP: Scenario = { id: "step", title: "", says: "", seconds: 1.8, job: "go", targets: [[0.05, 0.8]], shoves: [[1, 1.15, 1]], hz: 250 };
const KEYS = [["kpp", "param:ctrl.pos_kp", "Position gain"], ["kpv", "param:ctrl.vel_kp", "Speed gain"], ["kiv", "param:ctrl.vel_ki", "Speed integral"]] as const;

export function Tuning({ control, fw, twin, values, rand }: { control: ControlFile; fw: Firmware; twin: Twin; values: Values; rand: Ranges }) {
  const design = useMemo(() => designedGains(fw), [fw]), chosen = useRig((s) => s.gains), g = chosen ?? design, late = useDeferredValue(g);
  const [model, setModel] = useState<LoopModel | null>(null), [which, setWhich] = useState<"cascade" | "velocity" | "nyquist">("cascade");
  // a quarter of a second of matrix work: after the page has painted
  useEffect(() => { const t = setTimeout(() => setModel(new LoopModel(fw, values, rand)), 60); return () => clearTimeout(t); }, [fw, values, rand]);
  const loop = which === "velocity" ? "velocity" : "cascade";
  const now = useMemo(() => model?.solve(late, loop) ?? null, [model, late, loop]), was = useMemo(() => model?.solve(design, loop) ?? null, [model, design, loop]);
  const built = control.bode.find((b) => b.id === (loop === "velocity" ? "plot:bode.velocity" : "plot:bode.position"));
  const plot = (l: Loop | undefined): BodeData | undefined => {
    if (!model || !l) return undefined;
    const { mag, ph } = model.bode(l), from = model.w.findIndex((w) => w >= 0.5);
    return { id: built?.id ?? `plot:bode.${loop}`, title: loop === "velocity" ? "Speed loop, position loop open" : "Whole cascade, cut at the current command", w: Array.from(model.w).slice(from), mag_db: mag.slice(from), phase_deg: ph.slice(from), margins: { pm_deg: l.pm, gm_db: l.gm_up, w_gc: l.w_gc } };
  };
  const live = useMemo(() => plot(now?.nominal), [now, model]), before = useMemo(() => (chosen ? plot(was?.nominal) : undefined), [was, model, !!chosen]);

  // the step comes from the full joint with play, friction and limits, not from the linear model
  const [laps, setLaps] = useState<{ now?: Lap; design?: Lap }>({}), post = useRef<Post | null>(null), busy = useRef(false), again = useRef<Gains | null>(null);
  useEffect(() => {
    const p = (post.current = new Post(twin.plant, fw, (m) => {
      if (m.type !== "race") return;
      busy.current = false;
      setLaps((l) => ({ now: m.laps.now?.[0], design: m.laps.design?.[0] ?? l.design }));
      if (again.current) { const n = again.current; again.current = null; run(n); }
    }, () => {}));
    const run = (n: Gains, first = false) => { busy.current = true; p.send({ type: "race", id: 0, scenario: STEP, joints: [{ id: "typical", title: "", over: {} }], who: [{ id: "now", driver: { kind: "cascade", gains: n } }, ...(first ? [{ id: "design", driver: { kind: "cascade" as const, gains: design } }] : [])] }); };
    ask.current = (n) => { if (busy.current) again.current = n; else run(n); };
    run(design, true);
    return () => { p.stop(); post.current = null; };
  }, [twin, fw, design]);
  const ask = useRef<(g: Gains) => void>(() => {});
  useEffect(() => { ask.current(late); }, [late]);
  const step = laps.now && laps.design ? { t: Array.from(laps.now.q, (_, i) => i / STEP.hz!), now: laps.now.q, ref: laps.now.ref, design: laps.design.q } : null;

  const rule = control.design?.criteria;
  const change = (k: keyof Gains, v: number) => setRig({ gains: { ...g, [k]: v }, who: "cascade" });
  return (
    <div className="mo-tune">
      <div className="mo-tune-l">
        <div className="mo-knobs one">
          {KEYS.map(([k, id, name]) => {
            const x = Math.log2(g[k] / design[k]);
            return <Knob key={k} entity={id} name={name} min={-3} max={3} step={0.05} mark={0} value={Math.max(-3, Math.min(3, x))} show={`${num(g[k])} ${control.gains[id.slice(11)]?.unit ?? ""}`}
              note={Math.abs(x) < 0.02 ? "as designed" : `${num(g[k] / design[k])} × the design`} onChange={(v) => change(k, Math.abs(v) < 0.04 ? design[k] : design[k] * 2 ** v)} />;
          })}
        </div>
        <div className="mo-row"><button className="k-btn small" disabled={!chosen} onClick={() => setRig({ gains: null })}>Back to the designed gains</button><span className="k-note">The live joint above flies these gains as you move them.</span></div>
        <Verdict now={now} rule={rule} n={model?.count ?? 0} loop={loop} />
      </div>
      <div className="mo-tune-r">
        <Seg label="Which plot" value={which} onPick={setWhich} of={[{ id: "cascade", name: "Bode, whole cascade" }, { id: "velocity", name: "Bode, speed loop" }, { id: "nyquist", name: "Nyquist" }]} />
        {!now || !live ? <p className="k-note" style={{ minHeight: 380 }}>Working out the loop…</p> : which === "nyquist" ? <Nyquist a={now} msMax={rule?.ms_max} /> : <BodePair data={live} before={before} height={360} />}
      </div>
      <div className="mo-tune-w">
        {step ? <LinePlot entity="plot:step.position" title="Move to 0.8 rad, then a 1 Nm shove" sub="Simulated on the full joint with these gains: play, friction, encoder steps and current limits included" height={220} x={step.t} xAxis={{ label: "Time", unit: "s" }} yAxis={{ label: "Output angle", unit: "rad", domain: [-0.05, 1.15] }}
          series={[{ name: "Commanded", y: step.ref, quiet: true }, ...(chosen ? [{ name: "Designed gains", y: step.design, slot: 2 }] : []), { name: chosen ? "Your gains" : "Designed gains", y: step.now, slot: 0 }]} /> : <p className="k-note">Simulating the step…</p>}
      </div>
    </div>
  );
}

function Verdict({ now, rule, n, loop }: { now: Answer | null; rule?: { ms_max: number; pm_min: number; gm_min: number }; n: number; loop: string }) {
  const rows = now && [
    { id: "check:control.phase_margin", name: "Phase margin", a: now.nominal.pm, b: now.worst.pm, unit: "°", lim: rule?.pm_min, min: true },
    { id: "check:control.gain_margin", name: "Gain margin, turning it up", a: now.nominal.gm_up, b: now.worst.gm_up, unit: " dB", lim: rule?.gm_min, min: true },
    { id: "check:control.gain_margin", name: "Gain margin, turning it down", a: now.nominal.gm_low, b: now.worst.gm_low, unit: " dB", lim: rule?.gm_min, min: true },
    { id: "check:control.sensitivity_peak", name: "Sensitivity peak", a: now.nominal.ms, b: now.worst.ms, unit: "", lim: rule?.ms_max, min: false },
  ];
  return (
    <div className="mo-verdict">
      {now && (!now.stable || !now.worst.stable) && <p className="mo-shout">{!now.stable ? "Unstable on paper. At rest, friction can hide it. Shove the arm or go further, and watch the current." : "Stable on the data sheet joint, unstable on some that come off the printer."}</p>}
      <table className="k-table">
        <thead><tr><th>{loop === "velocity" ? "Speed loop" : "Whole cascade"}</th><th className="n">This joint</th><th className="n">Worst of {n || "all"}</th><th>Design rule</th></tr></thead>
        <tbody>{rows?.map((r) => { const ok = r.b == null ? null : r.lim == null ? null : r.min ? r.b >= r.lim : r.b <= r.lim, good = ok != null && now!.worst.stable && ok;
          return <Row key={r.name} entity={r.id}><td>{r.name}</td><td className="n">{r.a == null ? "–" : `${num(r.a)}${r.unit}`}</td><td className="n"><b>{r.b == null ? "–" : `${num(r.b)}${r.unit}`}</b></td><td>{ok == null ? <span className="k-note">does not apply</span> : <StatusMark status={good ? "pass" : "fail"} label={`${r.min ? "at least" : "at most"} ${num(r.lim!)}${r.unit}`} />}</td></Row>; })}</tbody>
      </table>
      <p className="k-note">Linear model, worked out in this tab: the same equations and the same {n || ""} corner joints (payload, gear stiffness, rotor inertia, torque constant) as the build.</p>
    </div>
  );
}

/** Loop gain in the complex plane. Staying out of the circle around −1 is the design rule on the sensitivity peak. */
function Nyquist({ a, msMax = 2 }: { a: Answer; msMax?: number }) {
  const [ref, w] = useSize<HTMLDivElement>(), H = 380, half = 2.1, k = H / (2 * half), ax = Math.max(1.6, w / 2 / k - 0.4);
  const sx = linear(-ax - 0.4, -ax - 0.4 + w / k, 0, w, 6, false), sy = linear(-half, half, H, 0, 5, false);
  const path = (l: Loop) => { let d = "", pen = false; for (let i = 0; i < l.re.length; i++) { const x = l.re[i], y = l.im[i]; if (Math.abs(x) > 6 || Math.abs(y) > 6) { pen = false; continue; } d += `${pen ? "L" : "M"}${sx(x).toFixed(1)} ${sy(y).toFixed(1)}`; pen = true; } return d; };
  return (
    <Figure entity="plot:bode.position" title="Nyquist, whole cascade" sub={`Keep out of the circle: that is a sensitivity peak of ${num(msMax)}`} legend={[{ name: "This joint", color: "var(--s1)" }, { name: `${a.corners.length} corner joints`, color: "var(--quiet)" }]}
      table={() => ({ head: [{ label: "Real part" }, { label: "Imaginary part" }], rows: Array.from(a.nominal.re, (v, i) => [v, a.nominal.im[i]]) })}>
      <div ref={ref} className="plot" style={{ height: H }}>
        {w > 0 && <svg width={w} height={H} style={{ overflow: "hidden" }} aria-hidden="true">
          {sx.ticks.map((t) => <g key={t}><line className="g" x1={sx(t)} x2={sx(t)} y1={0} y2={H} />{t !== 0 && <text x={sx(t) + 4} y={sy(0) + 14}>{num(t)}</text>}</g>)}
          {sy.ticks.map((t) => <g key={t}><line className="g" x1={0} x2={w} y1={sy(t)} y2={sy(t)} />{t !== 0 && <text x={sx(0) + 5} y={sy(t) - 4}>{num(t)}i</text>}</g>)}
          <line className="ax" x1={0} x2={w} y1={sy(0)} y2={sy(0)} /><line className="ax" x1={sx(0)} x2={sx(0)} y1={0} y2={H} />
          <circle cx={sx(0)} cy={sy(0)} r={k} fill="none" stroke="var(--axis)" strokeDasharray="4 4" />
          <circle cx={sx(-1)} cy={sy(0)} r={k / msMax} fill="var(--ink)" fillOpacity=".09" stroke="var(--ink)" strokeWidth="1.500" />
          {a.corners.map((l, i) => <path key={i} d={path(l)} fill="none" stroke="var(--quiet)" strokeWidth="1.500" />)}
          <path d={path(a.nominal)} fill="none" stroke="var(--s1)" strokeWidth="2.500" />
          <path d={`M${sx(-1) - 5} ${sy(0) - 5}l10 10m0-10l-10 10`} stroke="var(--ink)" strokeWidth="2.500" /><text className="lab halo" x={sx(-1)} y={sy(0) - k / msMax - 7} textAnchor="middle">−1</text>
        </svg>}
      </div>
    </Figure>
  );
}
