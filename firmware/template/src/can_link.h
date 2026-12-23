// CAN via the ESP32-S3 TWAI controller (needs an external transceiver: TJA1051 / SN65HVD230 on GPIO40 TX, GPIO41 RX).
// 8 byte frames, 11 bit id = function << 4 | node. See PROTOCOL.md.
#pragma once
#include <Arduino.h>
extern "C" {
#include "kn_core.h"
}
void can_begin(int tx_pin, int rx_pin, long bitrate);
void can_service(kn_t *core, SemaphoreHandle_t mtx);   // receive pending frames, send status at 100 Hz
