/* Wire protocol: COBS framed, CRC16 protected packets over USB serial, and compact 8 byte CAN frames.
 * All multi-byte values are little endian. See firmware/template/PROTOCOL.md for the full table. */
#include <math.h>
#include <string.h>
#include "kn_core.h"

uint16_t kn_crc16(const uint8_t *d, size_t n) {          /* CRC-16/CCITT-FALSE: poly 0x1021, init 0xFFFF */
  uint16_t c = 0xFFFFu;
  for (size_t i = 0; i < n; i++) {
    c ^= (uint16_t)((uint16_t)d[i] << 8);
    for (int b = 0; b < 8; b++) c = (c & 0x8000u) ? (uint16_t)((c << 1) ^ 0x1021u) : (uint16_t)(c << 1);
  }
  return c;
}

size_t kn_cobs_encode(const uint8_t *in, size_t n, uint8_t *out) {
  size_t ci = 0, oi = 1, code_pos = 0;
  uint8_t code = 1;
  for (size_t i = 0; i < n; i++) {
    if (in[i] == 0) { out[code_pos] = code; code = 1; code_pos = oi++; }
    else {
      out[oi++] = in[i];
      if (++code == 0xFF) { out[code_pos] = code; code = 1; code_pos = oi++; }
    }
  }
  (void)ci;
  out[code_pos] = code;
  return oi;
}

size_t kn_cobs_decode(const uint8_t *in, size_t n, uint8_t *out) {
  size_t oi = 0, i = 0;
  while (i < n) {
    uint8_t code = in[i++];
    if (code == 0) return 0;
    for (uint8_t j = 1; j < code; j++) {
      if (i >= n) return 0;
      out[oi++] = in[i++];
    }
    if (code != 0xFF && i < n) out[oi++] = 0;
  }
  return oi;
}

__attribute__((weak)) int kn_platform_cmd(uint8_t type, const uint8_t *payload, uint16_t n) { (void)type; (void)payload; (void)n; return KN_E_UNKNOWN; }

static void put_f32(uint8_t *p, float v) { memcpy(p, &v, 4); }          /* the target is little endian IEEE754 as well */
static float get_f32(const uint8_t *p) { float v; memcpy(&v, p, 4); return v; }
static void put_u16(uint8_t *p, uint16_t v) { p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); }
static uint16_t get_u16(const uint8_t *p) { return (uint16_t)(p[0] | (p[1] << 8)); }
static void put_u32(uint8_t *p, uint32_t v) { for (int i = 0; i < 4; i++) p[i] = (uint8_t)(v >> (8 * i)); }

size_t kn_frame_build(uint8_t type, uint8_t seq, const uint8_t *payload, uint16_t len, uint8_t *out, size_t cap) {
  if (len > KN_FRAME_MAX) return 0;
  uint8_t raw[KN_FRAME_MAX + 8];
  raw[0] = type; raw[1] = seq; put_u16(raw + 2, len);
  if (len) memcpy(raw + 4, payload, len);
  uint16_t c = kn_crc16(raw, (size_t)4 + len);
  put_u16(raw + 4 + len, c);
  size_t n = (size_t)6 + len;
  if (cap < n + n / 254 + 3) return 0;
  size_t m = kn_cobs_encode(raw, n, out);
  out[m++] = 0;
  return m;
}

void kn_link_init(kn_link_t *l) {
  memset(l, 0, sizeof(*l));
  l->tlm_div = 4;                         /* 250 Hz until told otherwise */
  l->ext_vbus_age = 0xFFFFFFFFu;
}

void kn_pack_tlm(const kn_t *k, uint8_t *p) {
  memset(p, 0, KN_TLM_LEN);
  put_u32(p + 0, k->t_us);
  p[4] = k->state; p[5] = k->mode; put_u16(p + 6, k->fault);
  uint16_t flags = (uint16_t)((k->hold ? 1u : 0u) | (k->abs.valid ? 2u : 0u) | (k->stale_hold ? 4u : 0u));
  put_u16(p + 8, flags);
  p[10] = (uint8_t)k->limit_reason; p[11] = k->id.phase;
  float v[12] = { k->abs.q, k->abs.qm, k->qh, k->wh, k->wmh, k->iq_meas, k->iq_ref, k->th_ref,
                  k->th.tw, k->th.th, k->vbus, k->dh };
  for (int i = 0; i < 12; i++) put_f32(p + 12 + 4 * i, v[i]);
}

int kn_link_vbus(const kn_link_t *l, float *v) {
  if (l->ext_vbus_age < 1000u) { *v = l->ext_vbus; return 1; }
  return 0;
}

static size_t reply(kn_link_t *l, uint8_t type, const uint8_t *pl, uint16_t n, uint8_t *out, size_t cap) {
  return kn_frame_build(type, l->tx_seq++, pl, n, out, cap);
}
static size_t ack(kn_link_t *l, uint8_t req, int err, uint8_t *out, size_t cap) {
  uint8_t pl[2] = { req, (uint8_t)err };
  return err == 0 ? reply(l, KN_M_ACK, pl, 1, out, cap) : reply(l, KN_M_NAK, pl, 2, out, cap);
}

static size_t handle(kn_link_t *l, kn_t *k, uint8_t type, const uint8_t *p, uint16_t n, uint8_t *out, size_t cap, const char *hello) {
  int e = KN_E_OK;
  switch (type) {
    case KN_M_HELLO: {
      size_t len = hello ? strlen(hello) : 0;
      if (len > KN_FRAME_MAX) len = KN_FRAME_MAX;
      return reply(l, KN_M_HELLO_R, (const uint8_t *)hello, (uint16_t)len, out, cap); }
    case KN_M_ARM: e = kn_cmd_arm(k); break;
    case KN_M_DISARM: e = kn_cmd_disarm(k); break;
    case KN_M_CLEAR: e = kn_cmd_clear_fault(k); break;
    case KN_M_MOVE: e = n >= 12 ? kn_cmd_move(k, get_f32(p), get_f32(p + 4), get_f32(p + 8)) : KN_E_RANGE; break;
    case KN_M_STREAM: e = n >= 16 ? kn_cmd_stream(k, get_f32(p), get_f32(p + 4), get_f32(p + 8), get_f32(p + 12)) : KN_E_RANGE; break;
    case KN_M_VELOCITY: e = n >= 4 ? kn_cmd_velocity(k, get_f32(p)) : KN_E_RANGE; break;
    case KN_M_TORQUE: e = n >= 4 ? kn_cmd_torque(k, get_f32(p)) : KN_E_RANGE; break;
    case KN_M_POLICY: e = n >= 5 ? kn_cmd_policy(k, p[0], get_f32(p + 1)) : KN_E_RANGE; break;
    case KN_M_IDLE: e = kn_cmd_idle(k); break;
    case KN_M_HEARTBEAT:
      e = kn_cmd_heartbeat(k);
      if (n >= 4) { float v = get_f32(p); if (v == v && v > 0.0f && v < 100.0f) { l->ext_vbus = v; l->ext_vbus_age = 0; } }
      break;
    case KN_M_SET_PARAM:
      if (n < 5) { e = KN_E_RANGE; break; }
      e = kn_cmd_set_param(k, p[0], get_f32(p + 1));
      if (e == 0 && p[0] == KN_P_TLM_HZ) { float hz = k->p[KN_P_TLM_HZ]; l->tlm_div = hz < 1.0f ? 0 : (uint16_t)(1000.0f / hz + 0.5f); }
      break;
    case KN_M_GET_PARAM: {
      if (n < 1 || p[0] >= KN_P_N) { e = KN_E_UNKNOWN; break; }
      uint8_t pl[5]; pl[0] = p[0]; put_f32(pl + 1, k->p[p[0]]);
      return reply(l, KN_M_PARAM_R, pl, 5, out, cap); }
    case KN_M_TLM_CFG: {
      if (n < 2) { e = KN_E_RANGE; break; }
      uint16_t hz = get_u16(p);
      if (hz > 1000) { e = KN_E_RANGE; break; }
      l->tlm_div = hz == 0 ? 0 : (uint16_t)(1000u / hz);
      k->p[KN_P_TLM_HZ] = (float)hz; break; }
    case KN_M_ZERO: e = kn_cmd_zero_here(k, k->th_m_raw, k->th_p_raw); break;
    case KN_M_IDENT: e = kn_cmd_ident(k); break;
    default: e = kn_platform_cmd(type, p, n); break;
  }
  return ack(l, type, e, out, cap);
}

size_t kn_link_rx(kn_link_t *l, kn_t *k, const uint8_t *data, size_t n, uint8_t *out, size_t cap, const char *hello) {
  size_t w = 0;
  uint8_t dec[KN_FRAME_MAX + 16];
  for (size_t i = 0; i < n; i++) {
    uint8_t b = data[i];
    if (b != 0) {
      if (l->n < sizeof(l->buf)) l->buf[l->n++] = b; else l->overflow = 1;
      continue;
    }
    /* frame boundary */
    if (l->n && !l->overflow) {
      size_t m = kn_cobs_decode(l->buf, l->n, dec);
      int ok = 0;
      if (m >= 6) {
        uint16_t len = get_u16(dec + 2);
        if ((size_t)len + 6 == m && len <= KN_FRAME_MAX && kn_crc16(dec, m - 2) == get_u16(dec + m - 2)) {
          ok = 1;
          l->good++;
          w += handle(l, k, dec[0], dec + 4, len, out + w, cap - w, hello);
        }
      }
      if (!ok) l->bad++;
    } else if (l->n) l->bad++;
    l->n = 0; l->overflow = 0;
  }
  return w;
}

size_t kn_link_tick(kn_link_t *l, const kn_t *k, uint8_t *out, size_t cap) {
  size_t w = 0;
  if (l->ext_vbus_age < 0xFFFFFFF0u) l->ext_vbus_age++;
  if (k->fault != l->last_fault_reported || k->state != l->last_state_reported) {
    uint8_t pl[3]; put_u16(pl, k->fault); pl[2] = k->state;
    w += reply(l, KN_M_EVENT, pl, 3, out + w, cap - w);
    l->last_fault_reported = k->fault; l->last_state_reported = k->state;
  }
  if (l->tlm_div && ++l->tlm_cnt >= l->tlm_div) {
    l->tlm_cnt = 0;
    uint8_t pl[KN_TLM_LEN];
    kn_pack_tlm(k, pl);
    w += reply(l, KN_M_TLM, pl, KN_TLM_LEN, out + w, cap - w);
  }
  return w;
}

/* ------------------------------------------------------------------ CAN */
static int16_t sat16(float x) { return (int16_t)(x > 32767.0f ? 32767 : (x < -32768.0f ? -32768 : x)); }

int kn_can_rx(kn_t *k, uint16_t id, const uint8_t *d, uint8_t len) {
  if ((id & 0xFu) != KN_NODE_ID) return KN_E_UNKNOWN;
  switch (id >> 4) {
    case KN_CAN_F_CMD_TARGET:
      if (len < 8) return KN_E_RANGE;
      return kn_cmd_stream(k, get_f32(d), (float)(int16_t)get_u16(d + 4) * 0.01f, 0.0f, (float)(int16_t)get_u16(d + 6) * 0.001f);
    case KN_CAN_F_CMD_MODE:
      if (len < 1) return KN_E_RANGE;
      switch (d[0]) {
        case 1: return kn_cmd_arm(k);
        case 2: return kn_cmd_disarm(k);
        case 3: return kn_cmd_clear_fault(k);
        case 4: return kn_cmd_idle(k);
        case 5: return kn_cmd_heartbeat(k);
        case 6: return kn_cmd_move(k, k->qh, k->p[KN_P_VMAX], k->p[KN_P_AMAX]);   /* hold here */
        default: return KN_E_UNKNOWN;
      }
    default: return KN_E_UNKNOWN;
  }
}

int kn_can_status(const kn_t *k, int which, uint16_t *id, uint8_t *d) {
  memset(d, 0, 8);
  if (which == 0) {
    *id = (uint16_t)((KN_CAN_F_STATUS1 << 4) | KN_NODE_ID);
    put_f32(d, k->qh); put_u16(d + 4, (uint16_t)sat16(k->wh * 100.0f)); d[6] = k->state; d[7] = k->mode;
  } else {
    *id = (uint16_t)((KN_CAN_F_STATUS2 << 4) | KN_NODE_ID);
    put_u16(d, (uint16_t)sat16(k->iq_meas * 1000.0f));
    float tw = k->th.tw < 0.0f ? 0.0f : (k->th.tw > 255.0f ? 255.0f : k->th.tw);
    float th = k->th.th < 0.0f ? 0.0f : (k->th.th > 255.0f ? 255.0f : k->th.th);
    d[2] = (uint8_t)tw; d[3] = (uint8_t)th; put_u16(d + 4, k->fault); d[6] = (uint8_t)k->limit_reason;
    d[7] = (uint8_t)((k->hold ? 1u : 0u) | (k->abs.valid ? 2u : 0u) | (k->stale_hold ? 4u : 0u));
  }
  return 0;
}
