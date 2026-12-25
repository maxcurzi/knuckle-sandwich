/** The live joint, and everything else that has to simulate one: races and step tests. Physics is the build's own core (WASM), 1 ms at a time.
 *  It runs here and not on the page so that neither a slow page nor an endless loop in somebody's control law can stop the other. */
import { loadCore, type Controller, type Core, type Pilot, type Sim } from "../../core";
import { Cascade, HeatGuard, Profile, type Firmware, type Gains } from "./law";
import { LAP_HZ, moving, type Job, type JointKind, type Lap, type Scenario } from "./scenarios";
import type { PlantFile } from "../../core";

export type DriverSpec =
  | { kind: "off" } | { kind: "cascade"; gains: Gains } | { kind: "code"; src: string }
  /** a policy file or the eight gains of the tuned classical controller, one per task */
  | { kind: "pilot"; track?: Controller; swingup?: Controller };
export type ToTwin =
  | { type: "init"; module: WebAssembly.Module; plant: PlantFile; fw: Firmware | null }
  | { type: "drive"; driver: DriverSpec } | { type: "job"; job: Job; target: number }
  | { type: "set"; values: Record<string, number> } | { type: "hand"; angle: number | null } | { type: "shove"; tau: number; seconds: number }
  | { type: "reset"; q: number; warm: number | null } | { type: "warm"; tw: number } | { type: "clear" }
  | { type: "gains"; gains: Gains }
  | { type: "tick"; dt: number; every: number }
  | { type: "race"; id: number; scenario: Scenario; joints: JointKind[]; who: { id: string; driver: DriverSpec }[] };
export const CH = ["t", "ref", "q", "w_ref", "w", "iq_ref", "iq", "limit", "tau_out", "tau_ext", "Tw", "Th", "tw_fw"] as const;
export interface Inner { th_ref: number; w_ref: number; w_cmd: number; i_ff: number; iq_unsat: number; iq_ref: number; q_hat: number; wm_hat: number; limit: number; why: number; hold: boolean }
export interface Frame { type: "frame"; state: Float64Array; samples: Float32Array; ref: number; hand: number; inner: Inner | null; fault: string; work: number; ticks: number }
export type FromTwin = Frame | { type: "ready" } | { type: "lawError"; message: string } | { type: "error"; message: string }
  | { type: "race"; id: number; laps: Record<string, Lap[]>; errors: Record<string, string>; ms: number };

const post = (m: FromTwin, move: Transferable[] = []) => (self as unknown as { postMessage(m: FromTwin, t: Transferable[]): void }).postMessage(m, move);
type Ref = [number, number, number];
interface Hands { act(ref: Ref, at: number): number; start(q: number, qm: number): void; go?(target: number): void; fault(): string; clear(): void; inner(): Inner | null; heatTo?(tw: number, th: number): void; gains?(g: Gains): void; tw(): number; limit(): number; free(): void }

let core: Core, plant: PlantFile, fw: Firmware | null = null, nominal: Record<string, number> = {};

/** One simulated joint with a direct view of its 16 signals. */
class Bench {
  readonly sim: Sim; readonly at: number; private view: Float64Array;
  constructor(over: Record<string, number> = {}) { this.sim = core.createSim(plant, over); this.at = core.x.kn_alloc(128); this.view = core.f64(this.at, 16); this.read(); }
  /** t qm wm q w iq vq Tw Th tau_out i_bus p_loss qm_meas q_meas w_est tau_grav */
  read() { core.x.kn_get(this.sim.ptr, this.at); if (this.view.buffer !== core.x.memory.buffer) this.view = core.f64(this.at, 16); return this.view; }
  step(iq: number, tau: number) { core.x.kn_step(this.sim.ptr, iq, tau, nominal.dt_ctrl); }
  warm(tw: number, th: number) {
    const s = this.read(), a = [s[3], s[1] / this.sim.params.ratio - s[3], s[2], s[4], s[5], tw, th];
    core.with([a], (p) => core.x.kn_set_state(this.sim.ptr, p));
  }
  free() { this.sim.free(); core.x.kn_dealloc(this.at, 128); }
}

/** A law written by hand: function body with s (what the sensors say), ref, mem (yours to keep) and p (the data sheet). */
type Law = (s: Record<string, number>, ref: { q: number; w: number; a: number }, mem: Record<string, unknown>, p: Record<string, number>) => unknown;
export function compile(src: string): Law { return new Function("s", "ref", "mem", "p", `"use strict";\n${src}\n;return typeof control === "function" ? control(s, ref, mem, p) : undefined;`) as Law; }

function driverOf(spec: DriverSpec, b: Bench, job: Job): Hands {
  const guard = () => (fw ? new HeatGuard(fw, nominal.T_amb) : null), none = () => "";
  const idle = { fault: none, clear() {}, inner: () => null, tw: () => NaN, limit: () => NaN, free() {}, start() {} };
  if (spec.kind === "cascade") {
    if (!fw) return { ...idle, act: () => 0 };
    const c = new Cascade(fw, { ...spec.gains });
    return {
      ...idle, start: (q, qm) => c.arm(qm, q), go: (t) => c.go(t), fault: () => c.fault, clear: () => { const s = b.read(); c.arm(s[12], s[13]); }, tw: () => c.heat.tw, limit: () => c.heat.limit, heatTo: (tw, th) => { c.heat.tw = tw; c.heat.th = th; }, gains: (g) => { c.g = { ...g }; },
      act: (ref) => { const s = b.read(); return c.tick(s[12], s[13], s[5], job === "follow" ? ref : undefined); },
      inner: () => ({ th_ref: c.move.th, w_ref: c.move.w, w_cmd: c.w_cmd, i_ff: c.i_ff, iq_unsat: c.i_unsat, iq_ref: c.iq, q_hat: c.q_hat, wm_hat: c.wm_hat, limit: c.heat.limit, why: c.heat.why, hold: c.hold }),
    };
  }
  if (spec.kind === "pilot") {
    const task = job === "swing" ? "swingup" : "track", ctrl = spec[task];
    if (!ctrl) return { ...idle, act: () => 0 };
    const p: Pilot = core.createPilot(task, plant, ctrl);
    return { ...idle, act: (r, at) => { b.read(); return core.x.kn_live_act(p.ptr, at, r[0], r[1], r[2]); }, free: () => p.free() };
  }
  if (spec.kind === "code") {
    const law = compile(spec.src), h = guard();
    let mem: Record<string, unknown> = {};
    const p = Object.freeze({ ...nominal }), top = nominal.i_peak;
    return {
      ...idle, start: () => { mem = {}; }, heatTo: (tw, th) => { if (h) { h.tw = tw; h.th = th; } }, tw: () => h?.tw ?? NaN, limit: () => h?.limit ?? top,
      act: (r) => {
        const s = b.read(), lim = h ? h.step(s[5]) : top;
        const u = law({ t: s[0], q: s[13], w: s[14], qm: s[12], iq: s[5], tw: h?.tw ?? nominal.T_amb, limit: lim }, { q: r[0], w: r[1], a: r[2] }, mem, p);
        if (typeof u !== "number" || !Number.isFinite(u)) throw new Error(u === undefined ? "control() returned nothing. It must return a current in ampere." : `control() returned ${String(u)}. It must return a finite number of ampere.`);
        return Math.max(-lim, Math.min(lim, u));
      },
    };
  }
  return { ...idle, act: () => 0 };
}
/** The turn count of a target nearest to where the arm is: nobody wants to unwind three turns. */
const near = (target: number, q: number) => target + 2 * Math.PI * Math.round((q - target) / (2 * Math.PI));

// ------------------------------------------------------------------ live
let live: Bench, hands: Hands, spec: DriverSpec = { kind: "off" }, job: Job = "go", target = 0, debt = 0, clock = 0, hand: number | null = null, shove = 0, shoveLeft = 0, sinceSample = 0;
const profile = new Profile();
let since = 0, centre = 0;
function take(next: DriverSpec) {
  const s = live.read();
  let h: Hands;
  try { h = driverOf(next, live, job); } catch (e) { post({ type: "lawError", message: say(e) }); return; }
  hands?.free(); hands = h; spec = next;
  hands.start(s[13], s[12]);
  profile.at(s[3]); profile.w = 0;
  aim();
}
function aim() {
  const q = live.read()[3];
  since = 0; centre = near(target, q);
  if (job !== "follow") { profile.target = centre; hands.go?.(job === "swing" ? near(Math.PI, q) : centre); }
}
function reference(): Ref {
  if (job === "swing") return [near(Math.PI, live.read()[3]), 0, 0];
  if (job === "follow") {
    // glide to the start of the moving target first, then ride on it
    if (Math.abs(profile.th - centre) > 1e-6 || profile.w) { profile.target = centre; profile.step(); return [profile.th, profile.w, profile.a]; }
    const r = moving(since, centre); since += nominal.dt_ctrl; return r;
  }
  if (spec.kind !== "cascade") profile.step();
  return [profile.th, profile.w, profile.a];
}
const HAND = { k: 14, d: 0.5, max: 5 };
function tick(dt: number, every: number) {
  const t0 = performance.now(), ts = nominal.dt_ctrl;
  debt += dt;
  const n = Math.floor(debt / ts + 1e-9); debt -= n * ts;
  const out = new Float32Array((Math.floor((n + sinceSample) / every) + 1) * CH.length);
  let k = 0, tau = 0, ref: Ref = [0, 0, 0], iq = 0;
  try {
    for (let i = 0; i < n; i++) {
      ref = reference();
      iq = hands.act(ref, live.at);
      const s = live.read();
      tau = hand == null ? 0 : Math.max(-HAND.max, Math.min(HAND.max, HAND.k * (hand - s[3]) - HAND.d * s[4]));
      if (shoveLeft > 0) { tau += shove; shoveLeft -= ts; }
      live.step(iq, tau); clock += ts;
      if (++sinceSample >= every) {
        sinceSample = 0;
        const x = live.read(), inn = spec.kind === "cascade" ? hands.inner() : null, lim = hands.limit();
        out.set([clock, inn && job !== "follow" ? inn.th_ref : ref[0], x[3], inn && job !== "follow" ? inn.w_ref : ref[1], x[4], iq, x[5], lim, x[9], tau, x[7], x[8], hands.tw()], k); k += CH.length;
      }
    }
  } catch (e) { spec = { kind: "off" }; hands.free(); hands = driverOf(spec, live, job); post({ type: "lawError", message: say(e) }); }
  const samples = out.slice(0, k), state = live.read().slice(), inner = hands.inner();
  post({ type: "frame", state, samples, ref: inner && job === "go" ? inner.th_ref : ref[0], hand: tau, inner, fault: hands.fault(), work: performance.now() - t0, ticks: n }, [samples.buffer, state.buffer]);
}
/** As if it had worked at that winding temperature for a long time: the housing sits where the two thermal resistances put it. */
function warm(tw: number) {
  const th = nominal.T_amb + ((tw - nominal.T_amb) * nominal.R_ha) / (nominal.R_ha + nominal.R_wh);
  live.warm(tw, th); hands.heatTo?.(tw, th);
}
const say = (e: unknown) => (e instanceof Error ? e.message : String(e));

// ------------------------------------------------------------------ races
function lap(d: DriverSpec, { over, nudge }: JointKind, sc: Scenario): Lap {
  let z = (nudge?.seed ?? 0) * 7919 + 1; const shake = nudge ? () => (((z = (z * 48271) % 2147483647) / 2147483647) * 2 - 1) * nudge.amp : () => 0;
  const b = new Bench(over), ts = nominal.dt_ctrl, n = Math.round(sc.seconds / ts), stride = Math.max(1, Math.round(1 / (sc.hz ?? LAP_HZ) / ts)), m = Math.floor(n / stride);
  const L: Lap = { q: new Float32Array(m), ref: new Float32Array(m), iq: new Float32Array(m), rms: 0, peak: 0, iqRms: 0, buzz: 0, tau: 0, ok: true, stand: null, fault: "" };
  // seed 1: the same start inside the play and the same sensor phases for everybody
  b.sim.reset(0, 0, 1);
  let h: Hands | null = null;
  try {
    h = driverOf(d, b, sc.job);
    for (let i = 0; i < 60; i++) b.step(0, 0);
    const s0 = b.read();
    h.start(s0[13], s0[12]);
    const pr = new Profile(); pr.at(s0[3]);
    if (sc.job === "swing") h.go?.(Math.PI);
    if (sc.job === "follow") pr.at(0);
    let last = 0, e2 = 0, i2 = 0, dq = 0, standing = -1;
    for (let i = 0; i < n; i++) {
      const t = i * ts;
      for (const [at, q] of sc.targets) if (Math.abs(t - at) < ts / 2) { pr.target = q; h.go?.(q); }
      let ref: Ref;
      if (sc.job === "go") { pr.step(); ref = [pr.th, pr.w, pr.a]; } else ref = sc.job === "follow" ? moving(t, 0) : [Math.PI, 0, 0];
      let iq = h.act(ref, b.at);
      if (sc.job === "swing") iq = Math.max(-nominal.i_cont, Math.min(nominal.i_cont, iq)); // the rule of this race
      let tau = 0; for (const [a, z, v] of sc.shoves) if (t >= a && t < z) tau = v;
      b.step(iq + shake(), tau);
      const s = b.read(), e = sc.job === "swing" ? Math.atan2(Math.sin(s[3] - Math.PI), Math.cos(s[3] - Math.PI)) : s[3] - ref[0];
      e2 += e * e; i2 += s[5] * s[5]; dq += Math.abs(iq - last); last = iq;
      L.peak = Math.max(L.peak, Math.abs(e)); L.tau = Math.max(L.tau, Math.abs(s[9]));
      if (Math.abs(e) < 0.2 && Math.abs(s[4]) < 1) { if (standing < 0) standing = t; } else standing = -1;
      if (i % stride === 0 && i / stride < m) { const k = i / stride; L.q[k] = s[3]; L.ref[k] = sc.job === "swing" ? s[3] - e : ref[0]; L.iq[k] = s[5]; }
    }
    L.rms = Math.sqrt(e2 / n); L.iqRms = Math.sqrt(i2 / n); L.buzz = dq / n; L.fault = h.fault();
    L.stand = sc.job === "swing" && standing >= 0 && standing <= sc.seconds - 1 ? standing : null;
    L.ok = !L.fault && (sc.job === "swing" ? L.stand != null : L.peak < 0.35);
  } finally { h?.free(); b.free(); }
  return L;
}

self.onmessage = async (ev: MessageEvent<ToTwin>) => {
  const m = ev.data;
  try {
    if (m.type === "init") {
      core = await loadCore(m.module); plant = m.plant; fw = m.fw;
      nominal = Object.fromEntries(Object.entries(plant.params).map(([k, v]) => [k, v.value]));
      live = new Bench(); hands = driverOf({ kind: "off" }, live, job);
      post({ type: "ready" });
    } else if (m.type === "race") {
      const t0 = performance.now(), laps: Record<string, Lap[]> = {}, errors: Record<string, string> = {};
      for (const w of m.who) try { laps[w.id] = m.joints.map((j) => lap(w.driver, j, m.scenario)); } catch (e) { errors[w.id] = say(e); }
      post({ type: "race", id: m.id, laps, errors, ms: performance.now() - t0 });
    }
    else if (!live) return;
    else if (m.type === "tick") tick(m.dt, m.every);
    else if (m.type === "drive") take(m.driver);
    else if (m.type === "job") { const swap = m.job !== job; job = m.job; target = m.target; if (swap) take(spec); else aim(); }
    else if (m.type === "set") for (const [k, v] of Object.entries(m.values)) live.sim.set(k, v);
    else if (m.type === "gains") { if (spec.kind === "cascade") { spec = { kind: "cascade", gains: m.gains }; hands.gains?.(m.gains); } }
    else if (m.type === "hand") hand = m.angle;
    else if (m.type === "shove") { shove = m.tau; shoveLeft = m.seconds; }
    else if (m.type === "clear") hands.clear();
    else if (m.type === "warm") warm(m.tw);
    else if (m.type === "reset") { const w = live.sim; w.reset(m.q, 0, 1); debt = 0; hand = null; shoveLeft = 0; take(spec); if (m.warm != null) warm(m.warm); }
  } catch (e) { post({ type: "error", message: say(e) }); }
};
