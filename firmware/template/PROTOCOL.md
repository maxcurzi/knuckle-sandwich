# Joint protocol, version 1

Two transports carry the same state: USB serial (everything) and CAN (command and status, compact). All numbers are little endian,
floats are IEEE 754 single precision, angles are radians, speeds rad/s, currents A, torques Nm, temperatures degC.
Angle 0 is the arm hanging down. Positive current turns the output towards positive angle.

## USB serial framing

One frame on the wire:

```
COBS( type u8 | seq u8 | len u16 | payload[len] | crc16 u16 ) 0x00
```

* COBS removes zero bytes, a single `0x00` ends the frame, so a host can re-synchronise at any time.
* `crc16` is CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF, no reflection) over `type seq len payload`.
* `seq` is the sender's own counter, it is not an acknowledgement number.
* Maximum payload 2048 bytes. Frames with a bad CRC or length are dropped silently and counted.
* The device does not need a baud rate (USB CDC). Start with `HELLO`.

### Host to joint

| type | name | payload | answer |
|---|---|---|---|
| 0x01 | HELLO | none | HELLO_R |
| 0x02 | ARM | none | ACK / NAK. Only possible when disarmed, no fault, the absolute position resolved. Arming means "hold here". |
| 0x03 | DISARM | none | ACK |
| 0x04 | CLEAR | none | ACK once the cause of every fault is gone, else NAK(3) |
| 0x10 | MOVE | th f32, vmax f32, amax f32 | ACK. Built-in profile to angle `th`. |
| 0x11 | STREAM | th f32, w f32, a f32, tau_ff f32 | ACK. Reference stream, must be refreshed within `cmd_timeout_ms`. |
| 0x12 | VELOCITY | w f32 | ACK (refresh like STREAM) |
| 0x13 | TORQUE | tau f32 (output Nm) | ACK (refresh like STREAM) |
| 0x14 | POLICY | mode u8 (5 track, 6 swingup), target f32 | ACK, NAK(6) if the policy is not in this firmware |
| 0x15 | IDLE | none | ACK, zero current |
| 0x16 | HEARTBEAT | optional vbus f32 | ACK. Keeps streaming modes alive. The optional bus voltage is used on boards with no bus-sense pin. |
| 0x20 | SET_PARAM | id u8, value f32 | ACK / NAK(2) out of range |
| 0x21 | GET_PARAM | id u8 | PARAM_R |
| 0x30 | TLM_CFG | rate_hz u16 (0 = off, up to 1000) | ACK |
| 0x40 | ZERO | none | ACK. Declare "the arm hangs down right now" (disarmed only). Then SAVE. |
| 0x41 | IDENT | none | ACK. Runs the friction and backlash identification (about 45 s). Log the telemetry. |
| 0x42 | ALIGN | none | ACK after about 2 s. Electrical alignment and sensor direction (disarmed only, the rotor moves a little). |
| 0x43 | SAVE | none | ACK. Writes the zero offsets to flash. |
| 0x44 | REBOOT | none | ACK |

### Joint to host

| type | name | payload |
|---|---|---|
| 0x81 | HELLO_R | UTF-8 JSON, see below |
| 0x82 | ACK | request type u8 |
| 0x83 | NAK | request type u8, reason u8 (1 wrong state, 2 out of range, 3 fault present, 4 absolute position not resolved, 5 unknown, 6 no such policy) |
| 0x84 | PARAM_R | id u8, value f32 |
| 0x90 | TLM | 60 byte telemetry record, at `tlm_hz` (default 250 Hz, up to 1 kHz) |
| 0x91 | EVENT | fault u16, state u8, sent whenever either changes |

### Telemetry record (type 0x90, 60 bytes)

| offset | type | field |
|---|---|---|
| 0 | u32 | t_us, microsecond clock |
| 4 | u8 | state: 0 boot, 1 disarmed, 2 armed, 3 calibrating, 4 identifying, 5 fault |
| 5 | u8 | mode: 0 idle, 1 position, 2 stream, 3 velocity, 4 torque, 5 policy track, 6 policy swing-up |
| 6 | u16 | fault bits, see the handshake |
| 8 | u16 | flags: bit0 holding at rest, bit1 absolute position valid, bit2 stale command forced a hold |
| 10 | u8 | current limit reason: 1 peak, 2 winding temperature, 3 housing temperature, 4 driver I2t, 5 user |
| 11 | u8 | identification phase |
| 12 | f32 | q, output angle from the absolute encoder chain |
| 16 | f32 | qm, motor angle (unwrapped) |
| 20 | f32 | q_hat, estimated output angle |
| 24 | f32 | w_hat, estimated output speed |
| 28 | f32 | wm_hat, estimated motor speed |
| 32 | f32 | iq, measured q current |
| 36 | f32 | iq_ref, current command |
| 40 | f32 | th_ref, reference the loop follows |
| 44 | f32 | tw, modelled winding temperature |
| 48 | f32 | th, modelled housing temperature |
| 52 | f32 | vbus |
| 56 | f32 | d_hat, estimated load disturbance (acceleration, rad/s2) |

### Handshake (HELLO_R)

A JSON object, at most 2048 bytes, with at least: `proto` (this document's version, 1), `fw`, `joint`, `build` (hash of the gains and
plant), `tlm` (record length and field list with offsets and types), `modes`, `states`, `faults` (bit names), `params` (id, name, unit,
range, default), `limits`, `encoders`, `can`. A host must refuse a `proto` it does not know.

### Safety behaviour a host can rely on

* The joint boots disarmed, and stays disarmed until ARM.
* Faults latch, drive the current to zero, and need CLEAR after the cause is gone: overcurrent, winding / housing temperature, driver
  I2t, motor or output encoder invalid, the two encoders disagreeing, stall, stale command, bus voltage (only where it is measured or
  sent in HEARTBEAT), driver fault, absolute position lost.
* A streaming command (STREAM, VELOCITY, TORQUE, POLICY) older than `cmd_timeout_ms` (default 250 ms) turns into "hold the present
  angle" and sets flag bit 2; two more seconds without a command disarm with the stale-command fault.

## CAN

500 kbit/s by default (250 kbit/s and 1 Mbit/s selectable at build time). Standard 11 bit ids, `id = function << 4 | node`, node 0..15 from the
firmware build. Always 8 data bytes.

| id | direction | content |
|---|---|---|
| 0x01 n | host to joint | TARGET: th f32, w i16 (0.01 rad/s), tau_ff i16 (1 mNm). Sets STREAM mode and refreshes the watchdog. |
| 0x02 n | host to joint | MODE: byte 0 = 1 arm, 2 disarm, 3 clear fault, 4 idle, 5 heartbeat, 6 hold here |
| 0x10 n | joint to host, 100 Hz | STATUS1: q f32, w i16 (0.01 rad/s), state u8, mode u8 |
| 0x11 n | joint to host, 100 Hz | STATUS2: iq i16 (mA), winding degC u8, housing degC u8, fault u16, limit reason u8, flags u8 |

Calibration, identification, parameters and telemetry are USB only.
