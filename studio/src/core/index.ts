// The physics core in the browser: one joint in real time, thousands of joints learning, and exams for controllers.
// Same Rust source as the native library and the FMU (core/src). See README.md next to this file.

export type Task = 'swingup' | 'track';
/** plant.json as written by the plant stage, or plain numbers. */
export type PlantFile = { params: Record<string, { value: number; rand?: [number, number] | null }> };
export type Plant = PlantFile | Record<string, number>;

/** One instant of the joint. Angles in rad (0 = arm hanging down, pi = upright), temperatures in degC, torques in Nm. */
export interface State {
  t: number; qm: number; wm: number; q: number; w: number; iq: number; vq: number; Tw: number; Th: number;
  tau_out: number; i_bus: number; p_loss: number; qm_meas: number; q_meas: number; w_est: number; tau_grav: number;
}
export interface PolicyFile {
  task: Task; rate_hz: number; obs: { name: string; scale: number }[]; layers: { W: number[][]; b: number[] }[];
  /** W[output][input], so y = W x + b. */
  W_layout: 'out_in';
  activation: 'tanh'; action: 'iq_ref'; action_scale: number;
  metrics?: Record<string, unknown>; curve?: unknown;
}
/** A learned policy, raw weights from a trainer, or the eight gains of the classical controller. */
export type Controller = PolicyFile | Float32Array | { gains: number[] };
export interface Stats {
  iter: number; samples: number; reward: number; good: number; episodes: number;
  kl: number; lr: number; log_std: number; loss_pi: number; loss_v: number;
}
export interface TrainerOptions {
  task: Task; plant: Plant; envs?: number; seed?: number;
  /** Any of HYPER_NAMES; the defaults are the ones the build uses. */
  hyper?: Partial<Record<(typeof HYPER_NAMES)[number], number>>;
}
export interface Exam {
  episodes: number;
  /** One Float64Array per score, one entry per episode. */
  scores: Record<(typeof SCORE_NAMES)[number], Float64Array>;
  success: number; rms_median: number; rms_p95: number; rms_worst: number;
}

const PLANT_KEYS = ('v_bus i_peak i_cont R L Kt pole_pairs J_rotor b_rotor tc_rotor alpha_cu ratio eta tc_out ts_out vs_stribeck b_out ' +
  'backlash k_out c_out J_out arm_m arm_l arm_J payload_m g C_w R_wh C_h R_ha T_amb T_w_max T_h_max enc_motor_bits enc_out_bits enc_delay dt_ctrl').split(' ');
const EXTRA: Record<string, number> = { i_loop_hz: 300, w_filter_s: 0.002, R_ext: 0, enc_motor_err: 0, enc_out_err: 0, enc_out_turns: 3 };
const KEYS = [...PLANT_KEYS, ...Object.keys(EXTRA)];
export const SIGNALS = 't qm wm q w iq vq Tw Th tau_out i_bus p_loss qm_meas q_meas w_est tau_grav'.split(' ') as (keyof State)[];
export const OBS = ['cos_q', 'sin_q', 'w', 'q_err', 'w_ref', 'iq_prev', 'tw_norm', 'qm_lag'] as const;
export const HYPER_NAMES = ['lr', 'gamma', 'lam', 'clip', 'entropy', 'epochs', 'minibatches', 'horizon', 'kl', 'vf_lr', 'log_std0', 'log_std_min', 'grad_clip', 'plan'] as const;
export const SCORE_NAMES = ['success', 'rms_err', 'max_err', 'settle_s', 'rms_iq', 'max_iq', 'mean_abs_diq', 'max_w', 'tw_max', 'tw_est_err', 'reward',
  'grav_nm', 'tc_nm', 'play_rad', 'kt', 'load_loss'] as const;
const TASK_ID: Record<Task, number> = { swingup: 0, track: 1 };
const HIDDEN = 32;

type Fn = (...a: number[]) => number;
type Exports = Record<string, Fn> & { memory: WebAssembly.Memory };

/** What an exam episode asked for. `move` false: three sine waves; true: one smooth move of `move_rad`. `push_nm`: the largest push from outside, signed, 0 for none, starting at `push_s`. */
export interface EpisodeKind { move: boolean; move_rad: number; push_nm: number; push_s: number }

/** Load the core. No argument: the wasm file next to this module (works with any base path and inside workers). */
export async function loadCore(source?: string | URL | BufferSource | WebAssembly.Module): Promise<Core> {
  let module: WebAssembly.Module;
  if (source instanceof WebAssembly.Module) module = source;
  else if (source instanceof ArrayBuffer || ArrayBuffer.isView(source)) module = await WebAssembly.compile(source as BufferSource);
  else {
    const r = await fetch(source ?? new URL('./knuckle_core.wasm', import.meta.url));
    if (!r.ok) throw new Error(`physics core not found (${r.status})`);
    module = await WebAssembly.compile(await r.arrayBuffer());
  }
  return new Core(module, (await WebAssembly.instantiate(module, {})).exports as unknown as Exports);
}

const values = (p: Plant): Record<string, number> => {
  const src = (p as PlantFile).params ?? p;
  const out: Record<string, number> = { ...EXTRA };
  for (const [k, v] of Object.entries(src)) out[k] = typeof v === 'number' ? v : (v as { value: number }).value;
  return out;
};
const vector = (p: Record<string, number>): number[] => KEYS.map((k) => {
  if (!Number.isFinite(p[k])) throw new Error(`plant parameter missing: ${k}`);
  return p[k];
});
const ranges = (p: Plant): [number[], number[]] => {
  const src = (p as PlantFile).params;
  const r = KEYS.map((k) => src?.[k]?.rand ?? [1, 1]);
  return [r.map((x) => x[0]), r.map((x) => x[1])];
};

export class Core {
  /** Send this to a worker and pass it to loadCore there: no second download. */
  readonly module: WebAssembly.Module;
  readonly x: Exports;
  constructor(module: WebAssembly.Module, x: Exports) { this.module = module; this.x = x; }

  // Memory may move whenever the core allocates, so views are made fresh each time.
  f64(ptr: number, n: number) { return new Float64Array(this.x.memory.buffer, ptr, n); }
  f32(ptr: number, n: number) { return new Float32Array(this.x.memory.buffer, ptr, n); }
  /** Copy arrays in, run `f` with their addresses, free them again. null stays a null pointer. */
  with<T>(arrays: (ArrayLike<number> | null)[], f: (...ptr: number[]) => T): T {
    const at = arrays.map((a) => {
      if (!a) return [0, 0];
      const single = a instanceof Float32Array, bytes = a.length * (single ? 4 : 8);
      const p = this.x.kn_alloc(bytes);
      if (!p) throw new Error('out of memory');
      return [p, bytes];
    });
    arrays.forEach((a, i) => { if (a) (a instanceof Float32Array ? this.f32(at[i][0], a.length) : this.f64(at[i][0], a.length)).set(a); });
    try { return f(...at.map((x) => x[0])); } finally { for (const [p, n] of at) if (p) this.x.kn_dealloc(p, n); }
  }

  /** One joint with fine physics (f64, 20 us steps): about 100 times faster than real time in a browser. */
  createSim(plant: Plant, override: Record<string, number> = {}): Sim { return new Sim(this, { ...values(plant), ...override }); }
  /** A controller for one joint, exactly as the firmware runs it. `plant` is its data sheet. */
  createPilot(task: Task, plant: Plant, ctrl: Controller): Pilot { return new Pilot(this, task, values(plant), ctrl); }
  /** PPO on many joints. Use it inside a worker (see startTraining in train.ts). */
  createTrainer(o: TrainerOptions): Trainer { return new Trainer(this, o); }

  /** Score a controller on randomised episodes. Same seed = same joints and trajectories, so two controllers compare fairly.
   *  `fine` uses the reference physics instead of the training physics (about 15 times slower). */
  evaluate(o: { task: Task; plant: Plant; ctrl: Controller; episodes?: number; seed?: number; seconds?: number; fine?: boolean }): Exam {
    const n = Math.ceil((o.episodes ?? 256) / 64) * 64, m = SCORE_NAMES.length;
    const [lo, hi] = ranges(o.plant), { weights, gains } = control(o.ctrl);
    const out = this.with([vector(values(o.plant)), lo, hi, weights, gains, new Float64Array(n * m)], (p, a, b, w, g, r) => {
      const got = this.x.kn_exam(p, a, b, KEYS.length, TASK_ID[o.task], 0, n, o.seed ?? 1, o.seconds ?? (o.task === 'swingup' ? 8 : 10), o.fine ? 1 : 0, 1, w, g, r);
      if (got !== n) throw new Error('the core rejected this exam');
      return this.f64(r, n * m).slice();
    });
    const scores = Object.fromEntries(SCORE_NAMES.map((k, j) => [k, Float64Array.from({ length: n }, (_, i) => out[i * m + j])])) as Exam['scores'];
    const rms = scores.rms_err.slice().sort();
    return { episodes: n, scores, success: scores.success.reduce((a, b) => a + b, 0) / n, rms_median: rms[n >> 1], rms_p95: rms[Math.floor(n * 0.95)], rms_worst: rms[n - 1] };
  }

  /** What happened in each episode of `evaluate` with the same task, plant, number and seed. Swing-up episodes have neither moves nor pushes. */
  kinds(o: { task: Task; plant: Plant; episodes?: number; seed?: number }): EpisodeKind[] {
    const n = Math.ceil((o.episodes ?? 256) / 64) * 64, [lo, hi] = ranges(o.plant);
    const v = this.with([vector(values(o.plant)), lo, hi, new Float64Array(n * 4)], (p, a, b, r) => {
      if (this.x.kn_exam_kinds(p, a, b, KEYS.length, TASK_ID[o.task], n, o.seed ?? 1, r) !== n) throw new Error('the core rejected this exam');
      return this.f64(r, n * 4).slice();
    });
    return Array.from({ length: n }, (_, i) => ({ move: v[i * 4] > 0, move_rad: v[i * 4 + 1], push_nm: v[i * 4 + 2], push_s: v[i * 4 + 3] }));
  }
}

export class Sim {
  readonly params: Record<string, number>;
  readonly ptr: number;
  private core: Core;
  private out: number;
  private debt = 0;
  constructor(core: Core, params: Record<string, number>) {
    this.core = core;
    this.params = params;
    this.ptr = core.with([vector(params)], (p) => core.x.kn_new(p, KEYS.length));
    if (!this.ptr) throw new Error('the core rejected these parameters');
    this.out = core.x.kn_alloc(16 * 8);
  }
  /** Seed 0: gear centred in its play. Others draw the start inside the play and the sensor phases. */
  reset(q = 0, w = 0, seed = 0) { this.core.x.kn_reset32(this.ptr, q, w, seed); this.debt = 0; }
  /** One control period (1 ms) with a current in ampere, optional torque on the arm from outside. */
  step(iq: number, tauExt = 0) { this.core.x.kn_step(this.ptr, iq, tauExt, this.params.dt_ctrl); }
  /** Keep up with the clock: simulate `seconds` of wall time (capped at 0.1 s, so a hidden tab does not catch up in a rush). */
  advance(seconds: number, drive: { iq?: number; pilot?: Pilot; ref?: [number, number, number]; tauExt?: number } = {}) {
    this.debt += Math.min(seconds, 0.1);
    const n = Math.floor(this.debt / this.params.dt_ctrl);
    this.debt -= n * this.params.dt_ctrl;
    const [q, w, a] = drive.ref ?? [0, 0, 0];
    if (drive.pilot) this.core.x.kn_live_run(drive.pilot.ptr, this.ptr, n, q, w, a, drive.tauExt ?? 0);
    else for (let i = 0; i < n; i++) this.step(drive.iq ?? 0, drive.tauExt);
    return n;
  }
  get(): State {
    this.core.x.kn_get(this.ptr, this.out);
    const v = this.core.f64(this.out, 16);
    return Object.fromEntries(SIGNALS.map((k, i) => [k, v[i]])) as unknown as State;
  }
  /** Change a parameter while running: payload, friction, wear. */
  set(key: string, value: number) {
    const i = KEYS.indexOf(key);
    if (i < 0 || !this.core.x.kn_set_param(this.ptr, i, value)) throw new Error(`the core rejected ${key} = ${value}`);
    this.params[key] = value;
  }
  free() { this.core.x.kn_free(this.ptr); this.core.x.kn_dealloc(this.out, 16 * 8); }
}

export class Pilot {
  readonly ptr: number;
  private core: Core;
  constructor(core: Core, task: Task, params: Record<string, number>, ctrl: Controller) {
    const { weights, gains } = control(ctrl);
    this.core = core;
    this.ptr = core.with([vector(params), weights, gains], (p, w, g) => core.x.kn_live_new(p, KEYS.length, TASK_ID[task], w, g));
    if (!this.ptr) throw new Error('the core rejected this controller');
  }
  reset() { this.core.x.kn_live_reset(this.ptr); }
  free() { this.core.x.kn_live_free(this.ptr); }
}

export class Trainer {
  readonly envs: number;
  readonly horizon: number;
  readonly task: Task;
  readonly rateHz: number;
  readonly actionScale: number;
  readonly scale: number[];
  private core: Core;
  private ptr: number;
  private out: number;
  constructor(core: Core, o: TrainerOptions) {
    this.core = core;
    this.task = o.task;
    const p = vector(values(o.plant)), [lo, hi] = ranges(o.plant), h = HYPER_NAMES.map((k) => o.hyper?.[k] ?? NaN);
    this.ptr = core.with([p, lo, hi, h], (a, b, c, d) => core.x.kn_tr_new(a, b, c, KEYS.length, TASK_ID[o.task], o.envs ?? 1024, o.seed ?? 0, 1, d, 0));
    if (!this.ptr) throw new Error('the core rejected this training problem');
    const t = core.with([p, lo, hi, new Float64Array(14)], (a, b, c, r) => { core.x.kn_task(a, b, c, KEYS.length, TASK_ID[o.task], r); return Array.from(core.f64(r, 14)); });
    this.rateHz = t[0];
    this.actionScale = t[1];
    this.scale = t.slice(6);
    this.envs = core.x.kn_tr_envs(this.ptr);
    this.horizon = core.x.kn_tr_horizon(this.ptr);
    this.out = core.x.kn_alloc(10 * 8);
  }
  /** Work for about `ms` milliseconds. `finished` counts the iterations completed in this call; stats and angles change only then. */
  step(ms: number): Stats & { finished: number } {
    const end = performance.now() + ms;
    let finished = 0;
    do { if (this.core.x.kn_tr_tick(this.ptr) === 2) finished++; } while (performance.now() < end);
    return { ...this.stats(), finished };
  }
  /** Exactly one iteration, however long it takes. */
  iterate(): Stats { while (this.core.x.kn_tr_tick(this.ptr) !== 2); return this.stats(); }
  stats(): Stats {
    this.core.x.kn_tr_stats(this.ptr, this.out);
    const [iter, samples, reward, good, episodes, kl, lr, log_std, loss_pi, loss_v] = this.core.f64(this.out, 10);
    return { iter, samples, reward, good, episodes, kl, lr, log_std, loss_pi, loss_v };
  }
  /** Output angle of every joint at every step of the last rollout: `[step * envs + joint]`, a copy you may transfer. */
  angles(): Float32Array { return this.core.f32(this.core.x.kn_tr_q(this.ptr), this.envs * this.horizon).slice(); }
  /** The angle each joint should have at those steps (pi for swing-up). */
  targets(): Float32Array { return this.core.f32(this.core.x.kn_tr_ref(this.ptr), this.envs * this.horizon).slice(); }
  weights(): Float32Array {
    return this.core.with([new Float32Array(this.core.x.kn_policy_len())], (w) => { const n = this.core.x.kn_tr_policy(this.ptr, w); return this.core.f32(w, n).slice(); });
  }
  exportPolicy(): PolicyFile { return toPolicy(this.task, this.weights(), this.rateHz, this.actionScale, this.scale); }
  free() { this.core.x.kn_tr_free(this.ptr); this.core.x.kn_dealloc(this.out, 10 * 8); }
}

/** Weights in the core's order -> policy file. Inputs the task does not use are left out. */
export function toPolicy(task: Task, w: Float32Array, rateHz: number, actionScale: number, scale: number[]): PolicyFile {
  const n = OBS.length, use = scale.map((s, i) => (s ? i : -1)).filter((i) => i >= 0);
  let k = 0;
  const take = (len: number) => Array.from(w.subarray(k, (k += len)));
  const rows = (r: number, c: number) => Array.from({ length: r }, () => take(c));
  const l1 = { W: rows(HIDDEN, n).map((r) => use.map((i) => r[i])), b: take(HIDDEN) };
  const l2 = { W: rows(HIDDEN, HIDDEN), b: take(HIDDEN) };
  const l3 = { W: rows(1, HIDDEN), b: take(1) };
  return { task, rate_hz: rateHz, obs: use.map((i) => ({ name: OBS[i], scale: scale[i] })), layers: [l1, l2, l3], W_layout: 'out_in', activation: 'tanh', action: 'iq_ref', action_scale: actionScale };
}
function control(c: Controller): { weights: Float32Array | null; gains: number[] | null } {
  if (c instanceof Float32Array) return { weights: c, gains: null };
  if ('gains' in c) return { weights: null, gains: c.gains };
  const n = OBS.length, at = c.obs.map((o) => (OBS as readonly string[]).indexOf(o.name));
  if (at.some((i) => i < 0) || c.layers.length !== 3 || c.layers[0].W.length !== HIDDEN) throw new Error('this policy does not fit the core (needs 32-32 tanh and the known inputs)');
  const first = c.layers[0].W.flatMap((r) => { const full = new Array<number>(n).fill(0); r.forEach((v, j) => { full[at[j]] = v; }); return full; });
  return { weights: Float32Array.from([...first, ...c.layers[0].b, ...c.layers.slice(1).flatMap((l) => [...l.W.flat(), ...l.b])]), gains: null };
}
