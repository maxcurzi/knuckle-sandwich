// Host unit tests of the shared control core.  Run with:  pio test -e native
#include <math.h>
#include <string.h>
#include <unity.h>
#include "kn_core.h"

void setUp(void) {}
void tearDown(void) {}

static float wrap2pi(float x) { x = fmodf(x, KN_TWO_PI_F); return x < 0 ? x + KN_TWO_PI_F : x; }

// Absolute position over a full output turn: motor encoder (KN_N turns) and pinion (KN_PIN_RATIO turns), with the reducer
// deflection / play (up to 0.03 rad) between them. Every angle must resolve uniquely and correctly.
void test_abs_full_turn(void) {
  int n = 0, bad = 0;
  float worst = 0.0f;
  for (int i = 0; i < 3600; i++) {
    float q = -KN_PI_F + KN_TWO_PI_F * (float)i / 3600.0f;
    for (int s = -1; s <= 1; s += 2) {
      float defl = 0.03f * (float)s;                       // motor lags/leads the output by this much (output angle)
      float th_m = wrap2pi((q + defl) * KN_N), th_p = wrap2pi(q * KN_PIN_RATIO);
      float qr, resid, gap; int j;
      int ok = kn_abs_resolve(th_m, th_p, &qr, &j, &resid, &gap);
      float e = fabsf(kn_wrap_pi(qr - q));
      n++;
      if (!ok || e > 2e-3f) bad++;
      if (e > worst) worst = e;
    }
  }
  TEST_ASSERT_EQUAL_INT(0, bad);
  TEST_ASSERT_TRUE(worst < 2e-3f);
}

void test_frame_roundtrip(void) {
  uint8_t pl[7] = {1, 0, 3, 0, 0, 255, 9}, out[64], dec[64];
  size_t n = kn_frame_build(KN_M_MOVE, 7, pl, sizeof(pl), out, sizeof(out));
  TEST_ASSERT_TRUE(n > 0);
  TEST_ASSERT_EQUAL_UINT8(0, out[n - 1]);
  size_t m = kn_cobs_decode(out, n - 1, dec);
  TEST_ASSERT_EQUAL_UINT32(6 + sizeof(pl), m);
  TEST_ASSERT_EQUAL_UINT8(KN_M_MOVE, dec[0]);
  uint16_t c = (uint16_t)(dec[m - 2] | (dec[m - 1] << 8));
  TEST_ASSERT_EQUAL_UINT16(kn_crc16(dec, m - 2), c);
}

void test_boot_is_disarmed_and_arming_needs_a_resolved_vernier(void) {
  static kn_t k; kn_init(&k);
  TEST_ASSERT_EQUAL_INT(KN_ST_BOOT, k.state);
  kn_in in; memset(&in, 0, sizeof(in));
  in.m_ok = in.p_ok = 1; in.vbus = KN_V_BUS_NOM; in.vbus_ok = 0; in.hw_ready = 1;
  kn_out out;
  TEST_ASSERT_NOT_EQUAL(KN_E_OK, kn_cmd_arm(&k));         // not even resolved yet
  for (int i = 0; i < 100; i++) { in.t_us = (uint32_t)i * 1000u; kn_tick(&k, &in, &out); }
  TEST_ASSERT_EQUAL_INT(KN_ST_DISARMED, k.state);
  TEST_ASSERT_EQUAL_INT(0, out.enable);
  TEST_ASSERT_EQUAL_INT(KN_E_OK, kn_cmd_arm(&k));
  kn_tick(&k, &in, &out);
  TEST_ASSERT_EQUAL_INT(KN_ST_ARMED, k.state);
  TEST_ASSERT_EQUAL_INT(1, out.enable);
}

void test_overcurrent_latches_a_fault(void) {
  static kn_t k; kn_init(&k);
  kn_in in; memset(&in, 0, sizeof(in));
  in.m_ok = in.p_ok = 1; in.vbus = KN_V_BUS_NOM; in.hw_ready = 1;
  kn_out out;
  for (int i = 0; i < 100; i++) kn_tick(&k, &in, &out);
  TEST_ASSERT_EQUAL_INT(KN_E_OK, kn_cmd_arm(&k));
  in.iq = 2.0f * KN_I_PEAK;
  for (int i = 0; i < 10; i++) kn_tick(&k, &in, &out);
  TEST_ASSERT_EQUAL_INT(KN_ST_FAULT, k.state);
  TEST_ASSERT_TRUE((k.fault & KN_F_OVERCURRENT) != 0);
  TEST_ASSERT_EQUAL_INT(0, out.enable);
  in.iq = 0.0f;
  kn_tick(&k, &in, &out);
  TEST_ASSERT_EQUAL_INT(KN_E_OK, kn_cmd_clear_fault(&k));
  TEST_ASSERT_EQUAL_INT(KN_ST_DISARMED, k.state);
}

int main(void) {
  UNITY_BEGIN();
  RUN_TEST(test_abs_full_turn);
  RUN_TEST(test_frame_roundtrip);
  RUN_TEST(test_boot_is_disarmed_and_arming_needs_a_resolved_vernier);
  RUN_TEST(test_overcurrent_latches_a_fault);
  return UNITY_END();
}
