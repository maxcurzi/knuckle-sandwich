/* Two-node thermal model: winding -> housing -> ambient, copper loss 1.5 R(T) iq^2 (amplitude convention).
 * No temperature sensor exists on this board, so this model is the only temperature knowledge the firmware has;
 * `T_amb` is a runtime parameter. Also keeps an I2t estimate for the driver. */
#include <math.h>
#include "kn_core.h"

void kn_thermal_init(kn_thermal_t *t, float t_amb) { t->tw = t->th = t_amb; t->i2_lp = 0.0f; t->scale = 1.0f; }

void kn_thermal_step(kn_thermal_t *t, float iq, float t_amb) {
  const float dt = KN_TS_S;
  float r = KN_R_REF * (1.0f + KN_ALPHA_CU * (t->tw - KN_T_REF));
  float p = 1.5f * r * iq * iq;
  float q_wh = (t->tw - t->th) / KN_R_WH;
  float q_ha = (t->th - t_amb) / KN_R_HA;
  /* explicit Euler is stable here: dt (1 ms) is far below the smallest time constant (C_w R_wh) */
  t->tw += dt * (p - q_wh) / KN_C_W;
  t->th += dt * (q_wh - q_ha) / KN_C_H;
  t->i2_lp += dt * (iq * iq - t->i2_lp) / KN_DRV_TAU_S;
}

static float ramp(float x, float lo, float hi) { /* 1 below lo, 0 above hi */
  if (x <= lo) return 1.0f;
  if (x >= hi) return 0.0f;
  return (hi - x) / (hi - lo);
}

float kn_thermal_scale(const kn_thermal_t *t) {
  float s = ramp(t->tw, KN_TW_MAX - KN_DERATE_W_K, KN_TW_MAX);
  float s2 = ramp(t->th, KN_TH_MAX - KN_DERATE_H_K, KN_TH_MAX);
  if (s2 < s) s = s2;
  return s;
}
