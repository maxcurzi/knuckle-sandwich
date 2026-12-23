/** The virtual joint. It speaks the real USB protocol (the bytes are the same as on a wire) but its physics is the Rust core compiled to WebAssembly
 *  and its controller is a plain PD loop written for this page. It is NOT the firmware: no firmware C runs here. Its friction, play and stiffness are
 *  quietly different from plant.json (that is the point: identification has something to find) and `truth` shows by how much, after the fact. */
import type { Core, PlantFile, Sim, State } from "../../core";
import { buildFrame, encodeTlm, f32, FAULTS, MAX_PAYLOAD, Parser, readF32, T, type Frame, type Tlm } from "./proto";
import type { Wire } from "./session";

export const TRUTH_SCALE: Record<string, number> = { tc_out: 1.8, ts_out: 1.8, b_out: 0.55, backlash: 1.6, k_out: 0.8 };
const clamp = (x: number, a: number, b: number) => Math.max(a, Math.min(b, x));
const KN_MODE = { IDLE: 0, POSITION: 1, VELOCITY: 3, TORQUE: 4 };

export class VirtualJoint implements Wire {
  onData: ((b: Uint8Array) => void) | null = null;
  readonly sim: Sim; readonly truth: Record<string, number>; readonly guess: Record<string, number>;
  speed = 1;
  private P: Record<string, number>; private parser = new Parser(); private timer = 0; private last = 0; private seq = 0;
  private state = 1; private mode = KN_MODE.IDLE; private fault = 0; private t = 0; private tlmAt = 0; private rateHz = 250;
  private ref = { p: 0, v: 0, tgt: 0, vmax: 1, amax: 2 }; private xi = 0; private iqRef = 0; private lim = 0;
  private id: null | { phase: number; step: number; k: number; q0: number; dir: number; iBreak: [number, number]; wCmd: number; useW: boolean; iqCmd: number; rampStart: number } = null;
  private hello: string; private name: string;

  constructor(core: Core, plant: PlantFile, opts: { speed?: number; name?: string } = {}) {
    this.guess = Object.fromEntries(Object.entries(plant.params).map(([k, v]) => [k, v.value]));
    this.truth = { ...this.guess };
    for (const [k, m] of Object.entries(TRUTH_SCALE)) if (this.guess[k] != null) this.truth[k] = this.guess[k] * m;
    this.sim = core.createSim(plant, this.truth);
    this.P = this.truth; this.speed = opts.speed ?? 1; this.name = opts.name ?? "Virtual joint";
    this.sim.reset(0.0, 0, 0);
    const g = this.guess, build = `virtual-${(Math.abs(Object.values(g).reduce((a, v, i) => a + v * (i + 1), 0)) * 1e6 >>> 0).toString(16)}`;
    this.hello = JSON.stringify({ proto: 1, fw: "virtual-browser", joint: `${this.name} (virtual)`, build, virtual: true, simulator: "knuckle physics core (WebAssembly) in this browser tab",
      tlm: { len: 60 }, modes: ["idle", "position", "stream", "velocity", "torque"], states: ["boot", "disarmed", "armed", "calibrating", "identifying", "fault"], faults: FAULTS,
      limits: { i_peak: g.i_peak, i_cont: g.i_cont, w_max: 8, tw_max: g.T_w_max, th_max: g.T_h_max, cmd_timeout_ms: 250, th_min: -1.5, th_max_rad: 1.5 }, encoders: { motor_bits: g.enc_motor_bits, output_bits: g.enc_out_bits }, can: { enabled: false } });
  }
  start() { this.last = performance.now(); this.timer = window.setInterval(() => this.tick(), 20); }
  close() { clearInterval(this.timer); this.sim.free(); }
  get wall() { return this.t; }

  // ---------------------------------------------------------------- the host talks to us
  write(bytes: Uint8Array) { for (const f of this.parser.feed(bytes)) this.handle(f); }
  private send(type: number, payload: Uint8Array = new Uint8Array(0)) { this.onData?.(buildFrame(type, this.seq++, payload)); }
  private ack(req: number, err = 0) { if (err === 0) this.send(T.ACK, Uint8Array.of(req)); else this.send(T.NAK, Uint8Array.of(req, err)); }
  private handle(f: Frame) {
    const s = this.sim.get(), p = f.payload;
    switch (f.type) {
      case T.HELLO: this.send(T.HELLO_R, new TextEncoder().encode(this.hello)); break;
      case T.ARM: if (this.state !== 1) return this.ack(f.type, 1); this.state = 2; this.mode = KN_MODE.POSITION; this.ref = { ...this.ref, p: s.q_meas, v: 0, tgt: s.q_meas }; this.xi = 0; this.ack(f.type); break;
      case T.DISARM: this.state = this.fault ? 5 : 1; this.mode = KN_MODE.IDLE; this.id = null; this.iqRef = 0; this.ack(f.type); break;
      case T.CLEAR: if (this.sim.get().Tw > this.P.T_w_max - 5) return this.ack(f.type, 3); this.fault = 0; this.state = 1; this.ack(f.type); break;
      case T.MOVE: {
        if (this.state !== 2) return this.ack(f.type, 1);
        const th = readF32(p, 0), vmax = readF32(p, 4), amax = readF32(p, 8);
        if (!(Math.abs(th) <= 1.5) || !(vmax > 0 && vmax <= 8) || !(amax > 0 && amax <= 60)) return this.ack(f.type, 2);
        this.mode = KN_MODE.POSITION; this.ref.tgt = th; this.ref.vmax = vmax; this.ref.amax = amax; this.ack(f.type); break; }
      case T.IDLE: if (this.state !== 2) return this.ack(f.type, 1); this.mode = KN_MODE.IDLE; this.ack(f.type); break;
      case T.TLM_CFG: { const hz = p[0] | (p[1] << 8); if (hz > 1000) return this.ack(f.type, 2); this.rateHz = hz; this.ack(f.type); break; }
      case T.ZERO: case T.ALIGN: case T.SAVE: if (this.state !== 1 && f.type !== T.SAVE) return this.ack(f.type, 1); this.ack(f.type); break;   // nothing to do on a simulation
      case T.IDENT: {
        if (this.state !== 2) return this.ack(f.type, 1);
        this.id = { phase: 1, step: 0, k: 0, q0: s.q_meas, dir: 1, iBreak: [0, 0], wCmd: 0, useW: false, iqCmd: 0, rampStart: 0 }; this.state = 4; this.ack(f.type); break; }
      case T.HEARTBEAT: this.ack(f.type); break;
      case T.REBOOT: this.state = 1; this.mode = KN_MODE.IDLE; this.fault = 0; this.ack(f.type); break;
      default: this.ack(f.type, 5);
    }
  }
  /** Reading helper for tests. */
  get armed() { return this.state === 2; }

  // ---------------------------------------------------------------- time
  private tick() {
    const now = performance.now(), dt = Math.min(0.1, (now - this.last) / 1000) * this.speed; this.last = now;
    const dtc = this.P.dt_ctrl, n = Math.min(4000, Math.floor(dt / dtc + 0.5));
    for (let i = 0; i < n; i++) this.step(dtc);
  }
  /** Advance by one control period. Public so a test can run it faster than the clock. */
  step(dtc: number) {
    const s = this.sim.get();
    let iq = 0;
    if (this.state === 2 || this.state === 4) iq = this.control(s, dtc);
    if (s.Tw > this.P.T_w_max && this.state >= 2 && this.state <= 4) { this.fault |= 1 << 1; this.state = 5; this.mode = KN_MODE.IDLE; this.id = null; iq = 0; }
    this.iqRef = iq; this.sim.step(iq, 0); this.t += dtc;
    if (this.rateHz > 0 && this.t - this.tlmAt >= 1 / this.rateHz - 1e-9) { this.tlmAt = this.t; this.emit(this.sim.get()); }
  }
  private gravFF(s: State) { return -s.tau_grav / (this.P.ratio * this.P.Kt); }
  private jtot() { const P = this.P; return P.J_out + P.arm_J + P.payload_m * P.arm_l ** 2 + P.J_rotor * P.ratio ** 2; }
  private control(s: State, dt: number): number {
    const P = this.P, nk = P.ratio * P.Kt, wn = 18, J = this.jtot();
    this.lim = s.Tw > P.T_w_max - 15 ? P.i_cont : P.i_peak;
    if (this.state === 4 && this.id) return this.identTick(s, dt);
    if (this.mode === KN_MODE.IDLE) { this.xi = 0; return 0; }
    // reference profile
    const r = this.ref, e0 = r.tgt - r.p, stop = (r.v * Math.abs(r.v)) / (2 * r.amax);
    const acc = e0 - stop > 0 ? r.amax : -r.amax;
    if (Math.abs(e0) < 1e-4 && Math.abs(r.v) < 0.02) { r.p = r.tgt; r.v = 0; } else { r.v = clamp(r.v + acc * dt, -r.vmax, r.vmax); r.p += r.v * dt; }
    const e = r.p - s.q_meas, ev = r.v - s.w_est;
    this.xi = clamp(this.xi + 6 * e * dt, -0.8, 0.8);
    const tau = J * (wn * wn * e + 2 * wn * ev);
    return clamp(tau / nk + this.xi + this.gravFF(s), -this.lim, this.lim);
  }
  /** The identification routine of firmware/core/kn_ident.c, rewritten here: breakaway ramps, velocity stairs, multisine. */
  private identTick(s: State, dt: number): number {
    const id = this.id!, P = this.P, nk = P.ratio * P.Kt, grav = this.gravFF(s), J = this.jtot();
    id.k++; id.useW = false; const t = id.k * dt;
    let iq = 0;
    if (id.phase === 1) {
      if (id.step === 0 || id.step === 2) {
        const dir = id.step === 0 ? 1 : -1, ramp = 0.5 * t; iq = grav + dir * ramp;
        if (Math.abs(s.w_est) > 0.03 || Math.abs(s.q_meas - id.q0) > 0.05 || ramp > P.i_cont) { id.iBreak[id.step === 0 ? 0 : 1] = dir * ramp; id.step++; id.k = 0; }
      } else { iq = grav + 1.2 * (id.q0 - s.q_meas) - 0.15 * s.w_est; if (id.k > 1500) { id.step++; id.k = 0; } }
      if (id.step >= 4) { id.phase = 2; id.step = 0; id.k = 0; id.dir = 1; }
    } else if (id.phase === 2) {
      const speeds = [0.3, 0.6, 1.2, 2.4];
      if (Math.abs(s.q_meas - id.q0) > 0.6 && (s.q_meas - id.q0) * id.dir > 0) id.dir = -id.dir;
      const w = id.dir * speeds[id.step]; iq = grav + ((J * 25) / nk) * (w - s.w_est);
      if (id.k > 4000) { id.step++; id.k = 0; id.dir = -id.dir; }
      if (id.step >= 4) { id.phase = 4; id.step = 0; id.k = 0; }
    } else if (id.phase === 4) {
      const dither = (0.4 * (Math.sin(2 * Math.PI * 1.7 * t) + Math.sin(2 * Math.PI * 3.1 * t) + Math.sin(2 * Math.PI * 5.3 * t))) / 3;
      iq = grav + 4 * (id.q0 - s.q_meas) - 0.15 * s.w_est + dither;
      if (id.k > 10000) id.phase = 6;
    }
    if (id.phase === 6) { this.state = 2; this.mode = KN_MODE.POSITION; this.ref = { ...this.ref, p: s.q_meas, v: 0, tgt: id.q0 }; this.xi = 0; this.id = null; return 0; }
    return clamp(iq, -this.lim, this.lim);
  }
  private emit(s: State) {
    const P = this.P, tl: Tlm = {
      t_us: Math.round(this.t * 1e6) >>> 0, state: this.state, mode: this.mode, fault: this.fault, flags: (Math.abs(s.w_est) < 0.01 ? 1 : 0) | 2, limit: s.Tw > P.T_w_max - 15 ? 2 : 0, ident: this.id ? this.id.phase : 0,
      q: s.q_meas, qm: s.qm_meas, q_hat: s.q_meas, w_hat: s.w_est, wm_hat: s.wm, iq: s.iq, iq_ref: this.iqRef, th_ref: this.state === 2 ? this.ref.p : this.state === 4 ? s.q_meas : 0, tw: s.Tw, th: s.Th, vbus: P.v_bus, d_hat: 0,
    };
    this.send(T.TLM, encodeTlm(tl));
  }
}
void f32; void MAX_PAYLOAD;
