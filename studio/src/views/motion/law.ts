/** The firmware's cascade, line by line after firmware/core/kn_core.c, with every constant read from the same generated ctrl_gains.h
 *  the ESP32 build compiles. Fed with the inputs the compiled C got (four joints, 6 s each: a move, a shove, a move back), it asks for the same
 *  current to within 0.001 A in every tick, which is what 32-bit floats in the C explain. Left alone on the same simulated joint the two paths
 *  do part, by up to 5 mrad: one encoder count (1.5 mrad) flips earlier or later. The browser parts from itself just as far when its current is
 *  nudged by 0.0003 A, so that is the joint, not the law.
 *  Repeat it on any build: node studio/src/views/motion/check.mjs build/<design>/<variant>
 *  BOOST_W (the speed below which the integral gain is boosted) came later: a header without it means the older, fixed 0.05 rad/s.
 *  Left out on purpose: the vernier start-up, the serial protocol and the encoder-loss faults. They need hardware the twin does not have. */

export interface Gains { kpp: number; kpv: number; kiv: number }
export interface Firmware { c: Record<string, number>; Ad: number[][]; Bd: number[]; L: number[][]; nx: number }

/** `#define KN_X 1.0e0f` and the three observer arrays of ctrl_gains.h. Null when something the cascade needs is missing. */
export function readHeader(text: string): Firmware | null {
  const c: Record<string, number> = {};
  for (const m of text.matchAll(/^#define KN_(\w+)\s+([-+\d.eE]+)f?\s*$/gm)) c[m[1]] = Number(m[2]);
  const arr = (name: string) => {
    const m = new RegExp(`${name}(?:\\[\\d+\\])+\\s*=\\s*\\{([\\s\\S]*?)\\};`).exec(text);
    return m ? [...m[1].matchAll(/[-+]?\d[\d.]*(?:e[-+]?\d+)?(?=f)/gi)].map((x) => Number(x[0])) : [];
  };
  const nx = c.NX, A = arr("KN_OBS_AD"), B = arr("KN_OBS_BD"), G = arr("KN_OBS_L");
  const need = "N KT KPP KPV KIV DB WMAX_OUT FF_ACC FF_TC FF_B FF_W0 FF_G I_PEAK I_CONT I_HARD R_REF ALPHA_CU C_W R_WH C_H R_HA TW_MAX TH_MAX DERATE_W_K DERATE_H_K DRV_TAU_S T_REF T_AMB_DEFAULT MIS_BOUND STALL_TICKS KI_BOOST STICK_I STICK_E0 TS_S".split(" ");
  c.BOOST_W ??= 0.05;
  if (!nx || A.length !== nx * nx || B.length !== nx || G.length !== nx * 2 || need.some((k) => !Number.isFinite(c[k]))) return null;
  return { c, nx, Ad: Array.from({ length: nx }, (_, i) => A.slice(i * nx, (i + 1) * nx)), Bd: B, L: Array.from({ length: nx }, (_, i) => G.slice(i * 2, i * 2 + 2)) };
}
export const designedGains = (f: Firmware): Gains => ({ kpp: f.c.KPP, kpv: f.c.KPV, kiv: f.c.KIV });

const clamp = (x: number, lo: number, hi: number) => (x < lo ? lo : x > hi ? hi : x);
const dead = (e: number, d: number) => (e > d ? e - d : e < -d ? e + d : 0);
const ramp = (x: number, lo: number, hi: number) => (x <= lo ? 1 : x >= hi ? 0 : (hi - x) / (hi - lo));

/** Acceleration-limited move toward a target: traj_step() of the firmware. */
export class Profile {
  th = 0; w = 0; a = 0; target = 0;
  constructor(public vmax = 6, public amax = 40, readonly ts = 1e-3) {}
  at(q: number) { this.th = this.target = q; this.w = this.a = 0; }
  step() {
    const e = this.target - this.th, { amax: a, ts } = this;
    const vdes = clamp(Math.sqrt(2 * a * Math.abs(e)) * (e >= 0 ? 1 : -1), -this.vmax, this.vmax) * 0.95;
    const dv = clamp(vdes - this.w, -a * ts, a * ts), vn = this.w + dv;
    if (Math.abs(e) < 0.2e-3 && Math.abs(vn) < 2 * a * ts) { this.th = this.target; this.w = this.a = 0; return; }
    this.a = dv / ts; this.w = vn; this.th += vn * ts;
  }
}

/** The firmware's own idea of how hot it is, and the current it therefore allows (kn_thermal.c, limit_current). */
export class HeatGuard {
  tw: number; th: number; i2 = 0; limit = 0;
  /** 1 peak, 2 winding, 3 housing, 4 driver */
  why = 1;
  constructor(readonly f: Firmware, public amb = f.c.T_AMB_DEFAULT) { this.tw = this.th = amb; }
  step(iq: number) {
    const c = this.f.c, dt = c.TS_S, p = 1.5 * c.R_REF * (1 + c.ALPHA_CU * (this.tw - c.T_REF)) * iq * iq;
    const wh = (this.tw - this.th) / c.R_WH, ha = (this.th - this.amb) / c.R_HA;
    this.tw += (dt * (p - wh)) / c.C_W; this.th += (dt * (wh - ha)) / c.C_H;
    this.i2 += (dt * (iq * iq - this.i2)) / c.DRV_TAU_S;
    let lim = c.I_PEAK; this.why = 1;
    const s = Math.min(ramp(this.tw, c.TW_MAX - c.DERATE_W_K, c.TW_MAX), ramp(this.th, c.TH_MAX - c.DERATE_H_K, c.TH_MAX));
    if (s < 1) { lim *= s; this.why = this.tw > c.TW_MAX - c.DERATE_W_K ? 2 : 3; }
    if (this.i2 > c.I_CONT * c.I_CONT && lim > c.I_CONT) { lim = c.I_CONT; this.why = 4; }
    return (this.limit = lim);
  }
}

export const FAULT: Record<string, string> = {
  overcurrent: "The current went well above the peak limit.",
  winding: "The winding got hotter than its limit.",
  housing: "The housing got hotter than its limit.",
  driver: "The driver carried too much current for too long.",
  mismatch: "Motor and output encoder disagree by more than play and twist can explain.",
  stall: "Full current for 3 s and nothing moved.",
};

/** One joint's brain. Feed it what kn_get reports, once per millisecond. */
export class Cascade {
  readonly heat: HeatGuard;
  readonly move: Profile;
  g: Gains;
  private x: Float64Array; private xc: Float64Array;
  /** velocity-loop integrator, A */
  xi = 0;
  hold = false; fault = "";
  // everything the block diagram shows
  e = 0; w_cmd = 0; i_ff = 0; i_unsat = 0; iq = 0; q_hat = 0; wm_hat = 0; w_hat = 0;
  private nMis = 0; private nStall = 0; private nOc = 0;
  constructor(readonly f: Firmware, gains?: Gains) {
    this.g = gains ?? designedGains(f);
    this.heat = new HeatGuard(f); this.move = new Profile(6, 40, f.c.TS_S);
    this.x = new Float64Array(f.nx); this.xc = new Float64Array(f.nx);
  }
  /** kn_cmd_arm: hold where you are */
  arm(qm: number, q: number) {
    this.x.fill(0); this.x[0] = qm; this.x[2] = q;
    this.xi = this.iq = 0; this.move.at(q); this.fault = ""; this.nMis = this.nStall = this.nOc = 0;
  }
  /** kn_cmd_move */
  go(target: number) { this.move.target = target; }
  /** ref given: stream mode. Otherwise the move profile runs. Returns the current command, A. */
  tick(qm: number, q: number, iqMeas: number, ref?: readonly [number, number, number]): number {
    const { f, x, xc, g, move } = this, c = f.c, n = f.nx;
    const lim = this.heat.step(iqMeas);
    this.nOc = Math.abs(iqMeas) > 1.35 * c.I_PEAK || Math.abs(iqMeas) > c.I_HARD ? this.nOc + 1 : 0;
    this.nMis = Math.abs(qm / c.N - q) > c.MIS_BOUND ? this.nMis + 1 : 0;
    this.nStall = Math.abs(this.iq) >= 0.95 * this.heat.limit && lim > 0.5 && Math.abs(this.e) > 0.05 && Math.abs(x[1]) < 0.02 ? this.nStall + 1 : 0;
    if (!this.fault) this.fault = this.nOc >= 3 ? "overcurrent" : this.heat.tw > c.TW_MAX ? "winding" : this.heat.th > c.TH_MAX ? "housing" : this.heat.i2 > 1.5 * c.I_CONT * c.I_CONT ? "driver" : this.nMis >= 20 ? "mismatch" : this.nStall >= c.STALL_TICKS ? "stall" : "";
    // observer: correct with the two encoders
    const e0 = qm - x[0], e1 = q - x[2];
    for (let i = 0; i < n; i++) xc[i] = x[i] + f.L[i][0] * e0 + f.L[i][1] * e1;
    const qh = xc[2], wm = xc[1], w = xc[3];
    this.q_hat = qh; this.wm_hat = wm; this.w_hat = w;
    if (this.fault) { this.iq = this.xi = this.i_ff = this.i_unsat = 0; this.predict(0); return 0; }
    if (ref) { move.th = ref[0]; move.w = clamp(ref[1], -c.WMAX_OUT, c.WMAX_OUT); move.a = ref[2]; move.target = ref[0]; } else move.step();
    // position P with a dead zone of one encoder step
    const e = (this.e = move.th - qh), ed = dead(e, c.DB);
    const wc = (this.w_cmd = clamp(move.w + g.kpp * ed, -c.WMAX_OUT, c.WMAX_OUT));
    const hold = (this.hold = !ref && Math.abs(e) < 1.5 * c.DB && Math.abs(move.w) < 0.02 && Math.abs(w) < 0.05);
    const ew = c.N * wc - wm;
    let ff = c.FF_ACC * move.a + (c.FF_TC * clamp(move.w / c.FF_W0, -1, 1) + c.FF_B * move.w) / c.KT + (c.FF_G * Math.sin(qh)) / (c.N * c.KT);
    if (!hold) ff += c.STICK_I * clamp(ed / c.STICK_E0, -1, 1);
    this.i_ff = ff;
    const u = (this.i_unsat = g.kpv * ew + this.xi + ff), iq = clamp(u, -lim, lim);
    if (!hold) {
      let ki = g.kiv;
      if (Math.abs(w) < c.BOOST_W && Math.abs(move.w) < 0.02 && Math.abs(e) > c.DB) ki *= c.KI_BOOST;
      if (iq === u || (u > lim && ew < 0) || (u < -lim && ew > 0)) this.xi += ki * c.TS_S * ew;
      this.xi = clamp(this.xi, -lim, lim);
    }
    this.iq = iq;
    this.predict(iq);
    return iq;
  }
  private predict(iq: number) {
    const { f, x, xc } = this, n = f.nx;
    for (let i = 0; i < n; i++) { let a = f.Bd[i] * iq; const r = f.Ad[i]; for (let j = 0; j < n; j++) a += r[j] * xc[j]; x[i] = a; }
  }
}
