// KnuckleSandwich joint firmware: XIAO ESP32-S3 + SimpleFOC (DRV8316 Mini v2.3, 3-PWM) + MT6701 (SSI) + AS5600 (I2C).
//
// Split of work:
//   fast loop  (core 1, task "foc")   SimpleFOC loopFOC(): current sense, current PI, SVPWM. Called as fast as it can.
//   slow tick  (same task, 1 kHz)     read both encoders, kn_tick() (the shared control core), hand iq_ref to SimpleFOC.
//   comms      (Arduino loop, core 0) USB serial protocol, CAN, telemetry. Shares the core state under a mutex.
//
// Everything that decides anything lives in lib/knuckle_core (plain C, identical on the host). This file only moves bytes
// between hardware and that core. STATUS: compiled with PlatformIO; not yet run on a board (no board existed when this was
// generated). First power-up: follow README.md, disarmed, motor phases disconnected.
#include <Arduino.h>
#include <SimpleFOC.h>
#include <SPI.h>
#include <Wire.h>
#include <Preferences.h>
extern "C" {
#include "kn_core.h"
}
#include "kn_pins.h"
#include "kn_hello.h"
#if KN_ENABLE_CAN
#include "can_link.h"
#endif

// ------------------------------------------------------------------------------------------------ globals
static kn_t core;
static kn_link_t link_usb;
static SemaphoreHandle_t core_mtx;
static Preferences prefs;

static BLDCMotor motor = BLDCMotor(MOTOR_POLE_PAIRS, MOTOR_R_OHM, NOT_SET, MOTOR_L_H);
static BLDCDriver3PWM driver = BLDCDriver3PWM(PIN_PWM_A, PIN_PWM_B, PIN_PWM_C, PIN_EN);
static InlineCurrentSense cs = InlineCurrentSense(CS_MV_PER_A, PIN_CS_A, PIN_CS_B, NOT_SET);   // third phase is computed

// ------------------------------------------------------------------------------------------------ MT6701 over SSI (own SPI bus)
// Frame (SPI mode 2, capture on the falling edge): 1 dummy bit, 14 bit angle, 4 bit status, 6 bit CRC (x^6 + x + 1 over angle+status).
class MT6701SSI : public Sensor {
 public:
  MT6701SSI(SPIClass *s, int cs_pin) : spi(s), cs(cs_pin) {}
  void init() override {
    pinMode(cs, OUTPUT); digitalWrite(cs, HIGH);
    spi->begin(PIN_MT_CLK, PIN_MT_DO, -1, -1);
    this->Sensor::init();
  }
  float getSensorAngle() override {
    uint32_t v;
    spi->beginTransaction(SPISettings(1000000, MSBFIRST, SPI_MODE2));
    digitalWrite(cs, LOW);
    v = spi->transfer32(0);
    digitalWrite(cs, HIGH);
    spi->endTransaction();
    uint32_t angle = (v >> 17) & 0x3FFF, status = (v >> 13) & 0xF, crc = (v >> 7) & 0x3F;
    uint32_t data = (angle << 4) | status;
    ok = (crc == crc6(data));
    if (ok) { last = (float)angle * (_2PI / 16384.0f); status_bits = (uint8_t)status; }
    else bad++;
    return last;                                            // on a bad frame hold the last good angle; the core is told through ok
  }
  bool ok = false; float last = 0.0f; uint8_t status_bits = 0; uint32_t bad = 0;
 private:
  static uint32_t crc6(uint32_t d18) {
    uint32_t crc = 0;
    for (int i = 17; i >= 0; i--) {
      uint32_t fb = ((crc >> 5) & 1u) ^ ((d18 >> i) & 1u);
      crc = (crc << 1) & 0x3Fu;
      if (fb) crc ^= 0x03u;
    }
    return crc;
  }
  SPIClass *spi; int cs;
};
static SPIClass spi_motor_enc(FSPI);
static MT6701SSI sensor_m(&spi_motor_enc, PIN_MT_CSN);

// ------------------------------------------------------------------------------------------------ AS5600 over I2C (pinion encoder)
// AS5600 map used: 0x0B STATUS (MD bit5, ML bit4, MH bit3), 0x0C-0x0D RAW ANGLE (12 bit, unscaled)
static bool as5600_read(float *angle, bool *magnet_ok) {
  Wire.beginTransmission(0x36); Wire.write(0x0B);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom((uint8_t)0x36, (uint8_t)3) != 3) return false;
  uint8_t st = Wire.read();
  uint16_t raw = (uint16_t)(Wire.read() & 0x0F) << 8;
  raw |= Wire.read();
  *angle = (float)raw * (_2PI / 4096.0f);
  *magnet_ok = (st & 0x20) && !(st & 0x10) && !(st & 0x08);       // MD set, ML and MH clear
  return true;
}

// ------------------------------------------------------------------------------------------------ calibration storage
static float stored_zero_el = 0.0f; static int stored_dir = 0; static float stored_cs_sign = 1.0f;

static void load_calibration() {
  prefs.begin("knuckle", true);
  float om = prefs.getFloat("off_m", NAN), op = prefs.getFloat("off_p", NAN);
  stored_zero_el = prefs.getFloat("zero_el", NAN);
  stored_dir = prefs.getInt("dir", 0);
  prefs.end();
  if (om == om && op == op) { core.abs.off_m = om; core.abs.off_p = op; }
}
static void save_offsets() {
  prefs.begin("knuckle", false);
  prefs.putFloat("off_m", core.abs.off_m); prefs.putFloat("off_p", core.abs.off_p);
  prefs.end();
}
static void save_align() {
  prefs.begin("knuckle", false);
  prefs.putFloat("zero_el", motor.zero_electric_angle); prefs.putInt("dir", (int)motor.sensor_direction);
  prefs.end();
}

// ------------------------------------------------------------------------------------------------ driver fault clear (nSLEEP pulse)
static void drv_clear_fault() {
  digitalWrite(PIN_EN, LOW); delayMicroseconds(30); digitalWrite(PIN_EN, HIGH);   // 20-40 us low pulse clears a latched fault
  delayMicroseconds(300);
}

// ------------------------------------------------------------------------------------------------ motor setup
static bool motor_setup(bool run_alignment) {
  driver.voltage_power_supply = V_BUS_NOM;
  driver.pwm_frequency = 20000;                                    // low-side sensing needs the ADC read (about 10 us) inside the PWM period
  driver.voltage_limit = V_BUS_NOM * 0.95f;
  if (!driver.init()) return false;
  motor.linkDriver(&driver);
  cs.linkDriver(&driver);
  if (cs.init() != 1) return false;
  motor.linkCurrentSense(&cs);
  motor.linkSensor(&sensor_m);
  motor.torque_controller = TorqueControlType::foc_current;
  motor.controller = MotionControlType::torque;
  motor.foc_modulation = FOCModulationType::SpaceVectorPWM;
  motor.voltage_limit = V_BUS_NOM * 0.577f * 0.95f;               // phase voltage limit of SVPWM
  motor.current_limit = KN_I_PEAK;
  motor.PID_current_q.P = CUR_KP; motor.PID_current_q.I = CUR_KI;
  motor.PID_current_d.P = CUR_KP; motor.PID_current_d.I = CUR_KI;
  motor.LPF_current_q.Tf = 0.0005f; motor.LPF_current_d.Tf = 0.0005f;
  bool have_cal = (stored_zero_el == stored_zero_el) && stored_dir != 0;
  if (run_alignment) {                                            // find the electrical zero and the sensor direction (the rotor moves a little)
    motor.sensor_direction = Direction::UNKNOWN;
    motor.zero_electric_angle = NOT_SET;
  } else if (have_cal) {                                          // SimpleFOC 2.4: preset both and initFOC() skips the alignment
    motor.sensor_direction = stored_dir > 0 ? Direction::CW : Direction::CCW;
    motor.zero_electric_angle = stored_zero_el;
  } else {
    return false;                                                 // not calibrated: stay disarmed, no motion at boot
  }
  motor.init();
  return motor.initFOC() == 1;
}
static bool joint_ready = false;

// Platform commands that need hardware: ALIGN (electrical zero and sensor direction), SAVE (offsets to flash), REBOOT.
extern "C" int kn_platform_cmd(uint8_t type, const uint8_t *p, uint16_t n) {
  (void)p; (void)n;
  switch (type) {
    case KN_M_ALIGN: {
      if (core.state != KN_ST_DISARMED && core.state != KN_ST_BOOT) return KN_E_STATE;
      // Runs inside the comms task with the core mutex held: the control task waits. About 2 s, the rotor moves a little.
      bool ok = motor_setup(true);
      if (ok) { save_align(); joint_ready = true; }
      return ok ? KN_E_OK : KN_E_STATE;
    }
    case KN_M_SAVE: save_offsets(); core.offsets_changed = 0; return KN_E_OK;
    case KN_M_REBOOT: if (core.state == KN_ST_ARMED || core.state == KN_ST_IDENT) return KN_E_STATE; ESP.restart(); return KN_E_OK;
    default: return KN_E_UNKNOWN;
  }
}

// ------------------------------------------------------------------------------------------------ control task
static void foc_task(void *) {
  uint32_t next_us = micros();
  bool was_enabled = false;
  for (;;) {
    if (joint_ready) motor.loopFOC();
    uint32_t now = micros();
    if ((int32_t)(now - next_us) >= 0) {
      next_us += 1000;
      if ((int32_t)(now - next_us) > 5000) next_us = now + 1000;        // fell far behind (alignment, flash write): do not burst
      kn_in in; kn_out out;
      float ang_p = 0.0f; bool p_ok = false, mag_ok = false;
      p_ok = as5600_read(&ang_p, &mag_ok) && mag_ok;
      if (!joint_ready) sensor_m.getSensorAngle();                       // keep the motor encoder alive while FOC is not running
      // Signs: the core wants angles that grow with positive current (motor) and with output rotation (pinion). The motor sensor
      // direction comes from alignment; the reducer and the pinion mesh may reverse the sense (KN_MOTOR_SIGN, KN_PIN_SIGN in kn_hw.h).
      float th_m = sensor_m.last, dir_m = (float)(motor.sensor_direction == Direction::CCW ? -1 : 1) * (float)KN_MOTOR_SIGN;
      if (dir_m < 0) th_m = _2PI - th_m;
      if (KN_PIN_SIGN < 0) ang_p = _2PI - ang_p;
      in.t_us = now; in.theta_m = th_m; in.theta_p = ang_p;
      in.m_ok = sensor_m.ok; in.p_ok = p_ok; in.hw_ready = joint_ready;
      in.iq = joint_ready ? motor.current.q : 0.0f;
      in.i_phase_max = fabsf(in.iq);
      float vb = V_BUS_NOM; int vb_ok = 0;
#if !KN_HAVE_VBUS_ADC
      float ext; if (kn_link_vbus(&link_usb, &ext)) { vb = ext; vb_ok = 1; }
#endif
      in.vbus = vb; in.vbus_ok = (uint8_t)vb_ok;
      in.drv_fault = 0;
      xSemaphoreTake(core_mtx, portMAX_DELAY);
      kn_tick(&core, &in, &out);
      if (core.offsets_changed) { save_offsets(); core.offsets_changed = 0; }
      xSemaphoreGive(core_mtx);
      if (joint_ready) {
        if (out.enable && !was_enabled) { if (core.fault == 0) { drv_clear_fault(); motor.enable(); } }
        if (!out.enable && was_enabled) motor.disable();
        was_enabled = out.enable;
        motor.target = out.enable ? out.iq_ref : 0.0f;
        motor.move();
      }
    }
    if (!joint_ready) vTaskDelay(1);
  }
}

// ------------------------------------------------------------------------------------------------ setup and comms loop
void setup() {
  Serial.begin(115200);                                              // USB CDC: the baud rate is ignored
  pinMode(PIN_EN, OUTPUT); digitalWrite(PIN_EN, HIGH);
  Wire.begin(PIN_SDA, PIN_SCL, 400000);
  core_mtx = xSemaphoreCreateMutex();
  kn_init(&core); kn_link_init(&link_usb);
  load_calibration();
  sensor_m.init();
  joint_ready = motor_setup(false);                                  // false: no alignment spin at power-up; uses stored calibration
  if (joint_ready) motor.disable();
#if KN_ENABLE_CAN
  can_begin(PIN_CAN_TX, PIN_CAN_RX, CAN_BITRATE);
#endif
  xTaskCreatePinnedToCore(foc_task, "foc", 8192, nullptr, 5, nullptr, 1);
}

void loop() {
  static uint8_t rx[512], tx[4096];
  size_t tx_n = 0;
  int n = Serial.available();
  if (n > 0) {
    if (n > (int)sizeof(rx)) n = sizeof(rx);
    n = Serial.readBytes(rx, n);
    xSemaphoreTake(core_mtx, portMAX_DELAY);
    tx_n += kn_link_rx(&link_usb, &core, rx, (size_t)n, tx + tx_n, sizeof(tx) - tx_n, KN_HELLO_JSON);
    xSemaphoreGive(core_mtx);
  }
  xSemaphoreTake(core_mtx, portMAX_DELAY);
  tx_n += kn_link_tick(&link_usb, &core, tx + tx_n, sizeof(tx) - tx_n);
  xSemaphoreGive(core_mtx);
  if (tx_n && Serial.availableForWrite() >= (int)tx_n) Serial.write(tx, tx_n);   // drop telemetry rather than block when the host is slow
#if KN_ENABLE_CAN
  can_service(&core, core_mtx);
#endif
  vTaskDelay(1);
}
