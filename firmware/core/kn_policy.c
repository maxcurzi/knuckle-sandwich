/* Learned policy inference: a tanh MLP in plain float C, weights from the generated policy_data.h.
 * Observation ids and their meaning (the vocabulary the learn stage trains on):
 *   cos_q, sin_q   cos / sin of the output angle (0 = arm hanging down)
 *   w              output velocity estimate [rad/s]
 *   q_err          (target angle - output angle), wrapped to (-pi, pi] [rad]
 *   w_ref          velocity reference [rad/s]
 *   iq_prev        previous current command [A]
 *   tw_norm        (winding temperature - ambient) / (limit - ambient), from the firmware thermal model
 *   qm_lag         motor angle / ratio - output angle [rad] (shaft windup + backlash position)
 * Each entry is multiplied by its scale from the policy file. Output layer is linear, then clipped to [-1, 1]
 * and multiplied by action_scale: that is the iq command in A. */
#include <math.h>
#include <string.h>
#include "kn_core.h"

const kn_policy_t *kn_policy_find(const char *task) {
  for (int i = 0; i < kn_n_policies; i++)
    if (kn_policies[i] && strcmp(kn_policies[i]->task, task) == 0) return kn_policies[i];
  return NULL;
}

float kn_policy_eval(const kn_policy_t *p, const kn_obs_t *o, float *scratch) {
  float *a = scratch, *b = scratch + KN_POLICY_MAX_WIDTH;
  for (int i = 0; i < p->n_obs; i++) {
    float v = 0.0f;
    switch (p->obs_id[i]) {
      case KN_OBS_COS_Q: v = o->cos_q; break;
      case KN_OBS_SIN_Q: v = o->sin_q; break;
      case KN_OBS_W: v = o->w; break;
      case KN_OBS_Q_ERR: v = o->q_err; break;
      case KN_OBS_W_REF: v = o->w_ref; break;
      case KN_OBS_IQ_PREV: v = o->iq_prev; break;
      case KN_OBS_TW_NORM: v = o->tw_norm; break;
      case KN_OBS_QM_LAG: v = o->qm_lag; break;
      default: break;
    }
    a[i] = v * p->obs_scale[i];
  }
  for (int l = 0; l < p->n_layers; l++) {
    int nin = p->sizes[l], nout = p->sizes[l + 1];
    const float *W = p->W[l], *bb = p->b[l];
    for (int r = 0; r < nout; r++) {
      float s = bb[r];
      const float *row = W + (size_t)r * (size_t)nin;
      for (int c = 0; c < nin; c++) s += row[c] * a[c];
      b[r] = (l < p->n_layers - 1) ? tanhf(s) : s;
    }
    float *t = a; a = b; b = t;
  }
  float u = a[0];
  if (u > 1.0f) u = 1.0f; else if (u < -1.0f) u = -1.0f;
  return u * p->action_scale;
}
