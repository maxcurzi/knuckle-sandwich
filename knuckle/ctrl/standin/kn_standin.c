/* STAND-IN PLANT, NOT THE PHYSICS CORE.
 * Implements the same C ABI as core/target/release/libknuckle_core.so (kn_new / kn_free / kn_reset / kn_step /
 * kn_step_v / kn_get) following docs/ARCHITECTURE.md, so the controller, the identification and the tests can be
 * developed before the Rust core exists. knuckle/ctrl/simlib.py prefers the real library whenever it is present
 * and labels every result with the library that produced it. Numbers from this file are never release evidence.
 * Fixed-step, double precision, 50 us sub-steps, noise free (the seed is ignored). */
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <stddef.h>

#define NP 40
enum { v_bus, i_peak, i_cont, R, L, Kt, pole_pairs, J_rotor, b_rotor, tc_rotor, alpha_cu, ratio, eta, tc_out, ts_out,
       vs_stribeck, b_out, backlash, k_out, c_out, J_out, arm_m, arm_l, arm_J, payload_m, g, C_w, R_wh, C_h, R_ha, T_amb,
       T_w_max, T_h_max, enc_motor_bits, enc_out_bits, enc_delay, dt_ctrl, NKEYS };
/* the parameter order is the schema order (PLANT_KEYS); the loader checks it through this string */
const char *kn_standin_keys(void) { return "v_bus i_peak i_cont R L Kt pole_pairs J_rotor b_rotor tc_rotor alpha_cu ratio eta tc_out ts_out vs_stribeck b_out backlash k_out c_out J_out arm_m arm_l arm_J payload_m g C_w R_wh C_h R_ha T_amb T_w_max T_h_max enc_motor_bits enc_out_bits enc_delay dt_ctrl"; }

typedef struct {
  double p[NP];
  double t, qm, wm, q, w, iq, vq, Tw, Th, tau_out, i_bus, p_loss, xi;
  double qm_meas, q_meas, q_meas_prev, w_est;
} Sim;

static double clampd(double x, double lo, double hi) { return x < lo ? lo : (x > hi ? hi : x); }

/* the plant-key order is fixed by the schema; this table is the schema order, checked by the Python loader */
Sim *kn_new(const double *params, size_t n) {
  if (n != NKEYS) return NULL;
  Sim *s = calloc(1, sizeof(Sim));
  for (size_t i = 0; i < n; i++) s->p[i] = params[i];
  s->Tw = s->Th = s->p[T_amb];
  return s;
}
void kn_free(Sim *s) { free(s); }
void kn_reset(Sim *s, double q, double w, uint64_t seed) {
  (void)seed;
  double Ta = s->p[T_amb];
  memset(&s->t, 0, sizeof(*s) - offsetof(Sim, t));
  s->q = q; s->w = w; s->qm = q * s->p[ratio]; s->wm = w * s->p[ratio];
  s->Tw = s->Th = Ta;
  s->q_meas = s->q_meas_prev = q;
}

/* stick/slip friction that can only stop motion: returns new velocity */
static double apply_friction(double v, double free_dv_sign_hint, double net_torque, double Jinertia, double dt, double fric_mag) {
  (void)free_dv_sign_hint;
  double v_free = v + dt * net_torque / Jinertia;
  double dv = dt * fric_mag / Jinertia;
  if (v == 0.0) {
    if (fabs(net_torque) <= fric_mag) return 0.0;
    return v_free - copysign(dv, net_torque);
  }
  double sgn = v > 0 ? 1.0 : -1.0;
  double v_new = v_free - sgn * dv;
  if (v_new * sgn <= 0.0) return 0.0;          /* friction stops the motion, never reverses it */
  return v_new;
}

static void substep(Sim *s, double iq_ref, double tau_ext, double h, int voltage_mode, double vq_in) {
  const double *P = s->p;
  double N = P[ratio];
  double Rt = P[R] * (1.0 + P[alpha_cu] * (s->Tw - 20.0));
  double wc = 2.0 * M_PI * 600.0;
  double vlim = P[v_bus] / sqrt(3.0);
  double bemf = (2.0 / 3.0) * P[Kt] * s->wm;
  double vq;
  if (voltage_mode) vq = clampd(vq_in, -vlim, vlim);
  else {
    double ilim = P[i_peak];
    double e = clampd(iq_ref, -ilim, ilim) - s->iq;
    double v_unsat = P[L] * wc * e + s->xi + bemf;
    vq = clampd(v_unsat, -vlim, vlim);
    if (v_unsat == vq) s->xi += Rt * wc * e * h;
  }
  s->vq = vq;
  double diq = (vq - Rt * s->iq - bemf) / P[L];
  s->iq += h * diq;
  double Pcu = 1.5 * Rt * s->iq * s->iq;
  s->p_loss = Pcu;
  s->i_bus = (1.5 * vq * s->iq + Pcu * 0.0) / P[v_bus];
  double qwh = (s->Tw - s->Th) / P[R_wh], qha = (s->Th - P[T_amb]) / P[R_ha];
  s->Tw += h * (Pcu - qwh) / P[C_w];
  s->Th += h * (qwh - qha) / P[C_h];
  /* transmission */
  double d = s->qm / N - s->q, dd = s->wm / N - s->w, hb = 0.5 * P[backlash];
  double tau_t = 0.0;
  if (d > hb) tau_t = fmax(0.0, P[k_out] * (d - hb) + P[c_out] * dd);
  else if (d < -hb) tau_t = fmin(0.0, P[k_out] * (d + hb) + P[c_out] * dd);
  s->tau_out = tau_t;
  /* load side */
  double JL = P[J_out] + P[arm_J] + P[payload_m] * P[arm_l] * P[arm_l];
  double Gc = (P[arm_m] * P[arm_l] * 0.5 + P[payload_m] * P[arm_l]) * P[g];
  double w = s->w;
  double fs = P[tc_out] + (P[ts_out] - P[tc_out]) * exp(-(w / P[vs_stribeck]) * (w / P[vs_stribeck])) + P[b_out] * fabs(w)
              + (1.0 - P[eta]) * fabs(tau_t);
  double net_l = tau_t - Gc * sin(s->q) + tau_ext;
  double w_new = apply_friction(w, 0.0, net_l, JL, h, fs);
  /* motor side */
  double wm = s->wm;
  double fm = P[tc_rotor] + P[b_rotor] * fabs(wm);
  double net_m = P[Kt] * s->iq - tau_t / N;
  double wm_new = apply_friction(wm, 0.0, net_m, P[J_rotor], h, fm);
  s->w = w_new; s->wm = wm_new;
  s->q += h * s->w; s->qm += h * s->wm;
}

static double quant(double x, double bits) { double lsb = 2.0 * M_PI / pow(2.0, bits); return floor(x / lsb + 0.5) * lsb; }

static void run(Sim *s, double iq_ref, double tau_ext, double dt, int vm, double vq) {
  int n = (int)ceil(dt / 50e-6);
  double h = dt / n;
  for (int i = 0; i < n; i++) substep(s, iq_ref, tau_ext, h, vm, vq);
  s->t += dt;
  const double *P = s->p;
  s->qm_meas = quant(s->qm - s->wm * P[enc_delay], P[enc_motor_bits]);
  s->q_meas_prev = s->q_meas;
  s->q_meas = quant(s->q - s->w * P[enc_delay], P[enc_out_bits]);
  s->w_est = (s->q_meas - s->q_meas_prev) / dt;
}
void kn_step(Sim *s, double iq_ref, double tau_ext, double dt) { run(s, iq_ref, tau_ext, dt, 0, 0.0); }
void kn_step_v(Sim *s, double vq, double tau_ext, double dt) { run(s, 0.0, tau_ext, dt, 1, vq); }
void kn_get(const Sim *s, double *o) {
  const double *P = s->p;
  double Gc = (P[arm_m] * P[arm_l] * 0.5 + P[payload_m] * P[arm_l]) * P[g];
  o[0] = s->t; o[1] = s->qm; o[2] = s->wm; o[3] = s->q; o[4] = s->w; o[5] = s->iq; o[6] = s->vq; o[7] = s->Tw; o[8] = s->Th;
  o[9] = s->tau_out; o[10] = s->i_bus; o[11] = s->p_loss; o[12] = s->qm_meas; o[13] = s->q_meas; o[14] = s->w_est; o[15] = Gc * sin(s->q);
}
