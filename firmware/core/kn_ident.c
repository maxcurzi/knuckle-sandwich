/* Friction and backlash identification routine: a scripted excitation that runs on the joint, with telemetry
 * streaming the data to the host, where knuckle/recipes/joint/ctrl/identify.py fits plant parameters against the simulator.
 * The routine itself only measures the breakaway currents; everything else is left to the fit, so no model
 * assumption is baked into the firmware.
 *
 *   BREAKAWAY  ramp the current slowly in each direction until the output moves   (static friction, breakaway torque)
 *   STAIRS     velocity staircase with reversals                                  (Coulomb, viscous, Stribeck, backlash at reversal)
 *   MULTISINE  small multisine current around a gravity-compensated hold          (inertia, compliance)
 * The arm must be free to move +-KN_IDENT_RANGE rad around where it starts (hanging down is ideal). */
#include <math.h>
#include <string.h>
#include "kn_core.h"

#define KN_IDENT_RANGE 0.6f
#define RAMP_A_PER_S 0.5f
#define BREAK_W 0.03f
#define SETTLE_TICKS 1500u
static const float k_speeds[4] = {0.3f, 0.6f, 1.2f, 2.4f};
#define STAIR_TICKS 4000u
#define MS_TICKS 10000u

void kn_ident_start(kn_ident_t *s, float q0) {
  memset(s, 0, sizeof(*s));
  s->phase = KN_ID_BREAKAWAY; s->q0 = q0; s->dir = 1.0f; s->range = KN_IDENT_RANGE;
}

int kn_ident_tick(kn_ident_t *s, float q, float w, float qm_over_n) {
  (void)qm_over_n;
  s->k++;
  s->use_w = 0; s->iq_cmd = 0.0f; s->w_cmd = 0.0f;
  const float t = (float)s->k * KN_TS_S;
  const float grav = KN_FF_G * sinf(q) / ((float)KN_N * KN_KT);          /* current that just holds the arm's weight */
  switch (s->phase) {
    case KN_ID_BREAKAWAY: {
      /* step 0: + direction, 1: settle, 2: - direction, 3: settle */
      if (s->step == 0 || s->step == 2) {
        float dir = (s->step == 0) ? 1.0f : -1.0f;
        float ramp = RAMP_A_PER_S * t;
        s->iq_cmd = grav + dir * ramp;
        float moved = fabsf(q - s->q0);
        if (fabsf(w) > BREAK_W || moved > 0.05f || ramp > KN_I_CONT) {
          s->i_break[s->step == 0 ? 0 : 1] = dir * ramp;
          s->step++; s->k = 0;
        }
      } else {
        s->iq_cmd = grav + 0.3f * (s->q0 - q) * 4.0f - 0.15f * w;       /* gently return and settle */
        if (s->k > SETTLE_TICKS) { s->step++; s->k = 0; }
      }
      if (s->step >= 4) { s->phase = KN_ID_STAIRS; s->step = 0; s->k = 0; s->dir = 1.0f; }
      break; }
    case KN_ID_STAIRS: {
      s->use_w = 1;
      if (fabsf(q - s->q0) > s->range && ((q - s->q0) * s->dir > 0.0f)) s->dir = -s->dir;   /* reverse at the end of the travel */
      s->w_cmd = s->dir * k_speeds[s->step];
      if (s->k > STAIR_TICKS) { s->step++; s->k = 0; s->dir = -s->dir; }
      if (s->step >= 4) { s->phase = KN_ID_MULTISINE; s->step = 0; s->k = 0; }
      break; }
    case KN_ID_MULTISINE: {
      const float a = 0.4f;
      float dither = a * (sinf(KN_TWO_PI_F * 1.7f * t) + sinf(KN_TWO_PI_F * 3.1f * t) + sinf(KN_TWO_PI_F * 5.3f * t)) / 3.0f;
      s->iq_cmd = grav + 4.0f * (s->q0 - q) - 0.15f * w + dither;
      if (s->k > MS_TICKS) { s->phase = KN_ID_DONE; }
      break; }
    default:
      return 0;
  }
  return s->phase != KN_ID_DONE && s->phase != KN_ID_ABORT;
}
