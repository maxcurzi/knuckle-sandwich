/* Software-in-the-loop harness: the firmware's own control core (the C files in firmware/core, compiled unchanged) closed around
 * the physics core through its C ABI (kn_step / kn_get). Used by the control stage, the tests and the virtual joint.
 * HOST ONLY. Nothing here is flashed. */
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include "kn_core.h"

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

typedef void (*step_fn)(void *, double, double, double);
typedef void (*get_fn)(const void *, double *);

typedef struct {
  kn_t k;
  kn_link_t l;
  void *sim; step_fn step; get_fn get;
  double dt, t, r_pin;
  double tau_ext;
  int m_ok, p_ok, vbus_ok, drv_fault, p_frozen, m_frozen;
  double vbus, p_frozen_val, m_frozen_val, p_delta, iq_bias, m_delta;
  double iq_ref_last;
  kn_in last_in;
  unsigned long steps;
} sil_t;

void *sil_new(void) {
  sil_t *s = calloc(1, sizeof(sil_t));
  kn_init(&s->k); kn_link_init(&s->l);
  s->m_ok = s->p_ok = 1; s->dt = KN_TS_S; s->r_pin = KN_PIN_RATIO;
  s->vbus = KN_V_BUS_NOM;
  return s;
}
void sil_free(void *h) { free(h); }
void sil_attach(void *h, void *sim, void *step, void *get, double dt) {
  sil_t *s = h; s->sim = sim; s->step = (step_fn)step; s->get = (get_fn)get; s->dt = dt;
}

static double wrap2pi(double x) { x = fmod(x, 2.0 * M_PI); return x < 0 ? x + 2.0 * M_PI : x; }

/* one control period: sensors from the plant -> kn_tick -> current command into the plant */
static void one_step(sil_t *s) {
  double o[16];
  s->get(s->sim, o);
  kn_in in;
  memset(&in, 0, sizeof(in));
  in.t_us = (uint32_t)(s->t * 1e6);
  in.theta_m = (float)(s->m_frozen ? s->m_frozen_val : wrap2pi(o[12] + s->m_delta));
  in.theta_p = (float)wrap2pi(s->p_frozen ? s->p_frozen_val : s->r_pin * o[13] + s->p_delta);
  in.m_ok = (uint8_t)s->m_ok; in.p_ok = (uint8_t)s->p_ok;
  in.iq = (float)(o[5] + s->iq_bias);
  in.i_phase_max = (float)fabs(o[5]);
  in.vbus = (float)s->vbus; in.vbus_ok = (uint8_t)s->vbus_ok; in.drv_fault = (uint8_t)s->drv_fault; in.hw_ready = 1;
  s->last_in = in;
  kn_out out;
  kn_tick(&s->k, &in, &out);
  double iq = out.enable ? (double)out.iq_ref : 0.0;
  s->iq_ref_last = iq;
  s->step(s->sim, iq, s->tau_ext, s->dt);
  s->t += s->dt; s->steps++;
}

void sil_set_env(void *h, double tau_ext, int m_ok, int p_ok, int vbus_ok, double vbus, int drv_fault) {
  sil_t *s = h; s->tau_ext = tau_ext; s->m_ok = m_ok; s->p_ok = p_ok; s->vbus_ok = vbus_ok; s->vbus = vbus; s->drv_fault = drv_fault;
}
void sil_run_n(void *h, int n) { sil_t *s = h; for (int i = 0; i < n; i++) one_step(s); }

/* a generic command entry for Python: which = KN_M_* message code, payload floats a..d */
int sil_cmd(void *h, int which, double a, double b, double c, double d) {
  sil_t *s = h; kn_t *k = &s->k;
  switch (which) {
    case KN_M_ARM: return kn_cmd_arm(k);
    case KN_M_DISARM: return kn_cmd_disarm(k);
    case KN_M_CLEAR: return kn_cmd_clear_fault(k);
    case KN_M_MOVE: return kn_cmd_move(k, (float)a, (float)b, (float)c);
    case KN_M_STREAM: return kn_cmd_stream(k, (float)a, (float)b, (float)c, (float)d);
    case KN_M_VELOCITY: return kn_cmd_velocity(k, (float)a);
    case KN_M_TORQUE: return kn_cmd_torque(k, (float)a);
    case KN_M_POLICY: return kn_cmd_policy(k, (int)a, (float)b);
    case KN_M_IDLE: return kn_cmd_idle(k);
    case KN_M_HEARTBEAT: return kn_cmd_heartbeat(k);
    case KN_M_SET_PARAM: return kn_cmd_set_param(k, (int)a, (float)b);
    case KN_M_ZERO: return kn_cmd_zero_here(k, k->th_m_raw, k->th_p_raw);
    case KN_M_IDENT: return kn_cmd_ident(k);
    /* fault injection, host only */
    case 100: s->m_ok = (int)a; return 0;
    case 101: s->p_ok = (int)a; return 0;
    case 102: s->vbus_ok = (int)a; s->vbus = b; return 0;
    case 103: s->drv_fault = (int)a; return 0;
    case 104: s->p_frozen = (int)a; s->p_frozen_val = s->last_in.theta_p; return 0;   /* freeze the pinion reading where it is */
    case 105: s->p_delta += a; return 0;                                              /* slip the pinion by a angle */
    case 106: s->iq_bias = a; return 0;
    case 107: s->m_delta += a; return 0;
    case 108: s->m_frozen = (int)a; s->m_frozen_val = s->last_in.theta_m; return 0;   /* freeze the motor reading */
    default: return KN_E_UNKNOWN;
  }
}

size_t sil_rx(void *h, const uint8_t *data, size_t n, uint8_t *out, size_t cap, const char *hello) {
  sil_t *s = h; return kn_link_rx(&s->l, &s->k, data, n, out, cap, hello);
}
size_t sil_link_tick(void *h, uint8_t *out, size_t cap) { sil_t *s = h; return kn_link_tick(&s->l, &s->k, out, cap); }

#define NSTATE 32
void sil_state(void *h, double *o) {
  sil_t *s = h; const kn_t *k = &s->k;
  double v[NSTATE] = { k->qh, k->wh, k->qmh, k->wmh, k->dh, k->abs.q, k->abs.qm, k->iq_ref, k->th_ref, k->w_ref, k->a_ref,
    k->th.tw, k->th.th, k->i_limit, k->limit_reason, k->hold, k->state, k->mode, k->fault, k->abs.valid, k->xi, k->e_pos,
    k->id.phase, k->abs.resid, k->abs.gap, k->id.i_break[0], k->id.i_break[1], k->fault_hist, k->ok_ticks, k->th.i2_lp,
    k->abs.off_m, k->abs.off_p };
  memcpy(o, v, sizeof(v));
}

/* ---------------------------------------------------------------- scripted episodes with a full log */
typedef struct { double t; int cmd; double a, b, c, d; } sil_event;
typedef struct { double t0, t1, v; } sil_dist;
#define NLOG 26
int sil_log_cols(void) { return NLOG; }

/* log columns: t q qm w wm iq tau_ext iq_ref th_ref q_hat w_hat state fault tw_model th_model Tw Th hold mode d_hat e_pos i_limit
 *              limit_reason qm_meas q_meas w_ref */
int sil_episode(void *h, int nsteps, const sil_event *ev, int nev, const sil_dist *dist, int ndist, double *log) {
  sil_t *s = h; int ie = 0;
  for (int i = 0; i < nsteps; i++) {
    while (ie < nev && ev[ie].t <= s->t + 0.5 * s->dt) { sil_cmd(h, ev[ie].cmd, ev[ie].a, ev[ie].b, ev[ie].c, ev[ie].d); ie++; }
    double tau = 0.0;
    for (int j = 0; j < ndist; j++) if (s->t >= dist[j].t0 && s->t < dist[j].t1) tau += dist[j].v;
    s->tau_ext = tau;
    double o[16];
    s->get(s->sim, o);
    one_step(s);
    if (log) {
      double *r = log + (size_t)i * NLOG; const kn_t *k = &s->k;
      double v[NLOG] = { s->t - s->dt, o[3], o[1], o[4], o[2], o[5], tau, s->iq_ref_last, k->th_ref, k->qh, k->wh, k->state, k->fault,
        k->th.tw, k->th.th, o[7], o[8], k->hold, k->mode, k->dh, k->e_pos, k->i_limit, k->limit_reason, o[12], o[13], k->w_ref };
      memcpy(r, v, sizeof(v));
    }
  }
  return 0;
}

/* ---------------------------------------------------------------- unit-level access for tests */
int sil_abs_resolve(double th_m, double th_p, double *q, int *j, double *resid, double *gap) {
  float qf, rf, gf; int jj;
  int ok = kn_abs_resolve((float)th_m, (float)th_p, &qf, &jj, &rf, &gf);
  *q = qf; *j = jj; *resid = rf; *gap = gf;
  return ok;
}
int sil_n_policies(void) { return kn_n_policies; }
/* evaluate policy `idx` on the 8 observations in the order of kn_obs_t; returns the iq command in A */
double sil_policy_eval(int idx, const double *o8) {
  float scratch[2 * KN_POLICY_MAX_WIDTH];
  kn_obs_t o = { (float)o8[0], (float)o8[1], (float)o8[2], (float)o8[3], (float)o8[4], (float)o8[5], (float)o8[6], (float)o8[7] };
  return (double)kn_policy_eval(kn_policies[idx], &o, scratch);
}
void sil_frame_sizes(int *state, int *link) { *state = (int)sizeof(kn_t); *link = (int)sizeof(kn_link_t); }

/* CAN frames through the same core (host test of the compact protocol) */
int sil_can_rx(void *h, int id, const uint8_t *d, int n) { sil_t *s = h; return kn_can_rx(&s->k, (uint16_t)id, d, (uint8_t)n); }
int sil_can_status(void *h, int which, int *id, uint8_t *d) { sil_t *s = h; uint16_t i; int r = kn_can_status(&s->k, which, &i, d); *id = i; return r; }
