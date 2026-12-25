/** Identification: fit a handful of plant parameters so that the physics core, started from the measured state and fed the current the joint
 *  really commanded, reproduces the measured output angle. Short windows ("multiple shooting"), Levenberg-Marquardt, standard errors from the
 *  Jacobian. The same method as knuckle/recipes/joint/ctrl/identify.py, but it can only restart a window at the measured output angle and speed (the
 *  browser build of the core cannot be handed the motor-side state), so it compares movement inside each window, not absolute angles. */
import type { Core, PlantFile, Sim } from "../../core";

export const FREE = ["tc_out", "b_out", "backlash"] as const;
export type FreeKey = (typeof FREE)[number];
export const BOUNDS: Record<FreeKey, [number, number]> = { tc_out: [0.1, 6], b_out: [0.05, 10], backlash: [0.05, 6] };
/** Play is fitted so that it does not bias the friction numbers, but an output encoder alone cannot pin it down: it is never reported as identified. */
export const NOT_TRUSTED: Partial<Record<FreeKey, string>> = { backlash: "Fitted only so that it does not bias the friction. Measure the play with the dial gauge test in the build guide." };
export interface Log { t: Float64Array; q: Float64Array; iq_ref: Float64Array; n: number }
export interface Iter { iter: number; theta: Record<FreeKey, number>; cost: number; lambda: number; accepted: boolean }
export interface FitResult {
  guess: Record<FreeKey, number>; est: Record<FreeKey, number>; sigma: Record<FreeKey, number | null>; identified: Record<FreeKey, boolean>;
  history: Iter[]; windows: number; residualSteps: number; startSteps: number; seconds: number;
}

function slope(t: Float64Array, y: Float64Array, i: number, h = 3) { const a = Math.max(0, i - h), b = Math.min(t.length - 1, i + h); return b > a ? (y[b] - y[a]) / (t[b] - t[a]) : 0; }

export function solve(A: number[][], b: number[]): number[] | null {
  const n = b.length, M = A.map((r, i) => [...r, b[i]]);
  for (let c = 0; c < n; c++) {
    let p = c; for (let r = c + 1; r < n; r++) if (Math.abs(M[r][c]) > Math.abs(M[p][c])) p = r;
    if (Math.abs(M[p][c]) < 1e-14) return null; [M[c], M[p]] = [M[p], M[c]];
    for (let r = 0; r < n; r++) if (r !== c) { const f = M[r][c] / M[c][c]; for (let k = c; k <= n; k++) M[r][k] -= f * M[c][k]; }
  }
  return M.map((r, i) => r[n] / r[i]);
}
export function invert(A: number[][]): number[][] | null {
  const n = A.length, cols: number[][] = [];
  for (let j = 0; j < n; j++) { const x = solve(A, Array.from({ length: n }, (_, i) => (i === j ? 1 : 0))); if (!x) return null; cols.push(x); }
  return A.map((_, i) => cols.map((c) => c[i]));
}

export async function identify(core: Core, plant: PlantFile, log: Log, onIter: (it: Iter) => void, opts: { windowS?: number; hopS?: number; maxIter?: number; lock?: Partial<Record<FreeKey, number>> } = {}): Promise<FitResult> {
  const t0 = performance.now();
  const base: Record<string, number> = Object.fromEntries(Object.entries(plant.params).map(([k, v]) => [k, v.value]));
  const guess = Object.fromEntries(FREE.map((k) => [k, base[k]])) as Record<FreeKey, number>;
  const sim: Sim = core.createSim(plant), dtc = base.dt_ctrl, step = (2 * Math.PI) / 2 ** base.enc_out_bits;
  const ratioTs = base.ts_out / base.tc_out;
  const win = opts.windowS ?? 0.25, hop = opts.hopS ?? 0.5;
  // windows that start where something happens
  const starts: number[] = [];
  for (let i = 0, next = log.t[0]; i < log.n - 2; i++) if (log.t[i] >= next) { let j = i; while (j < log.n - 1 && log.t[j] - log.t[i] < win) j++; if (log.t[j] - log.t[i] > win * 0.9) { starts.push(i); next = log.t[i] + hop; } }
  const wins = starts.map((i) => { let j = i; while (j < log.n - 1 && log.t[j] - log.t[i] < win) j++; return [i, j] as const; });
  const active = wins.filter(([i, j]) => { let m = 0; for (let k = i; k <= j; k++) m = Math.max(m, Math.abs(log.q[k] - log.q[i]), Math.abs(log.iq_ref[k])); return m > 3 * step || m > 0.2; });
  const names = FREE.filter((k) => opts.lock?.[k] == null);
  const apply = (th: number[]) => {
    names.forEach((k, a) => sim.set(k, guess[k] * Math.exp(th[a])));
    sim.set("ts_out", (opts.lock?.tc_out ?? guess.tc_out * Math.exp(th[names.indexOf("tc_out")] ?? 0)) * ratioTs);
  };
  const residual = (th: number[]): number[] => {
    apply(th);
    const r: number[] = [];
    for (const [i, j] of active) {
      sim.reset(log.q[i], slope(log.t, log.q, i), 0);
      let q0: number | null = null;
      for (let k = i; k < j; k++) {
        const s0 = sim.get(); if (q0 === null) q0 = s0.q;
        const n = Math.max(1, Math.round((log.t[k + 1] - log.t[k]) / dtc));
        for (let m = 0; m < n; m++) sim.step(log.iq_ref[k], 0);
        const s1 = sim.get();
        r.push(((s1.q - q0) - (log.q[k + 1] - log.q[i])) / step);
      }
    }
    return r;
  };
  const cost = (r: number[]) => Math.sqrt(r.reduce((a, b) => a + b * b, 0) / Math.max(1, r.length));
  const toTheta = (th: number[]) => Object.fromEntries(FREE.map((k) => [k, opts.lock?.[k] ?? guess[k] * Math.exp(th[names.indexOf(k)])])) as Record<FreeKey, number>;
  let th = names.map(() => 0), r = residual(th), c = cost(r), lam = 1e-2;
  const startSteps = c, history: Iter[] = [{ iter: 0, theta: toTheta(th), cost: c, lambda: lam, accepted: true }];
  onIter(history[0]);
  let J: number[][] = [];
  const lo = names.map((k) => Math.log(BOUNDS[k][0])), hi = names.map((k) => Math.log(BOUNDS[k][1]));
  for (let it = 1; it <= (opts.maxIter ?? 14); it++) {
    await new Promise((ok) => setTimeout(ok, 0));                 // let the page breathe
    J = names.map((_, a) => { const t2 = [...th]; t2[a] += 0.04; const r2 = residual(t2); return r2.map((v, k) => (v - r[k]) / 0.04); });   // J[a][k]
    const JTJ = names.map((_, a) => names.map((__, b) => J[a].reduce((s, v, k) => s + v * J[b][k], 0))), g = names.map((_, a) => J[a].reduce((s, v, k) => s + v * r[k], 0));
    let accepted = false;
    for (let tries = 0; tries < 6 && !accepted; tries++) {
      const A = JTJ.map((row, a) => row.map((v, b) => v + (a === b ? lam * (v || 1) : 0))), d = solve(A, g.map((x) => -x));
      if (!d) { lam *= 10; continue; }
      const cand = th.map((v, a) => Math.max(lo[a], Math.min(hi[a], v + d[a]))), rc = residual(cand), cc = cost(rc);
      if (cc < c - 1e-9) { th = cand; r = rc; accepted = cc < c * 0.9995; const gain = c - cc; c = cc; lam = Math.max(1e-5, lam / 3); if (gain < 1e-4) accepted = false; history.push({ iter: it, theta: toTheta(th), cost: c, lambda: lam, accepted: true }); onIter(history.at(-1)!); if (!accepted) { it = 999; } accepted = true; }
      else lam *= 4;
    }
    if (!accepted) { history.push({ iter: it, theta: toTheta(th), cost: c, lambda: lam, accepted: false }); onIter(history.at(-1)!); break; }
  }
  // standard errors: (J'J)^-1 * residual variance, in log space, i.e. relative errors
  const JTJ = names.map((_, a) => names.map((__, b) => J[a]?.reduce((s, v, k) => s + v * J[b][k], 0) ?? 0)), inv = invert(JTJ), dof = Math.max(1, r.length - names.length), s2 = r.reduce((a, b) => a + b * b, 0) / dof;
  const sigma = Object.fromEntries(FREE.map((k) => { const a = names.indexOf(k); return [k, a < 0 || !inv ? null : Math.sqrt(Math.max(0, inv[a][a] * s2))]; })) as Record<FreeKey, number | null>;
  const atBound = (k: FreeKey) => { const a = names.indexOf(k); return a >= 0 && (th[a] <= lo[a] + 1e-3 || th[a] >= hi[a] - 1e-3); };
  const identified = Object.fromEntries(FREE.map((k) => [k, sigma[k] != null && sigma[k]! < 0.5 && !atBound(k) && !NOT_TRUSTED[k]])) as Record<FreeKey, boolean>;
  sim.free();
  return { guess, est: toTheta(th), sigma, identified, history, windows: active.length, residualSteps: c, startSteps, seconds: (performance.now() - t0) / 1000 };
}

/** One step ahead, window by window: the physics core restarted from the measured state every `win` seconds and fed the commanded current. The grey line on the live plot. */
export class Shadow {
  private sim: Sim; private t0 = -1; private tPrev = 0; private iqPrev = 0; private qStart = 0; private qSim0 = 0; private dtc: number;
  constructor(core: Core, plant: PlantFile, private win = 0.25) { this.sim = core.createSim(plant); this.dtc = plant.params.dt_ctrl.value; }
  /** Returns the simulated output angle for this sample, or NaN while a window is starting. */
  push(t: number, q: number, w: number, iqRef: number): number {
    if (this.t0 < 0 || t - this.t0 >= this.win || t < this.tPrev) { this.sim.reset(q, w, 0); this.t0 = t; this.qStart = q; this.qSim0 = this.sim.get().q; this.tPrev = t; this.iqPrev = iqRef; return q; }
    const n = Math.round((t - this.tPrev) / this.dtc);
    for (let i = 0; i < Math.min(n, 400); i++) this.sim.step(this.iqPrev, 0);
    this.tPrev = t; this.iqPrev = iqRef;
    return this.qStart + (this.sim.get().q - this.qSim0);
  }
  free() { this.sim.free(); }
}
