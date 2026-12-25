/** What the firmware's own loops do badly, from control.json#limits: how badly, why, and the very scene played again in this browser. */
import { useEffect, useMemo, useRef, useState } from "react";
import { Commentable, Figure, LinePlot, linear, num, pct, StatusMark, Tip, useDesign, useSize, type Check } from "../../kit";
import { bring, mrad, Origin } from "./bits";
import { designedGains, type Firmware } from "./law";
import type { Ranges, Values } from "./loop";
import type { JointKind, Lap, Scenario } from "./scenarios";
import type { ControlFile } from "./Tuning";
import { Post, setRig, useRig, type Demo, type Twin } from "./twin";

/** One entry of control.json#limits. Angles in rad. */
export interface Limit { id: string; title: string; value: number; limit: number; unit: string; cause: string; done: string; nominal?: number; heavy?: number; p95?: number; worst_random?: number; corners?: Record<string, number> }
/** the payload factor of the heavy case: knuckle/recipes/joint/ctrl/runs.py says it in the check, plant.json says the same as the top of the payload range */
const heavyOf = (v: Values, r: Ranges) => v.payload_m * (r.payload_m?.[1] ?? 1.7);

interface Scene {
  /** the check that judges it, and the column of the 80 random joints it is about */ check: string; row?: string;
  scenario: Scenario; joints: (v: Values, r: Ranges) => JointKind[];
  /** the part of the run worth looking at, and the angle the arm should have there */ from: number; to: number; aim: number;
  /** what happens, in one line */ says: string; both?: boolean;
  demo: (v: Values, r: Ranges) => Omit<Demo, "title" | "who">;
}
const PUSH: Scenario = { id: "limit", title: "", says: "", seconds: 4, job: "go", targets: [[0.2, 0.8]], shoves: [[2.5, 3.5, 0.4]], hz: 500 };
const HOLD: Scenario = { id: "rest", title: "", says: "", seconds: 8, job: "go", targets: [[0.1, 0.3]], shoves: [[3, 5, 0.1]], hz: 200 };
const loads = (v: Values, r: Ranges): JointKind[] => [{ id: "typical", title: "Data sheet load", over: {} }, { id: "heavy", title: `${num(heavyOf(v, r))} kg`, over: { payload_m: heavyOf(v, r) } }];
const SCENES: Record<string, Scene> = {
  hunting: {
    check: "check:control.hunting_worst", row: "ptp_rest_rad", scenario: HOLD, from: 2.5, to: 8, aim: 0.3, both: true, says: "Hold still at 0.3 rad. A 0.1 Nm push comes at 3 s and goes at 5 s.",
    joints: (v, r) => { const f = r.tc_out ?? [1, 1], k = r.k_out ?? [1, 1], b = r.backlash ?? [1, 1], j = (id: string, title: string, a: number, c: number, d: number): JointKind => ({ id, title, over: { tc_out: v.tc_out * a, ts_out: v.ts_out * a, k_out: v.k_out * c, backlash: v.backlash * d } });
      return [j("a", "Slippery, soft, worn", f[0], k[0], b[1]), j("b", "Sticky, stiff, worn", f[1], k[1], b[1]), j("c", "Slippery, stiff, tight", f[0], k[1], b[0]), j("d", "Sticky, soft, tight", f[1], k[0], b[0])]; },
    demo: (v, r) => ({ friction: r.tc_out?.[1] ?? 1, play: r.backlash?.[1] ?? 1, moves: [[0.1, 0.3]], shoves: [[2, 0.1, 1]], end: 6 }),
  },
  overshoot_heavy: {
    check: "check:control.overshoot_heavy", scenario: PUSH, from: 0.36, to: 1.2, aim: 0.8, says: "Go to 0.8 rad with more on the arm than the controller was told.", joints: loads,
    demo: (v, r) => ({ payload: heavyOf(v, r), moves: [[0.2, 0.8]], slow: [0.36, 0.9], end: 2.2 }),
  },
  rebound: {
    check: "check:control.rebound_p95", row: "rebound_rad", scenario: PUSH, from: 3.4, to: 4, aim: 0.8, both: true, says: "Hold 0.8 rad against a 0.4 Nm push, then the push stops at 3.5 s.", joints: loads,
    demo: () => ({ moves: [[0.2, 0.8]], shoves: [[1.5, 0.4, 1]], slow: [2.46, 2.9], end: 3.6 }),
  },
};
/** A joint that sticks and slips does not repeat itself: one encoder count more or less and it takes another path. So every scene is run again a few times. */
const AGAIN = 16, NUDGE = 0.02;
const worstOf = (q: Lap, id: string, sc: Scene) => { const hz = sc.scenario.hz!; if (id === "hunting") { const t = q.q.slice(-Math.round(hz)); return (Math.max(...t) - Math.min(...t)) * 1e3; } let m = 0; for (let i = Math.round(sc.from * hz); i < Math.round(sc.to * hz) && i < q.q.length; i++) { const e = q.q[i] - sc.aim; m = Math.max(m, sc.both ? Math.abs(e) : e); } return m * 1e3; };
const cut = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

export function Limits({ control, fw, twin, values, rand }: { control: ControlFile; fw: Firmware | null; twin: Twin; values: Values; rand: Ranges }) {
  const { manifest } = useDesign();
  const all = useMemo(() => (control.limits ?? []).map((l) => {
    const c: Check | undefined = manifest?.checks.find((x) => x.id === (SCENES[l.id]?.check ?? `check:control.${l.id}`)), over = l.value > l.limit;
    return { l, check: c?.id ?? `check:control.${l.id}`, status: over || c?.status === "fail" ? ("fail" as const) : c?.status ?? ("pass" as const), room: (l.limit - l.value) / l.limit };
  }).sort((a, b) => Number(b.status === "fail") - Number(a.status === "fail") || a.room - b.room), [control, manifest]);
  const [id, setId] = useState(""), now = all.find((x) => x.l.id === id) ?? all[0];
  if (!now) return null;
  const bad = all.filter((x) => x.status === "fail").length;
  return (
    <div className="mo-lim">
      <div className="mo-lim-l"><p className="k-prose">{bad ? `${bad === all.length ? "None of them stays" : `${bad} of ${all.length} ${bad === 1 ? "does" : "do"} not stay`} inside what was asked.` : `All ${all.length} stay inside what was asked today, the tightest with ${pct(Math.max(0, all[0].room))} to spare.`} They depend on friction, play and load, so every printed joint has its own. Turn the gains below, and the plot shows what that does to them.</p>
      <Spread all={all} control={control} heavy={`${num(rand.payload_m?.[1] ?? 1.7)} × the load`} now={now.l.id} pick={setId} /></div>
      <Scene key={now.l.id} l={now.l} fw={fw} twin={twin} values={values} rand={rand} rows={control.robustness?.rows} check={now.check} />
    </div>
  );
}

type Entry = { l: Limit; check: string; status: Check["status"]; room: number };
/** Every limit on one scale: the line is what is allowed, a square is the test that is judged, the small ticks are the random joints. */
function Spread({ all, control, heavy, now, pick }: { all: Entry[]; control: ControlFile; heavy: string; now: string; pick: (id: string) => void }) {
  const [ref, w] = useSize<HTMLUListElement>(), [tip, setTip] = useState<{ row: string; x: number; text: string } | null>(null), n = control.robustness?.n ?? 0;
  const rows = all.map((e) => {
    const col = SCENES[e.l.id]?.row, dots = col ? (control.robustness?.rows ?? []).map((r) => r[col]).filter((v): v is number => typeof v === "number" && Number.isFinite(v)) : [];
    const tests: [string, number][] = [...(e.l.nominal != null ? [["Data sheet load", e.l.nominal] as [string, number]] : []), ...(e.l.heavy != null ? [[heavy, e.l.heavy] as [string, number]] : e.l.id === "overshoot_heavy" ? [[heavy, e.l.value] as [string, number]] : []), ...Object.entries(e.l.corners ?? {}).map(([k, v]) => [cut(k), v] as [string, number])];
    return { ...e, dots, tests, over: dots.filter((v) => v > e.l.limit).length };
  });
  const top = Math.max(...rows.flatMap((r) => [r.l.limit * 1.12, r.l.value, ...r.dots])) * 1e3, W = Math.max(60, w - 24), sx = linear(0, top, 0, W, Math.max(3, Math.floor(W / 70)), false);
  return (
    <Figure entity="plot:control.limits" title="How far off, and what is allowed" sub={`Square: the test that is judged. Upright line: the most that is allowed.${n ? ` Small ticks: ${n} random joints, as they come off the printer.` : ""}`} className="mo-spread"
      table={() => ({ head: [{ label: "Limit" }, { label: "Case" }, { label: "Off by", unit: "mrad" }, { label: "Allowed, at most", unit: "mrad" }], rows: rows.flatMap((r) => [...r.tests.map(([k, v]) => [r.l.title, k, v * 1e3, r.l.limit * 1e3]), ...r.dots.map((v, i) => [r.l.title, `Random joint ${i + 1}`, v * 1e3, r.l.limit * 1e3])]) })}>
      <ul className="mo-lims" ref={ref}>{rows.map((r) => (
        <li key={r.l.id} data-on={r.l.id === now || undefined} className={r.status}>
          <button aria-pressed={r.l.id === now} onClick={() => pick(r.l.id)}>
            <span className="mo-lim-t"><StatusMark status={r.status} bare /><b>{r.l.title}</b></span>
            <span className="mo-lim-v"><b>{mrad(r.l.value)}</b><small>at most {mrad(r.l.limit)}</small></span>
            {w > 0 && <svg width={W} height={34} role="img" aria-label={`${r.l.title}: ${mrad(r.l.value)}, at most ${mrad(r.l.limit)} allowed${r.dots.length ? `, ${r.over} of ${r.dots.length} random joints go over` : ""}`}
              onPointerMove={(e) => { const x = e.clientX - e.currentTarget.getBoundingClientRect().left, near = [...r.tests.map(([k, v]) => [k, v] as const), ...r.dots.map((v, i) => [`Random joint ${i + 1}`, v] as const)].map(([k, v]) => ({ k, v, d: Math.abs(sx(v * 1e3) - x) })).sort((a, b) => a.d - b.d)[0]; setTip(near && near.d < 30 ? { row: r.l.id, x: sx(near.v * 1e3), text: `${near.k}: ${mrad(near.v)}` } : null); }} onPointerLeave={() => setTip(null)}>
              <rect x={0} y={9} width={sx(r.l.limit * 1e3)} height={18} fill="var(--rule)" />
              {r.dots.map((v, i) => <rect key={i} x={sx(v * 1e3) - 0.75} y={10} width={1.5} height={16} fill={v > r.l.limit ? "var(--ink)" : "var(--ink-3)"} />)}
              <line x1={sx(r.l.limit * 1e3)} x2={sx(r.l.limit * 1e3)} y1={2} y2={34} stroke="var(--ink)" strokeWidth={2.5} />
              {r.tests.map(([k, v]) => <rect key={k} x={Math.max(1, sx(v * 1e3) - 6)} y={12} width={12} height={12} fill={v > r.l.limit ? "var(--fail)" : "var(--s1)"} stroke="var(--sheet)" strokeWidth={2} />)}
            </svg>}
          </button>
          {tip?.row === r.l.id && <Tip x={tip.x} y={58} w={W} rows={[{ name: "", text: tip.text }]} />}
        </li>
      ))}</ul>
      {w > 0 && <svg className="mo-lim-ax plot" width={W} height={30} aria-hidden="true"><line className="ax" x1={0} x2={W} y1={0.5} y2={0.5} />{sx.ticks.map((t) => <text key={t} x={sx(t)} y={14} textAnchor={t === 0 ? "start" : sx(t) > W - 12 ? "end" : "middle"}>{num(t)}</text>)}<text className="unit" x={W} y={28} textAnchor="end">Off target, mrad</text></svg>}
    </Figure>
  );
}

function Scene({ l, fw, twin, values, rand, rows, check }: { l: Limit; fw: Firmware | null; twin: Twin; values: Values; rand: Ranges; rows?: Record<string, number | null>[]; check: string }) {
  const sc = SCENES[l.id], joints = useMemo(() => sc?.joints(values, rand) ?? [], [sc, values, rand]), [laps, setLaps] = useState<Lap[] | null>(null), post = useRef<Post | null>(null), chosen = useRig((s) => s.gains), gains = useMemo(() => chosen ?? (fw && designedGains(fw)), [chosen, fw]);
  useEffect(() => { if (!sc || !fw) return; const p = (post.current = new Post(twin.plant, fw, (m) => { if (m.type === "race") setLaps(m.laps.it ?? null); }, () => {})); return () => { p.stop(); post.current = null; }; }, [sc, fw, twin]);
  // with the gains on the sliders; a slider on the move asks once it rests
  useEffect(() => { if (!sc || !gains) return; const t = setTimeout(() => post.current?.send({ type: "race", id: 0, scenario: sc.scenario, joints: [...joints, ...joints.flatMap((j, k) => Array.from({ length: AGAIN }, (_, n) => ({ ...j, nudge: { amp: NUDGE, seed: 1 + n + k * AGAIN } })))], who: [{ id: "it", driver: { kind: "cascade", gains } }] }), laps ? 160 : 0); return () => clearTimeout(t); }, [sc, twin, joints, gains]);
  const d = useMemo(() => {
    if (!laps || !sc) return null;
    const hz = sc.scenario.hz!, a = Math.round(sc.from * hz), b = Math.round(sc.to * hz), x = Array.from({ length: b - a }, (_, i) => (a + i) / hz);
    return { x, y: laps.slice(0, joints.length).map((q) => x.map((_, i) => (q.q[a + i] - sc.aim) * 1e3)) };
  }, [laps, sc]);
  const each = useMemo(() => (laps && sc ? laps.map((q) => worstOf(q, l.id, sc)) : null), [laps, sc, l.id]), worst = each && Math.max(...each.slice(0, joints.length));
  // one repeat of the test covers all its joints, as the build's number does
  const again = each && Array.from({ length: AGAIN }, (_, n) => Math.max(...joints.map((_, k) => each[joints.length + k * AGAIN + n])));
  const col = sc?.row, over = col && rows ? rows.filter((r) => typeof r[col] === "number" && r[col]! > l.limit).length : 0, lim = l.limit * 1e3, reach = d ? Math.max(lim * 1.35, ...d.y.map((y) => Math.max(...y.map(Math.abs)))) : lim * 1.35;
  // on the way to the target the error is the whole move: that part is cut off, not squeezed in
  const span = Math.min(reach, lim * 2.4);
  return (
    <div className="mo-scene">
      <div className="mo-head"><h3 className="k-h3">{l.title}</h3><Origin live /></div>
      {sc && <p className="k-note">{sc.says}{l.id === "hunting" && ` What counts is how far it wanders to and fro in the last second: at most ${num(lim)} mrad. Resting a little beside the target is judged by another check.`}</p>}
      {!sc ? <p className="k-note">The studio has no scene for this one yet. The numbers on the left are the build's.</p>
        : !fw ? <p className="k-note">This version has no ctrl_gains.h, so the loops cannot be run here.</p>
        : !d ? <p className="k-note mo-wait">Running it…</p>
        : <LinePlot entity={`plot:live.limit_${l.id}`} title="Distance from the target" height={250} x={d.x} xAxis={{ label: "Time", unit: "s" }} yAxis={{ unit: "mrad", domain: [-span, span] }}
            series={joints.map((j, i) => ({ name: j.title, y: d.y[i], slot: i }))} marks={l.id === "hunting" ? undefined : [{ y: lim, label: `at most ${num(lim)} mrad${sc.both ? " either way" : ""}` }, ...(sc.both ? [{ y: -lim }] : [])]} />}
      {worst != null && again && <p className="k-note">{chosen ? "Worst here, with the gains you turned: " : "Worst here: "}{num(worst)} mrad{l.id === "hunting" ? " to and fro in the last second" : ""}. The build found {l.id === "hunting" && l.corners ? `${mrad(Math.max(...Object.values(l.corners)))} on the same four joints` : mrad(l.value)}{chosen ? " with the designed ones" : ""}. {Math.max(...again) - Math.min(...again) < 0.05 ? `${AGAIN} more runs with the current shaken by up to ${NUDGE} A came out the same.` : <><b>It is a little different every time:</b> {num(Math.min(...again))} to {num(Math.max(...again))} mrad in {AGAIN} more runs with the current shaken by up to {NUDGE} A. A joint that sticks takes another path when one encoder count flips.</>}</p>}
      <dl className="mo-why">
        <div><dt>Why</dt><dd>{l.cause}</dd></div>
        <div><dt>What was done</dt><dd>{l.done}</dd></div>
        {l.p95 != null && <div><dt>Off the printer</dt><dd>{rows?.length ?? 80} random joints: 95 of 100 stay under {mrad(l.p95)}{over > 0 ? <>, but <b>{over} of {rows!.length} go over {mrad(l.limit)}</b>, the worst to {mrad(Math.max(...rows!.map((r) => Number(r[col!] ?? 0))))}.</> : `, the worst reaches ${mrad(col && rows ? Math.max(...rows.map((r) => Number(r[col] ?? 0))) : l.value)}.`}</dd></div>}
      </dl>
      <div className="mo-row">
        {sc && fw && <button className="k-btn solid" onClick={() => { setRig({ demo: { title: l.title, who: "cascade", ...sc.demo(values, rand) } }); bring("mo-top"); }}>Show it on the live joint</button>}
        <Commentable as="span" look="inline" entity={check}>The check behind it</Commentable>
      </div>
    </div>
  );
}
