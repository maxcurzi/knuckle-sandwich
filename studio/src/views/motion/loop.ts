/** Margins that move with the gains: the linear model of knuckle/recipes/joint/ctrl/design.py, worked out again in the browser.
 *  Two inertias and the gear spring, the current loop as a lag, the sensor and hold delay as a second-order Pade element, held for 1 ms;
 *  against it the firmware's observer, velocity PI and position P in discrete time. Play, friction and limits are not in here. */
import type { Firmware, Gains } from "./law";

type Mat = number[][];
const zeros = (n: number, m = n): Mat => Array.from({ length: n }, () => new Array<number>(m).fill(0));
const mul = (a: Mat, b: Mat): Mat => a.map((r) => b[0].map((_, j) => { let s = 0; for (let k = 0; k < r.length; k++) s += r[k] * b[k][j]; return s; }));
const norm = (a: Mat) => Math.max(...a.map((r) => r.reduce((s, v) => s + Math.abs(v), 0)));

/** exp(A): scaled down, Taylor series, squared back up */
function expm(a: Mat): Mat {
  const k = Math.max(0, Math.ceil(Math.log2(norm(a) + 1e-300)) + 2), n = a.length, s = a.map((r) => r.map((v) => v / 2 ** k));
  let term: Mat = zeros(n).map((r, i) => r.map((_, j) => (i === j ? 1 : 0))), sum: Mat = term.map((r) => r.slice());
  for (let i = 1; i <= 14; i++) { term = mul(term, s).map((r) => r.map((v) => v / i)); sum = sum.map((r, y) => r.map((v, x) => v + term[y][x])); }
  for (let i = 0; i < k; i++) sum = mul(sum, sum);
  return sum;
}
/** Solve (z I - A) X = B for complex z on the unit circle, B real with m columns. Returns [re, im] rows. */
function resolvent(A: Mat, B: Mat, zr: number, zi: number): [Mat, Mat] {
  const n = A.length, m = B[0].length;
  const R = A.map((r, i) => [...r.map((v, j) => (i === j ? zr : 0) - v), ...B[i]]), I = A.map((_, i) => [...A[i].map((__, j) => (i === j ? zi : 0)), ...new Array<number>(m).fill(0)]);
  for (let c = 0; c < n; c++) {
    let p = c, best = -1;
    for (let r = c; r < n; r++) { const v = R[r][c] ** 2 + I[r][c] ** 2; if (v > best) { best = v; p = r; } }
    [R[c], R[p]] = [R[p], R[c]]; [I[c], I[p]] = [I[p], I[c]];
    const dr = R[c][c] / best, di = -I[c][c] / best;
    for (let j = c; j < n + m; j++) { const a = R[c][j], b = I[c][j]; R[c][j] = a * dr - b * di; I[c][j] = a * di + b * dr; }
    for (let r = 0; r < n; r++) {
      const fr = R[r][c], fi = I[r][c];
      if (r === c || (fr === 0 && fi === 0)) continue;
      for (let j = c; j < n + m; j++) { const a = R[c][j], b = I[c][j]; R[r][j] -= fr * a - fi * b; I[r][j] -= fr * b + fi * a; }
    }
  }
  return [R.map((r) => r.slice(n)), I.map((r) => r.slice(n))];
}

export type Values = Record<string, number>;
export type Ranges = Record<string, [number, number] | null | undefined>;
const TS = 1e-3, TS_FAST = 1e-4;

interface PlantD { A: Mat; B: Mat; /** [qm, q] per frequency */ re: [Float64Array, Float64Array]; im: [Float64Array, Float64Array] }
/** Current command to the two encoder angles, held for one period, over the frequency grid. */
function plantOf(v: Values, w: Float64Array): PlantD {
  const N = v.ratio, k = v.k_out, c = v.c_out, Jm = v.J_rotor, JL = v.J_out + v.arm_J + v.payload_m * v.arm_l ** 2;
  const T = v.enc_delay + 1.5 * TS_FAST + 0.5 * TS, o = Math.sqrt(12) / T, wc = 2 * Math.PI * (v.i_loop_hz ?? 300);
  // states: qm wm q w | current lag | delay (2)
  const A = zeros(8);
  A[0][1] = 1; A[1] = [-k / N ** 2 / Jm, -c / N ** 2 / Jm, k / N / Jm, c / N / Jm, v.Kt / Jm, 0, 0, 0];
  A[2][3] = 1; A[3] = [k / N / JL, c / N / JL, -k / JL, -c / JL, 0, 0, 0, 0];
  A[4] = [0, 0, 0, 0, -wc, 0, (-12 / T) * wc, wc];
  A[5][6] = o; A[6] = [0, 0, 0, 0, 0, -o, -6 / T, 1];
  const E = expm(A.map((r) => r.map((x) => x * TS)));
  const Ad = E.slice(0, 7).map((r) => r.slice(0, 7)), Bd = E.slice(0, 7).map((r) => [r[7]]);
  const re: PlantD["re"] = [new Float64Array(w.length), new Float64Array(w.length)], im: PlantD["im"] = [new Float64Array(w.length), new Float64Array(w.length)];
  for (let i = 0; i < w.length; i++) { const [R, I] = resolvent(Ad, Bd, Math.cos(w[i] * TS), Math.sin(w[i] * TS)); re[0][i] = R[0][0]; im[0][i] = I[0][0]; re[1][i] = R[2][0]; im[1][i] = I[2][0]; }
  return { A: Ad, B: Bd, re, im };
}

interface Ctl { A: Mat; B: Mat; C: number[]; D: [number, number] }
/** Observer, velocity PI and position P as one block: [qm, q] in, current command out (controller_ss in design.py). */
function controllerOf(f: Firmware, g: Gains): Ctl {
  const n = f.nx, N = f.c.N;
  const F = new Array<number>(n).fill(0); F[1] = -g.kpv; F[2] = -g.kpv * N * g.kpp;
  const G = new Array<number>(n).fill(0); G[1] = -1; G[2] = -N * g.kpp;
  const IL = zeros(n).map((r, i) => r.map((_, j) => (i === j ? 1 : 0) - (j === 0 ? f.L[i][0] : j === 2 ? f.L[i][1] : 0)));
  const Cx = mul([F], IL)[0], D = mul([F], f.L)[0] as [number, number], AIL = mul(f.Ad, IL), AL = mul(f.Ad, f.L), GIL = mul([G], IL)[0], GL = mul([G], f.L)[0];
  const A = zeros(n + 1), B = zeros(n + 1, 2);
  for (let i = 0; i < n; i++) { for (let j = 0; j < n; j++) A[i][j] = AIL[i][j] + f.Bd[i] * Cx[j]; A[i][n] = f.Bd[i]; for (const j of [0, 1]) B[i][j] = AL[i][j] + f.Bd[i] * D[j]; }
  for (let j = 0; j < n; j++) A[n][j] = g.kiv * TS * GIL[j];
  A[n][n] = 1; for (const j of [0, 1]) B[n][j] = g.kiv * TS * GL[j];
  return { A, B, C: [...Cx, 1], D };
}

export interface Margins { pm: number | null; w_gc: number | null; gm_up: number | null; gm_low: number | null; ms: number }
export interface Loop extends Margins { re: Float64Array; im: Float64Array }
/** The same definitions as metrics() in design.py: first gain crossover, smallest gain margin each way, peak of |1/(1+L)|. */
function margins(w: Float64Array, re: Float64Array, im: Float64Array): Margins {
  let ms = 0, pm: number | null = null, w_gc: number | null = null, up: number | null = null, low: number | null = null, lm0 = 0, p0 = 0;
  for (let i = 0; i < w.length; i++) {
    ms = Math.max(ms, 1 / Math.hypot(1 + re[i], im[i]));
    const lm = Math.log(Math.hypot(re[i], im[i])), p = (Math.atan2(-im[i], -re[i]) * 180) / Math.PI; // phase measured from -180
    if (i) {
      if (lm0 * lm < 0 && pm == null) { const f = lm0 / (lm0 - lm); pm = p0 + f * (p - p0); w_gc = w[i - 1] * (w[i] / w[i - 1]) ** f; }
      if (p0 * p < 0 && Math.abs(p0 - p) < 180) { const f = p0 / (p0 - p), g = ((lm0 + f * (lm - lm0)) * 20) / Math.LN10; if (g < 0) up = up == null ? -g : Math.min(up, -g); else low = low == null ? g : Math.min(low, g); }
    }
    lm0 = lm; p0 = p;
  }
  return { pm, w_gc, gm_up: up, gm_low: low, ms };
}
/** Largest closed-loop pole, by squaring the matrix until only the largest is left. */
function radius(p: PlantD, k: Ctl) {
  const n = p.A.length, m = k.A.length, M = zeros(n + m), y = [0, 2];
  for (let i = 0; i < n; i++) { for (let j = 0; j < n; j++) M[i][j] = p.A[i][j]; y.forEach((s, j) => { M[i][s] += p.B[i][0] * k.D[j]; }); for (let j = 0; j < m; j++) M[i][n + j] = p.B[i][0] * k.C[j]; }
  for (let i = 0; i < m; i++) { y.forEach((s, j) => { M[n + i][s] += k.B[i][j]; }); for (let j = 0; j < m; j++) M[n + i][n + j] = k.A[i][j]; }
  let X = M, log = 0; const K = 22;
  for (let i = 0; i < K; i++) { const s = norm(X); if (!(s > 0) || !Number.isFinite(s)) return s > 0 ? Infinity : 0; log = 2 * (log + Math.log(s)); X = X.map((r) => r.map((v) => v / s)); X = mul(X, X); }
  return Math.exp((log + Math.log(norm(X) || 1e-300)) / 2 ** K);
}

export interface Answer { nominal: Loop; corners: Loop[]; worst: Margins & { stable: boolean }; stable: boolean; ms: number }
/** One set per joint: the plants are worked out once, every change of a gain only touches the controller. */
export class LoopModel {
  readonly w: Float64Array;
  readonly count: number;
  private plants: PlantD[] = [];
  /** A quarter of a second of matrix work, done one joint at a time with the page drawn in between. Returns how to call it off. */
  static make(fw: Firmware, v: Values, rand: Ranges, ready: (m: LoopModel) => void): () => void {
    const m = new LoopModel(fw, v, rand), left = [v, ...cornersOf(v, rand)]; let t = 0;
    const next = () => { const p = left.shift(); if (!p) { ready(m); return; } m.plants.push(plantOf(p, m.w)); t = window.setTimeout(next, 8); };
    next();
    return () => clearTimeout(t);
  }
  private constructor(readonly fw: Firmware, v: Values, rand: Ranges, points = 380) {
    const a = -1.3, b = Math.log10((Math.PI / TS) * 0.995);
    // even steps on the log scale, and more where the delay winds the curve up near the sampling limit
    const top = 10 ** b, fine = Array.from({ length: 110 }, (_, i) => 600 + ((top - 600) * (i + 0.5)) / 110);
    this.w = Float64Array.from([...Array.from({ length: points }, (_, i) => 10 ** (a + ((b - a) * i) / (points - 1))), ...fine]).sort();
    this.count = cornersOf(v, rand).length;
  }
  solve(g: Gains, which: "cascade" | "velocity" = "cascade"): Answer {
    const t0 = performance.now(), k = controllerOf(this.fw, which === "velocity" ? { ...g, kpp: 0 } : g), n = this.w.length;
    const Kr = [new Float64Array(n), new Float64Array(n)], Ki = [new Float64Array(n), new Float64Array(n)];
    for (let i = 0; i < n; i++) {
      const [R, I] = resolvent(k.A, k.B, Math.cos(this.w[i] * TS), Math.sin(this.w[i] * TS));
      for (const j of [0, 1]) { let r = k.D[j], m = 0; for (let s = 0; s < k.C.length; s++) { r += k.C[s] * R[s][j]; m += k.C[s] * I[s][j]; } Kr[j][i] = r; Ki[j][i] = m; }
    }
    const all = this.plants.map((p) => {
      const re = new Float64Array(n), im = new Float64Array(n);
      for (const j of [0, 1]) for (let i = 0; i < n; i++) { re[i] -= Kr[j][i] * p.re[j][i] - Ki[j][i] * p.im[j][i]; im[i] -= Kr[j][i] * p.im[j][i] + Ki[j][i] * p.re[j][i]; }
      return { re, im, ...margins(this.w, re, im) };
    });
    const [nominal, ...corners] = all, low = (f: (m: Margins) => number | null) => corners.reduce<number | null>((a, m) => { const v = f(m); return v == null ? a : a == null ? v : Math.min(a, v); }, null);
    // with the position loop open the angle itself drifts freely: that pole sits at 1 and is not a fault, anything beyond it is
    const okay = (p: PlantD) => radius(p, k) < (which === "velocity" ? 1 + 1e-4 : 1 - 1e-9);
    return { nominal, corners, stable: okay(this.plants[0]), worst: { pm: low((m) => m.pm), gm_up: low((m) => m.gm_up), gm_low: low((m) => m.gm_low), ms: Math.max(...corners.map((m) => m.ms)), w_gc: null, stable: this.plants.slice(1).every(okay) }, ms: performance.now() - t0 };
  }
  bode(l: Loop) {
    const mag: number[] = [], ph: number[] = [];
    let last = 0;
    for (let i = 0; i < this.w.length; i++) {
      mag.push(20 * Math.log10(Math.hypot(l.re[i], l.im[i])));
      let p = (Math.atan2(l.im[i], l.re[i]) * 180) / Math.PI;
      if (i) p += 360 * Math.round((last - p) / 360); else if (p > 0) p -= 360;
      ph.push((last = p));
    }
    return { mag, ph };
  }
}
/** robust_plants() in design.py: payload times gear stiffness (9), and two with rotor inertia and torque constant. */
function cornersOf(v: Values, rand: Ranges): Values[] {
  const at = (k: string, i: 0 | 1) => v[k] * (rand[k]?.[i] ?? 1), out: Values[] = [];
  const span = (k: string) => (rand[k] ? [at(k, 0), v[k], at(k, 1)] : [v[k]]);
  for (const payload_m of span("payload_m")) for (const k_out of span("k_out")) out.push({ ...v, payload_m, k_out });
  for (const [a, b] of [[0, 1], [1, 0]] as const) out.push({ ...v, J_rotor: at("J_rotor", a), Kt: at("Kt", b), payload_m: at("payload_m", 0) });
  return out;
}
