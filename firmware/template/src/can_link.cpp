#include "can_link.h"
#include "kn_pins.h"
#if KN_ENABLE_CAN
#include "driver/twai.h"

static bool can_ok = false;

void can_begin(int tx_pin, int rx_pin, long bitrate) {
  twai_general_config_t g = TWAI_GENERAL_CONFIG_DEFAULT((gpio_num_t)tx_pin, (gpio_num_t)rx_pin, TWAI_MODE_NORMAL);
  g.rx_queue_len = 16; g.tx_queue_len = 8;
  twai_timing_config_t t = TWAI_TIMING_CONFIG_500KBITS();
  if (bitrate == 1000000) { twai_timing_config_t t1 = TWAI_TIMING_CONFIG_1MBITS(); t = t1; }
  else if (bitrate == 250000) { twai_timing_config_t t2 = TWAI_TIMING_CONFIG_250KBITS(); t = t2; }
  twai_filter_config_t f = TWAI_FILTER_CONFIG_ACCEPT_ALL();
  can_ok = (twai_driver_install(&g, &t, &f) == ESP_OK) && (twai_start() == ESP_OK);
}

void can_service(kn_t *core, SemaphoreHandle_t mtx) {
  if (!can_ok) return;
  twai_message_t m;
  while (twai_receive(&m, 0) == ESP_OK) {
    if (m.extd || m.rtr) continue;
    xSemaphoreTake(mtx, portMAX_DELAY);
    kn_can_rx(core, (uint16_t)m.identifier, m.data, m.data_length_code);
    xSemaphoreGive(mtx);
  }
  static uint32_t last = 0;
  uint32_t now = millis();
  if (now - last >= 10) {                                   // 100 Hz status
    last = now;
    for (int w = 0; w < 2; w++) {
      twai_message_t o = {};
      uint16_t id; 
      xSemaphoreTake(mtx, portMAX_DELAY);
      kn_can_status(core, w, &id, o.data);
      xSemaphoreGive(mtx);
      o.identifier = id; o.data_length_code = 8;
      twai_transmit(&o, 0);                                 // never block the comms task on a busy bus
    }
  }
}
#else
void can_begin(int, int, long) {}
void can_service(kn_t *, SemaphoreHandle_t) {}
#endif
