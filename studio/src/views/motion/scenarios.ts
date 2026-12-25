/** Races: what every controller has to do, on which joints, and how it is scored. The same numbers for everybody. */
import type { Values, Ranges } from "./loop";

export type Job = "go" | "follow" | "swing";
export interface Scenario {
  id: string; title: string; says: string; seconds: number; job: Job;
  /** target changes: [time, angle] */ targets: [number, number][];
  /** shoves on the arm: [from, to, Nm] */ shoves: [number, number, number][];
  /** samples per second kept for drawing, 50 if not given */ hz?: number;
}
export const SCENARIOS: Scenario[] = [
  { id: "move", title: "Move and shove", says: "Go to 0.8 rad, take a 0.4 Nm shove for a second, go back to 0.2 rad. The same test the build uses.", seconds: 6, job: "go", targets: [[0.2, 0.8], [4, 0.2]], shoves: [[2.5, 3.5, 0.4]] },
  { id: "follow", title: "Follow", says: "Stay on a target that never stops moving: three sine waves on top of each other.", seconds: 8, job: "follow", targets: [], shoves: [] },
  { id: "swing", title: "Swing-up", says: "A payload too heavy to lift with the continuous current, and nobody gets more than that. Bring it upright and keep it there.", seconds: 8, job: "swing", targets: [], shoves: [] },
];
/** The moving target: starts at rest, so nobody is punished for the first instant. */
const A = [0.35, -0.3, 0.2], O = [0.17, 0.42, 0.73].map((f) => 2 * Math.PI * f);
export function moving(t: number, centre: number): [number, number, number] {
  let q = centre, w = 0, a = 0;
  for (let i = 0; i < 3; i++) { const p = O[i] * t; q += A[i] * (1 - Math.cos(p)); w += A[i] * O[i] * Math.sin(p); a += A[i] * O[i] ** 2 * Math.cos(p); }
  return [q, w, a];
}

export interface JointKind {
  id: string; title: string; over: Record<string, number>;
  /** the current command shaken at random by up to `amp` ampere: the same run again, as it might also have gone */ nudge?: { amp: number; seed: number };
}
/** The data sheet joint and the far ends of what plant.json allows for. */
export function jointKinds(v: Values, r: Ranges, swingPayload: [number, number] | null, job: Job): JointKind[] {
  const hi = (k: string) => v[k] * (r[k]?.[1] ?? 1);
  const worn = { backlash: hi("backlash"), tc_out: hi("tc_out"), ts_out: hi("ts_out") };
  if (job === "swing") {
    const p = swingPayload ?? [v.payload_m, v.payload_m], mid = (p[0] + p[1]) / 2;
    return [{ id: "typical", title: "Typical", over: { payload_m: mid } }, { id: "worn", title: "Worn", over: { ...worn, payload_m: mid } }, { id: "heavy", title: "Heaviest load", over: { payload_m: p[1] } }];
  }
  return [{ id: "typical", title: "Typical", over: {} }, { id: "worn", title: "Worn", over: worn }, { id: "heavy", title: "Heaviest load", over: { payload_m: hi("payload_m") } }];
}

export interface Lap {
  /** for drawing, at the scenario's rate */
  q: Float32Array; ref: Float32Array; iq: Float32Array;
  rms: number; peak: number; iqRms: number; buzz: number; tau: number; ok: boolean; stand: number | null; fault: string;
}
export const LAP_HZ = 50;
/** Points, fewest win. Error, heat and buzz are what you feel, smell and hear at the bench. */
export interface Points { error: number; heat: number; buzz: number; total: number }
export function points(l: Lap, job: Job): Points {
  const heat = l.iqRms * l.iqRms * 2, buzz = l.buzz * 100;
  const error = job === "swing" ? (l.stand == null ? 100 : l.stand * 10) : l.ok ? l.rms * 1e3 : 200;
  return { error, heat, buzz, total: error + heat + buzz };
}
export const RULES = {
  go: "1 point per mrad of rms error, 2 per A² of mean squared current, 100 per ampere of current change per millisecond. A lap that faults, or strays more than 0.35 rad from the target, costs 200.",
  swing: "10 points per second until it stands, 100 if it never does, 2 per A² of mean squared current, 100 per ampere of current change per millisecond.",
};
