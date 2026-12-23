/* Absolute output angle from two single-turn encoders: the motor encoder (KN_N turns per output turn) and the
 * pinion encoder (KN_PIN_RATIO turns per output turn). With integer, coprime ratios the pair (pinion angle,
 * motor angle) identifies the output angle uniquely over a full turn (vernier). */
#include <math.h>
#include "kn_core.h"

float kn_wrap_pi(float x) {
  x = fmodf(x + KN_PI_F, KN_TWO_PI_F);
  if (x < 0.0f) x += KN_TWO_PI_F;
  return x - KN_PI_F;
}

static float wrap2pi(float x) {
  x = fmodf(x, KN_TWO_PI_F);
  if (x < 0.0f) x += KN_TWO_PI_F;
  return x;
}

int kn_abs_resolve(float th_m, float th_p, float *q_out, int *j_out, float *resid, float *gap) {
  const int R = (int)(KN_PIN_RATIO + 0.5f);
  const int N = (int)(KN_N + 0.5f);
  float best = 1e9f, second = 1e9f, qbest = 0.0f;
  int jbest = 0;
  th_m = wrap2pi(th_m);
  th_p = wrap2pi(th_p);
  for (int k = 0; k < R; k++) {
    float qp = (th_p + KN_TWO_PI_F * (float)k) / (float)R;          /* candidate from the pinion, [0, 2pi) */
    /* nearest motor turn for this candidate */
    float jf = (qp * (float)N - th_m) / KN_TWO_PI_F;
    int j = (int)floorf(jf + 0.5f);
    while (j < 0) j += N;
    while (j >= N) j -= N;
    float qm = (th_m + KN_TWO_PI_F * (float)j) / (float)N;
    float d = fabsf(kn_wrap_pi(qm - qp));
    if (d < best) { second = best; best = d; qbest = qp; jbest = j; }
    else if (d < second) second = d;
  }
  *q_out = qbest; *j_out = jbest; *resid = best; *gap = second - best;
  /* accept when the best candidate is inside the tolerance and clearly better than the runner-up */
  return best < KN_ABS_TOL && (second - best) > KN_ABS_TOL;
}

void kn_abs_init(kn_abs_t *a) {
  a->off_m = KN_OFF_M_DEFAULT; a->off_p = KN_OFF_P_DEFAULT;
  a->valid = 0; a->q = a->qm = 0.0f; a->last_m = a->last_p = 0.0f; a->resid = a->gap = 0.0f; a->recheck = 0;
}

int kn_abs_start(kn_abs_t *a, float theta_m, float theta_p) {
  float q, resid, gap; int j;
  float tm = wrap2pi(theta_m - a->off_m), tp = wrap2pi(theta_p - a->off_p);
  int ok = kn_abs_resolve(tm, tp, &q, &j, &resid, &gap);
  a->resid = resid; a->gap = gap;
  if (!ok) { a->valid = 0; return 0; }
  /* q in [0, 2pi): fold into (-pi, pi] so that "hanging down" (0) is the centre of the range */
  float qw = kn_wrap_pi(q);
  float shift = qw - q;                                   /* multiple of 2pi */
  a->q = qw;
  a->qm = tm + KN_TWO_PI_F * (float)j + shift * KN_N;
  a->last_m = theta_m; a->last_p = theta_p;
  a->valid = 1; a->recheck = 0;
  return 1;
}

void kn_abs_track(kn_abs_t *a, float theta_m, float theta_p) {
  if (!a->valid) return;
  a->qm += kn_wrap_pi(theta_m - a->last_m);
  a->q  += kn_wrap_pi(theta_p - a->last_p) / (float)KN_PIN_RATIO;
  a->last_m = theta_m; a->last_p = theta_p;
}

int kn_abs_check(kn_abs_t *a, float theta_m, float theta_p) {
  float q, resid, gap; int j;
  float tm = wrap2pi(theta_m - a->off_m), tp = wrap2pi(theta_p - a->off_p);
  if (!kn_abs_resolve(tm, tp, &q, &j, &resid, &gap)) return 0;
  float d = kn_wrap_pi(q - a->q);                       /* tracked angle is unwrapped, compare modulo 2pi */
  return fabsf(d) < 3.0f * KN_ABS_TOL;
}
