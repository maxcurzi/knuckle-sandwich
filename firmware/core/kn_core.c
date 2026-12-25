/* The joint's brain: safety state machine, estimator, cascade control, limits, policy and identification hooks.
 * One call to kn_tick() is one control period (KN_TS_S = 1 ms). */
#include <math.h>
#include <string.h>
#include "kn_core.h"

const kn_param_info kn_param_table[KN_P_N] = {
  {"kpp", "1/s", 0.0f, 400.0f, KN_KPP},
  {"kpv", "A s/rad", 0.0f, 5.0f, KN_KPV},
  {"kiv", "A/rad", 0.0f, 500.0f, KN_KIV},
  {"db", "rad", 0.0f, 0.05f, KN_DB},
  {"w_max", "rad/s", 0.1f, 200.0f, KN_WMAX_OUT},
  {"cmd_timeout_ms", "ms", 20.0f, 5000.0f, KN_CMD_TIMEOUT_MS},
  {"tlm_hz", "Hz", 0.0f, 1000.0f, 250.0f},
  {"ilim_scale", "1", 0.0f, 1.0f, 1.0f},
  {"t_amb", "degC", -20.0f, 100.0f, KN_T_AMB_DEFAULT},
  {"vmax", "rad/s", 0.01f, 200.0f, 6.0f},
  {"amax", "rad/s2", 0.1f, 2000.0f, 40.0f},
  {"grav_scale", "1", 0.0f, 3.0f, 1.0f},
  {"ki_boost", "1", 1.0f, 20.0f, KN_KI_BOOST},
  {"stick_i", "A", 0.0f, 3.0f, KN_STICK_I}
};

static float clampf(float x, float lo, float hi) { return x < lo ? lo : (x > hi ? hi : x); }
static float sgn_smooth(float x, float w0) { return clampf(x / w0, -1.0f, 1.0f); }   /* piecewise-linear stand-in for tanh */
static float deadzone(float e, float d) { return e > d ? e - d : (e < -d ? e + d : 0.0f); }
static int kn_finite(float x) { return x == x && x < 1e9f && x > -1e9f; }

void kn_init(kn_t *k) {
  memset(k, 0, sizeof(*k));
  for (int i = 0; i < KN_P_N; i++) k->p[i] = kn_param_table[i].def;
  kn_abs_init(&k->abs);
  kn_thermal_init(&k->th, k->p[KN_P_T_AMB]);
  k->state = KN_ST_BOOT;
  k->mode = KN_MODE_IDLE;
}

/* ------------------------------------------------------------------ commands */
int kn_cmd_arm(kn_t *k) {
  if (k->fault) return KN_E_FAULT;
  if (k->state == KN_ST_ARMED) return KN_E_OK;
  if (k->state != KN_ST_DISARMED || !k->hw_ready) return KN_E_STATE;
  if (!k->abs.valid || k->ok_ticks < 20) return KN_E_NOABS;
  for (int i = 0; i < KN_NX; i++) k->xh[i] = 0.0f;
  k->xh[0] = k->abs.qm; k->xh[2] = k->abs.q;
  k->xi = 0.0f; k->iq_ref = 0.0f; k->iq_prev = 0.0f;
  k->th_ref = k->abs.q; k->w_ref = k->a_ref = 0.0f; k->th_tgt = k->abs.q;
  k->vmax = k->p[KN_P_VMAX]; k->amax = k->p[KN_P_AMAX];
  k->mode = KN_MODE_POSITION;                         /* arming means "hold where you are" */
  k->last_cmd_tick = k->ticks; k->stale_hold = 0; k->stale_ticks = 0;
  k->state = KN_ST_ARMED;
  return KN_E_OK;
}
int kn_cmd_disarm(kn_t *k) {
  if (k->state == KN_ST_ARMED || k->state == KN_ST_IDENT || k->state == KN_ST_CALIB) { k->state = KN_ST_DISARMED; k->mode = KN_MODE_IDLE; k->iq_ref = 0.0f; }
  return KN_E_OK;
}
int kn_cmd_clear_fault(kn_t *k) {
  if (k->state != KN_ST_FAULT) return KN_E_OK;
  if (k->fault_now) return KN_E_FAULT;                 /* cause still present */
  k->fault = 0; k->state = KN_ST_DISARMED; k->mode = KN_MODE_IDLE;
  k->ok_ticks = 0; k->cnt_oc = k->cnt_enc_m = k->cnt_enc_o = k->cnt_mis = k->cnt_stall = k->cnt_vbus = 0;
  return KN_E_OK;
}
static int need_armed(const kn_t *k) { return k->state == KN_ST_ARMED ? KN_E_OK : KN_E_STATE; }
int kn_cmd_move(kn_t *k, float th, float vmax, float amax) {
  if (need_armed(k) || !kn_finite(th) || !kn_finite(vmax) || !kn_finite(amax)) return KN_E_STATE;
  if (vmax <= 0.0f || amax <= 0.0f) return KN_E_RANGE;
  k->th_tgt = th; k->vmax = clampf(vmax, 0.01f, k->p[KN_P_WMAX]); k->amax = clampf(amax, 0.1f, kn_param_table[KN_P_AMAX].hi);
  if (k->mode != KN_MODE_POSITION) { k->th_ref = k->qh; k->w_ref = 0.0f; k->a_ref = 0.0f; }
  k->mode = KN_MODE_POSITION; k->last_cmd_tick = k->ticks; k->stale_hold = 0;
  return KN_E_OK;
}
int kn_cmd_stream(kn_t *k, float th, float w, float a, float tau_ff) {
  if (need_armed(k)) return KN_E_STATE;
  if (!kn_finite(th) || !kn_finite(w) || !kn_finite(a) || !kn_finite(tau_ff)) return KN_E_RANGE;
  k->mode = KN_MODE_STREAM; k->th_tgt = th; k->w_ref = clampf(w, -k->p[KN_P_WMAX], k->p[KN_P_WMAX]); k->a_ref = a;
  k->th_ref = th; k->tau_ff = tau_ff; k->last_cmd_tick = k->ticks; k->stale_hold = 0;
  return KN_E_OK;
}
int kn_cmd_velocity(kn_t *k, float w) {
  if (need_armed(k) || !kn_finite(w)) return KN_E_STATE;
  k->mode = KN_MODE_VELOCITY; k->w_ref = clampf(w, -k->p[KN_P_WMAX], k->p[KN_P_WMAX]); k->a_ref = 0.0f; k->tau_ff = 0.0f;
  k->last_cmd_tick = k->ticks; k->stale_hold = 0;
  return KN_E_OK;
}
int kn_cmd_torque(kn_t *k, float tau) {
  if (need_armed(k) || !kn_finite(tau)) return KN_E_STATE;
  k->mode = KN_MODE_TORQUE; k->tau_cmd = tau; k->last_cmd_tick = k->ticks; k->stale_hold = 0;
  return KN_E_OK;
}
int kn_cmd_policy(kn_t *k, int mode, float th_target) {
  if (need_armed(k) || !kn_finite(th_target)) return KN_E_STATE;
  const kn_policy_t *p = kn_policy_find(mode == KN_MODE_POLICY_SWINGUP ? "swingup" : "track");
  if (!p) return KN_E_NOPOLICY;
  for (int i = 0; i < kn_n_policies; i++) if (kn_policies[i] == p) k->pol_idx = (uint8_t)i;
  k->mode = (uint8_t)mode; k->th_tgt = th_target; k->pol_cnt = 0; k->pol_iq = 0.0f; k->xi = 0.0f;
  k->last_cmd_tick = k->ticks; k->stale_hold = 0;
  return KN_E_OK;
}
int kn_cmd_idle(kn_t *k) { if (need_armed(k)) return KN_E_STATE; k->mode = KN_MODE_IDLE; k->xi = 0.0f; return KN_E_OK; }
int kn_cmd_heartbeat(kn_t *k) { k->last_cmd_tick = k->ticks; k->stale_hold = 0; return KN_E_OK; }
int kn_cmd_set_param(kn_t *k, int id, float v) {
  if (id < 0 || id >= KN_P_N) return KN_E_UNKNOWN;
  if (!kn_finite(v) || v < kn_param_table[id].lo || v > kn_param_table[id].hi) return KN_E_RANGE;
  k->p[id] = v;
  if (id == KN_P_T_AMB && k->state == KN_ST_BOOT) kn_thermal_init(&k->th, v);
  return KN_E_OK;
}
int kn_cmd_zero_here(kn_t *k, float th_m_raw, float th_p_raw) {
  if (k->state != KN_ST_DISARMED) return KN_E_STATE;
  k->abs.off_m = th_m_raw; k->abs.off_p = th_p_raw; k->abs.valid = 0; k->ok_ticks = 0; k->offsets_changed = 1;
  return KN_E_OK;
}
int kn_cmd_ident(kn_t *k) {
  if (k->state != KN_ST_ARMED) return KN_E_STATE;
  kn_ident_start(&k->id, k->abs.q);
  k->state = KN_ST_IDENT; k->xi = 0.0f;
  return KN_E_OK;
}

/* ------------------------------------------------------------------ estimator */
static void observer_init(kn_t *k) {
  for (int i = 0; i < KN_NX; i++) k->xh[i] = 0.0f;
  k->xh[0] = k->abs.qm; k->xh[2] = k->abs.q;
}

/* current-estimator form: correct the prediction with the two encoders, then predict the next tick from the applied current.
 * State order [qm, wm, q, w, dm, dq] (see knuckle/recipes/joint/ctrl/design.py: two independent filters, no coupling model). */
static void observer_correct(const kn_t *k, float y0, float y1, float *xc) {
  float e0 = y0 - k->xh[0], e1 = y1 - k->xh[2];
  for (int i = 0; i < KN_NX; i++) xc[i] = k->xh[i] + KN_OBS_L[i][0] * e0 + KN_OBS_L[i][1] * e1;
}
static void observer_predict(kn_t *k, const float *xc, float iq) {
  float xn[KN_NX];
  for (int i = 0; i < KN_NX; i++) {
    float a = KN_OBS_BD[i] * iq;
    for (int j = 0; j < KN_NX; j++) a += KN_OBS_AD[i][j] * xc[j];
    xn[i] = a;
  }
  for (int i = 0; i < KN_NX; i++) k->xh[i] = xn[i];
}

/* trajectory generator for position mode: acceleration-limited tracking of the sqrt braking profile */
static void traj_step(kn_t *k) {
  float e = k->th_tgt - k->th_ref;
  float v = k->w_ref, a = k->amax, vmax = k->vmax;
  float vdes = sqrtf(2.0f * a * fabsf(e)) * (e >= 0.0f ? 1.0f : -1.0f);
  vdes = clampf(vdes, -vmax, vmax) * 0.95f;     /* margin so the discrete tracker does not overshoot the braking curve */
  float dv = clampf(vdes - v, -a * KN_TS_S, a * KN_TS_S);
  float vn = v + dv;
  if (fabsf(e) < 0.2e-3f && fabsf(vn) < 2.0f * a * KN_TS_S) { k->th_ref = k->th_tgt; k->w_ref = 0.0f; k->a_ref = 0.0f; return; }
  k->a_ref = dv / KN_TS_S;
  k->w_ref = vn;
  k->th_ref += vn * KN_TS_S;
}

static float limit_current(kn_t *k) {
  float lim = KN_I_PEAK * k->p[KN_P_ILIM_SCALE];
  float reason = (k->p[KN_P_ILIM_SCALE] < 1.0f) ? 5.0f : 1.0f;
  float sc = kn_thermal_scale(&k->th);
  if (sc < 1.0f) {
    float l2 = lim * sc;
    if (l2 < lim) { lim = l2; reason = (k->th.tw > KN_TW_MAX - KN_DERATE_W_K) ? 2.0f : 3.0f; }
  }
  if (k->th.i2_lp > KN_I_CONT * KN_I_CONT && lim > KN_I_CONT) { lim = KN_I_CONT; reason = 4.0f; }
  k->limit_reason = reason;
  return lim;
}

/* velocity PI on the motor speed estimate, position P on the output angle, feed-forward, anti-windup.
 * frozen_ok: the integrator may be frozen while resting inside the dead zone (position hold). */
static void classical_loop(kn_t *k, const float *x, float *iq_out, int use_pos, int frozen_ok) {
  const float q = x[2], wm = x[1], w = x[3];
  float e = k->th_ref - q;
  k->e_pos = e;
  float w_cmd = k->w_ref;
  int hold = 0;
  if (use_pos) {
    float edz = deadzone(e, k->p[KN_P_DB]);
    w_cmd = clampf(k->w_ref + k->p[KN_P_KPP] * edz, -k->p[KN_P_WMAX], k->p[KN_P_WMAX]);
    hold = frozen_ok && fabsf(e) < 1.5f * k->p[KN_P_DB] && fabsf(k->w_ref) < 0.02f && fabsf(w) < 0.05f;
  }
  k->hold = (uint8_t)hold;
  float ew = (float)KN_N * w_cmd - wm;
  /* feed-forward: output-side torques mapped to the motor current */
  float i_ff = KN_FF_ACC * k->a_ref
             + (KN_FF_TC * sgn_smooth(k->w_ref, KN_FF_W0) + KN_FF_B * k->w_ref) / KN_KT
             + k->p[KN_P_GRAV_SCALE] * KN_FF_G * sinf(q) / ((float)KN_N * KN_KT)
             + k->tau_ff / ((float)KN_N * KN_KT);
  if (use_pos && !hold) {
    /* stiction breakaway: a bounded push toward the target that fades out over KN_STICK_E0 (and is zero inside the dead zone) */
    i_ff += k->p[KN_P_STICK] * clampf(deadzone(e, k->p[KN_P_DB]) / KN_STICK_E0, -1.0f, 1.0f);
  }
  float i_unsat = k->p[KN_P_KPV] * ew + k->xi + i_ff;
  float lim = k->i_limit;
  float i_cmd = clampf(i_unsat, -lim, lim);
  if (!hold) {
    float kiv = k->p[KN_P_KIV];
    /* stiction: while the output is stationary but off target, integrate faster to break away (the dead zone and the frozen
     * integrator inside 1.5 dead zones keep this from hunting) */
    if (use_pos && fabsf(w) < 0.05f && fabsf(k->w_ref) < 0.02f && fabsf(e) > k->p[KN_P_DB]) kiv *= k->p[KN_P_KI_BOOST];
    if (i_cmd == i_unsat) k->xi += kiv * KN_TS_S * ew;
    else if ((i_unsat > lim && ew < 0.0f) || (i_unsat < -lim && ew > 0.0f)) k->xi += kiv * KN_TS_S * ew;   /* unwinding is allowed */
    k->xi = clampf(k->xi, -lim, lim);
  }
  *iq_out = i_cmd;
}

static void run_policy(kn_t *k, float *iq_out, const float *x) {
  const kn_policy_t *p = (k->pol_idx < kn_n_policies) ? kn_policies[k->pol_idx] : NULL;
  if (!p) { *iq_out = 0.0f; return; }
  if (k->pol_cnt == 0) {
    kn_obs_t o;
    float q = x[2];
    o.cos_q = cosf(q); o.sin_q = sinf(q); o.w = x[3];
    o.q_err = kn_wrap_pi(k->th_tgt - q); o.w_ref = 0.0f; o.iq_prev = k->iq_prev;
    float span = KN_TW_MAX - k->p[KN_P_T_AMB];
    o.tw_norm = span > 1.0f ? (k->th.tw - k->p[KN_P_T_AMB]) / span : 0.0f;
    o.qm_lag = x[0] / (float)KN_N - q;
    k->pol_iq = kn_policy_eval(p, &o, k->pol_scratch);
  }
  k->pol_cnt = (uint16_t)((k->pol_cnt + 1u) % (p->rate_div ? p->rate_div : 1u));
  *iq_out = clampf(k->pol_iq, -k->i_limit, k->i_limit);
}

static void latch(kn_t *k, uint16_t f) { k->fault_now |= f; }

void kn_tick(kn_t *k, const kn_in *in, kn_out *out) {
  k->ticks++;
  k->t_us = in->t_us; k->vbus = in->vbus;
  k->fault_now = 0;
  k->th_m_raw = in->theta_m; k->th_p_raw = in->theta_p; k->iq_meas = in->iq; k->hw_ready = in->hw_ready;
  int bad_in = !kn_finite(in->theta_m) || !kn_finite(in->theta_p) || !kn_finite(in->iq) || !kn_finite(in->vbus);
  if (bad_in) latch(k, KN_F_BAD_INPUT);

  /* ---- absolute position: resolve at rest, then track */
  if (!k->abs.valid) {
    k->ok_ticks = 0;
    if (!bad_in && in->m_ok && in->p_ok && (k->state == KN_ST_BOOT || k->state == KN_ST_DISARMED)) {
      if (kn_abs_start(&k->abs, in->theta_m, in->theta_p)) observer_init(k);
    }
  } else if (!bad_in) {
    kn_abs_track(&k->abs, in->theta_m, in->theta_p);
    if (k->ok_ticks < 60000u) k->ok_ticks++;
    if (++k->abs.recheck >= 500u) {                      /* every 0.5 s: a fresh vernier must agree with the tracked angle */
      k->abs.recheck = 0;
      if (in->m_ok && in->p_ok && !kn_abs_check(&k->abs, in->theta_m, in->theta_p)) latch(k, KN_F_ABS_UNRESOLVED);
    }
  }
  if (k->state == KN_ST_BOOT && k->abs.valid) k->state = KN_ST_DISARMED;   /* disarmed at boot, always */

  /* ---- thermal model runs always */
  if (!bad_in) kn_thermal_step(&k->th, in->iq, k->p[KN_P_T_AMB]);

  /* ---- safety checks */
  if (fabsf(in->iq) > 1.35f * KN_I_PEAK || in->i_phase_max > KN_I_HARD) { if (++k->cnt_oc >= 3) latch(k, KN_F_OVERCURRENT); } else k->cnt_oc = 0;
  if (!in->m_ok) { if (++k->cnt_enc_m >= 5) latch(k, KN_F_ENC_MOTOR); } else k->cnt_enc_m = 0;
  if (!in->p_ok) { if (++k->cnt_enc_o >= 5) latch(k, KN_F_ENC_OUT); } else k->cnt_enc_o = 0;
  if (k->th.tw > KN_TW_MAX) latch(k, KN_F_OT_WINDING);
  if (k->th.th > KN_TH_MAX) latch(k, KN_F_OT_HOUSING);
  if (k->th.i2_lp > 1.5f * KN_I_CONT * KN_I_CONT) latch(k, KN_F_OT_DRIVER);
  if (in->drv_fault || (!in->hw_ready && (k->state == KN_ST_ARMED || k->state == KN_ST_IDENT))) latch(k, KN_F_DRIVER);
  if (in->vbus_ok) {
    if (in->vbus < KN_VBUS_MIN) { if (++k->cnt_vbus >= 20) latch(k, KN_F_VBUS_LOW); }
    else if (in->vbus > KN_VBUS_MAX) { if (++k->cnt_vbus >= 5) latch(k, KN_F_VBUS_HIGH); }
    else k->cnt_vbus = 0;
  }
  if (k->abs.valid) {
    float mis = fabsf(k->abs.qm / (float)KN_N - k->abs.q);
    if (mis > KN_MIS_BOUND) { if (++k->cnt_mis >= 20) latch(k, KN_F_ENC_MISMATCH); } else k->cnt_mis = 0;
  }
  if (k->state == KN_ST_ARMED || k->state == KN_ST_IDENT) {
    /* blocked: the current sits at its limit, the target is far away and nothing moves (holding a load is not a stall) */
    if (fabsf(k->iq_ref) >= 0.95f * k->i_limit && k->i_limit > 0.5f && fabsf(k->e_pos) > 0.05f && fabsf(k->xh[1]) < 0.02f && k->mode != KN_MODE_TORQUE)
    { if (++k->cnt_stall >= KN_STALL_TICKS) latch(k, KN_F_STALL); }
    else k->cnt_stall = 0;
  } else k->cnt_stall = 0;

  /* ---- stale command rule: degrade to holding the present angle, disarm with a fault after 2 s more silence */
  if (k->state == KN_ST_ARMED && k->mode != KN_MODE_POSITION && k->mode != KN_MODE_IDLE) {
    uint32_t age = k->ticks - k->last_cmd_tick;
    if ((float)age > k->p[KN_P_CMD_TIMEOUT_MS] / (KN_TS_S * 1000.0f)) {
      k->mode = KN_MODE_POSITION; k->th_tgt = k->qh; k->th_ref = k->qh; k->w_ref = 0.0f; k->a_ref = 0.0f; k->xi *= 0.5f;
      k->stale_hold = 1; k->stale_ticks = 0; k->fault_hist |= KN_F_STALE_CMD;
    }
  }
  if (k->state == KN_ST_ARMED && k->stale_hold) {
    if (++k->stale_ticks > 2000u) latch(k, KN_F_STALE_CMD);
  }

  /* ---- fault latch */
  if (k->fault_now) {
    k->fault |= k->fault_now; k->fault_hist |= k->fault_now;
    if (k->state != KN_ST_BOOT || (k->fault_now & ~KN_F_ABS_UNRESOLVED)) k->state = KN_ST_FAULT;
  }

  /* ---- estimator and control */
  float iq_cmd = 0.0f;
  out->enable = 0;
  if (k->abs.valid && !bad_in && (k->state == KN_ST_ARMED || k->state == KN_ST_IDENT)) {
    float xc[KN_NX];
    observer_correct(k, k->abs.qm, k->abs.q, xc);
    k->i_limit = limit_current(k);
    int mode = k->mode;
    if (k->state == KN_ST_IDENT) {
      if (!kn_ident_tick(&k->id, xc[2], xc[3], xc[0] / (float)KN_N)) {
        k->state = KN_ST_ARMED; k->mode = KN_MODE_POSITION; k->th_tgt = k->id.q0; k->th_ref = xc[2]; k->w_ref = 0.0f; k->a_ref = 0.0f;
        k->last_cmd_tick = k->ticks;
        mode = KN_MODE_POSITION;
      } else if (k->id.use_w) { mode = KN_MODE_VELOCITY; k->w_ref = k->id.w_cmd; k->a_ref = 0.0f; k->tau_ff = 0.0f; }
      else mode = KN_MODE_TORQUE;
    }
    switch (mode) {
      case KN_MODE_IDLE: iq_cmd = 0.0f; k->xi = 0.0f; k->hold = 0; break;
      case KN_MODE_POSITION: traj_step(k); classical_loop(k, xc, &iq_cmd, 1, 1); break;
      case KN_MODE_STREAM: classical_loop(k, xc, &iq_cmd, 1, 0); break;
      case KN_MODE_VELOCITY: classical_loop(k, xc, &iq_cmd, 0, 0); break;
      case KN_MODE_TORQUE: {
        float i_dir = (k->state == KN_ST_IDENT) ? k->id.iq_cmd : k->tau_cmd / ((float)KN_N * KN_KT);
        iq_cmd = clampf(i_dir, -k->i_limit, k->i_limit); k->xi = 0.0f; break; }
      case KN_MODE_POLICY_TRACK:
      case KN_MODE_POLICY_SWINGUP: run_policy(k, &iq_cmd, xc); break;
      default: break;
    }
    if (!kn_finite(iq_cmd)) { k->fault |= KN_F_BAD_INPUT; k->fault_hist |= KN_F_BAD_INPUT; k->state = KN_ST_FAULT; iq_cmd = 0.0f; }
    if (k->state == KN_ST_FAULT) iq_cmd = 0.0f; else out->enable = 1;
    k->iq_ref = iq_cmd; k->iq_prev = iq_cmd;
    observer_predict(k, xc, iq_cmd);
    k->qmh = xc[0]; k->wmh = xc[1]; k->qh = xc[2]; k->wh = xc[3]; k->dh = xc[5];
  } else {
    k->iq_ref = 0.0f; iq_cmd = 0.0f;
    if (k->abs.valid && !bad_in) { k->qh = k->abs.q; k->wh = 0.0f; k->qmh = k->abs.qm; k->wmh = 0.0f; k->dh = 0.0f; observer_init(k); }
    k->xi = 0.0f;
  }
  out->iq_ref = iq_cmd;
  out->state = k->state;
  out->fault = k->fault;
}
