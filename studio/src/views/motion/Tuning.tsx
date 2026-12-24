/** Three gains, the margins they leave, and the step they give, all recomputed while the slider moves. The live joint can fly them at once. */
import { useDeferredValue, useEffect, useMemo, useRef, useState } from "react";
import { act, api, Bars, BodePair, Figure, linear, LinePlot, num, Plate, READ_ONLY, StatusMark, useDesign, useMode, useSize, withUnit, type BodeData, type ControlData } from "../../kit";
import { whenStill } from "../../skins/engine/stillness";
import { designedGains, type Firmware, type Gains } from "./law";
import { LoopModel, type Answer, type Loop, type Ranges, type Values } from "./loop";
import { Knob, Row, Seg } from "./bits";
import { Post, setRig, useRig, type Twin } from "./twin";
import type { Limit } from "./Limits";
import type { Lap, Scenario } from "./scenarios";

interface Rule { ms_max: number; pm_min: number; gm_min: number }
export interface Story { worst_corner_deg: number; without_integral_deg: number; integral_cost_deg: number; limit_used: Record<string, number>; binding: string; sensitivity_peak_hz: number; text: string }
export type ControlFile = ControlData & {
  design?: { criteria?: Rule; summary?: string; margin_story?: Story };
  limits?: Limit[];
  /** this version was built with gains somebody proposed */
  proposal?: { changed: Record<string, { value: number; designed: number; unit: string }>; margin_index: { kept: number | null } } | null;
  robustness?: { n: number; success_rate: number; success_definition: string; rows: Record<string, number | null>[] };
};
/** The build refuses gains that keep less than this share of the designed margins: check:control.proposal_margin */
const KEEP = 0.95;
/** The build's own margin index: the margin that is nearest to its rule, on the worst corner joint. 0 when one of them is unstable. */
const index = (a: Answer, r: Rule) => { const w = a.worst; return !w.stable || !a.stable ? 0 : Math.min((w.pm ?? 999) / r.pm_min, r.ms_max / w.ms, (w.gm_up ?? 999) / r.gm_min, (w.gm_low ?? 999) / r.gm_min); };
const STEP: Scenario = { id: "step", title: "", says: "", seconds: 1.8, job: "go", targets: [[0.05, 0.8]], shoves: [[1, 1.15, 1]], hz: 250 };
const KEYS = [["kpp", "param:ctrl.pos_kp", "Position gain"], ["kpv", "param:ctrl.vel_kp", "Speed gain"], ["kiv", "param:ctrl.vel_ki", "Speed integral"]] as const;

export function Tuning({ control, fw, twin, values, rand }: { control: ControlFile; fw: Firmware; twin: Twin; values: Values; rand: Ranges }) {
  const design = useMemo(() => designedGains(fw), [fw]), chosen = useRig((s) => s.gains), g = chosen ?? design, late = useDeferredValue(g);
  const [model, setModel] = useState<LoopModel | null>(null), [which, setWhich] = useState<"cascade" | "velocity" | "nyquist">("cascade");
  // heavy: after the page has come to rest, in slices
  useEffect(() => { let stop = () => {}; const off = whenStill(() => { stop = LoopModel.make(fw, values, rand, setModel); }); return () => { off(); stop(); }; }, [fw, values, rand]);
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

  const rule = control.design?.criteria, story = control.design?.margin_story, kept = rule && now && was && chosen && loop === "cascade" ? index(now, rule) / (index(was, rule) || 1) : null;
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
        <div className="mo-row"><button className="k-btn small" disabled={!chosen} onClick={() => setRig({ gains: null })}>Back to the designed gains</button><span className="k-note">The live joint flies these gains as you move them.</span></div>
        {control.proposal && <p className="k-note">This version was built with proposed gains: {Object.entries(control.proposal.changed).map(([k, c], i) => <span key={k}>{i > 0 && ", "}{k.replace("_", " ")} {withUnit(c.value, c.unit)} (the design said {num(c.designed)})</span>)}.</p>}
        <Verdict now={now} rule={rule} n={model?.count ?? 0} loop={loop} kept={kept} />
        <Propose gains={chosen} design={design} kept={kept} />
      </div>
      <div className="mo-tune-r">
        <Seg label="Which plot" value={which} onPick={setWhich} of={[{ id: "cascade", name: "Bode, whole cascade" }, { id: "velocity", name: "Bode, speed loop" }, { id: "nyquist", name: "Nyquist" }]} />
        {!now || !live ? <p className="k-note" style={{ minHeight: 380 }}>Working out the loop…</p> : which === "nyquist" ? <Nyquist a={now} msMax={rule?.ms_max} /> : <BodePair data={live} before={before} height={360} whose={`this joint${now.worst.pm != null && now.corners.length > 1 ? ` (${num(now.worst.pm)}° on the worst of ${now.corners.length})` : ""}`} />}
      </div>
      <div className="mo-tune-w">
        {step ? <LinePlot entity="plot:step.position" title="Move to 0.8 rad, then a 1 Nm shove" sub="Simulated on the full joint with these gains: play, friction, encoder steps and current limits included" height={220} x={step.t} xAxis={{ label: "Time", unit: "s" }} yAxis={{ label: "Output angle", unit: "rad", domain: [-0.05, 1.15] }}
          series={[{ name: "Commanded", y: step.ref, quiet: true }, ...(chosen ? [{ name: "Designed gains", y: step.design, slot: 2 }] : []), { name: chosen ? "Your gains" : "Designed gains", y: step.now, slot: 0 }]} /> : <p className="k-note">Simulating the step…</p>}
      </div>
      {story && <div className="mo-tune-w mo-story">
        <div><h3 className="k-h3">Why not simply faster?</h3><p className="k-prose">Something runs out first. Here it is the {story.binding}: at about {num(story.sensitivity_peak_hz)} Hz the gears act like a spring, and more gain would make them ring. The phase margin on the worst joint is {num(story.worst_corner_deg)}°. Without the integral gain it would be {num(story.without_integral_deg)}°, but that gain is what pulls a sticky joint onto its target.</p></div>
        <Bars entity="check:control.sensitivity_peak" title="Used up of what is allowed" sub="Worst corner joint, designed gains. Each may use at most 100%" unit="%" max={110} bars={Object.entries(story.limit_used).sort((a, b) => b[1] - a[1]).map(([k, v]) => ({ key: k, name: k.charAt(0).toUpperCase() + k.slice(1), value: v * 100, limit: 100, entity: `check:control.${/phase/.test(k) ? "phase_margin" : /gain/.test(k) ? "gain_margin" : "sensitivity_peak"}` }))} />
      </div>}
    </div>
  );
}

/** The gains on the sliders become a new version, judged by the whole build like any other. */
function Propose({ gains, design, kept }: { gains: Gains | null; design: Gains; kept: number | null }) {
  const { design: name } = useDesign(), live = useMode() === "live";
  if (!gains) return null;
  const changed = KEYS.filter(([k]) => gains[k] !== design[k]);
  return (
    <div className="mo-row">
      <button className="k-btn solid" disabled={!live || !changed.length} title={live ? undefined : READ_ONLY} onClick={() => void act(() => api.build(name, Object.fromEntries(changed.map(([k, id]) => [id, Number(gains[k].toPrecision(4))]))), "Building a version with these gains. It will appear next to this one.")}>Build a version with these gains</button>
      <span className="k-note">{kept != null && kept < KEEP ? "It would be built and shown, but marked as failing: it gives away too much margin." : "The build repeats every test with them, on the firmware's own code."}{!live && " Needs the studio's server."}</span>
    </div>
  );
}

function Verdict({ now, rule, n, loop, kept }: { now: Answer | null; rule?: Rule; n: number; loop: string; kept: number | null }) {
  const all = now && [
    ...(kept != null ? [{ id: "check:control.proposal_margin", name: "Margin kept from the design", a: null, b: kept * 100, unit: "%", lim: KEEP * 100, min: true }] : []),
    { id: "check:control.phase_margin", name: "Phase margin", a: now.nominal.pm, b: now.worst.pm, unit: "°", lim: rule?.pm_min, min: true },
    { id: "check:control.gain_margin", name: "Gain margin, turning it up", a: now.nominal.gm_up, b: now.worst.gm_up, unit: " dB", lim: rule?.gm_min, min: true },
    { id: "check:control.gain_margin", name: "Gain margin, turning it down", a: now.nominal.gm_low, b: now.worst.gm_low, unit: " dB", lim: rule?.gm_min, min: true },
    { id: "check:control.sensitivity_peak", name: "Sensitivity peak", a: now.nominal.ms, b: now.worst.ms, unit: "", lim: rule?.ms_max, min: false },
  ];
  const good = (r: NonNullable<typeof all>[number]) => (r.b == null || r.lim == null ? null : now!.worst.stable && (r.min ? r.b >= r.lim : r.b <= r.lim));
  // what fails comes first
  const rows = all?.map((r) => ({ ...r, ok: good(r) })).sort((a, b) => Number(b.ok === false) - Number(a.ok === false));
  return (
    <div className="mo-verdict">
      {now && (!now.stable || !now.worst.stable) && <Plate role="shout" tone="fail" as="div" aria="status" className="mo-shout">{!now.stable ? "Unstable on paper. At rest, friction can hide it. Shove the arm or go further, and watch the current." : "Stable on the data sheet joint, unstable on some that come off the printer."}</Plate>}
      <table className="k-table">
        <thead><tr><th>{loop === "velocity" ? "Speed loop" : "Whole cascade"}</th><th className="n">This joint</th><th className="n">Worst of {n || "all"}</th><th>Design rule</th></tr></thead>
        <tbody>{rows?.map((r) => <Row key={r.name} entity={r.id} className={r.ok === false ? "mo-over" : ""}><td>{r.name}</td><td className="n">{r.a == null ? "–" : `${num(r.a)}${r.unit}`}</td><td className="n"><b>{r.b == null ? "–" : `${num(r.b)}${r.unit}`}</b></td><td>{r.ok == null ? <span className="k-note">does not apply</span> : <StatusMark status={r.ok ? "pass" : "fail"} label={`${r.min ? "at least" : "at most"} ${num(r.lim!)}${r.unit}`} />}</td></Row>)}</tbody>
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
