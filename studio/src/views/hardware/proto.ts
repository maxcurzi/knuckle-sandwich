/** The joint's USB protocol (firmware/template/PROTOCOL.md, version 1): COBS frames with a CRC16, and the 60 byte telemetry record.
 *  The same code talks to a real board over Web Serial and to the virtual joint in this page. */

export const T = {
  HELLO: 0x01, ARM: 0x02, DISARM: 0x03, CLEAR: 0x04, MOVE: 0x10, STREAM: 0x11, VELOCITY: 0x12, TORQUE: 0x13, POLICY: 0x14, IDLE: 0x15, HEARTBEAT: 0x16,
  SET_PARAM: 0x20, GET_PARAM: 0x21, TLM_CFG: 0x30, ZERO: 0x40, IDENT: 0x41, ALIGN: 0x42, SAVE: 0x43, REBOOT: 0x44,
  HELLO_R: 0x81, ACK: 0x82, NAK: 0x83, PARAM_R: 0x84, TLM: 0x90, EVENT: 0x91,
} as const;
export const MAX_PAYLOAD = 2048, TLM_LEN = 60;

export function crc16(d: Uint8Array): number {
  let c = 0xffff;
  for (const b of d) { c ^= b << 8; for (let i = 0; i < 8; i++) c = c & 0x8000 ? ((c << 1) ^ 0x1021) & 0xffff : (c << 1) & 0xffff; }
  return c;
}
export function cobsEncode(data: Uint8Array): Uint8Array {
  const out: number[] = [0]; let pos = 0, code = 1;
  for (const b of data) {
    if (b === 0) { out[pos] = code; code = 1; pos = out.length; out.push(0); }
    else { out.push(b); code++; if (code === 0xff) { out[pos] = code; code = 1; pos = out.length; out.push(0); } }
  }
  out[pos] = code;
  return Uint8Array.from(out);
}
export function cobsDecode(d: Uint8Array): Uint8Array | null {
  const out: number[] = []; let i = 0;
  while (i < d.length) {
    const code = d[i++];
    if (code === 0 || i + code - 1 > d.length) return null;
    for (let k = 0; k < code - 1; k++) out.push(d[i + k]);
    i += code - 1;
    if (code !== 0xff && i < d.length) out.push(0);
  }
  return Uint8Array.from(out);
}
export function buildFrame(type: number, seq: number, payload: Uint8Array = new Uint8Array(0)): Uint8Array {
  if (payload.length > MAX_PAYLOAD) throw new Error("payload too long");
  const raw = new Uint8Array(4 + payload.length + 2);
  raw[0] = type; raw[1] = seq & 0xff; raw[2] = payload.length & 0xff; raw[3] = payload.length >> 8; raw.set(payload, 4);
  const c = crc16(raw.subarray(0, 4 + payload.length));
  raw[4 + payload.length] = c & 0xff; raw[5 + payload.length] = c >> 8;
  const enc = cobsEncode(raw), out = new Uint8Array(enc.length + 1);
  out.set(enc); return out;
}
export interface Frame { type: number; seq: number; payload: Uint8Array }
/** Feed bytes as they come; complete, valid frames come out. Bad frames are counted and dropped, as on the joint. */
export class Parser {
  private buf: number[] = []; bad = 0;
  feed(bytes: Uint8Array): Frame[] {
    const out: Frame[] = [];
    for (const b of bytes) {
      if (b !== 0) { this.buf.push(b); if (this.buf.length > MAX_PAYLOAD * 2) { this.buf = []; this.bad++; } continue; }
      if (!this.buf.length) continue;
      const raw = cobsDecode(Uint8Array.from(this.buf)); this.buf = [];
      if (!raw || raw.length < 6) { this.bad++; continue; }
      const len = raw[2] | (raw[3] << 8);
      if (raw.length !== 4 + len + 2) { this.bad++; continue; }
      const crc = raw[4 + len] | (raw[5 + len] << 8);
      if (crc16(raw.subarray(0, 4 + len)) !== crc) { this.bad++; continue; }
      out.push({ type: raw[0], seq: raw[1], payload: raw.slice(4, 4 + len) });
    }
    return out;
  }
}

export const f32 = (...v: number[]) => { const b = new DataView(new ArrayBuffer(4 * v.length)); v.forEach((x, i) => b.setFloat32(i * 4, x, true)); return new Uint8Array(b.buffer); };
export const readF32 = (p: Uint8Array, at = 0) => new DataView(p.buffer, p.byteOffset, p.byteLength).getFloat32(at, true);

export interface Tlm {
  t_us: number; state: number; mode: number; fault: number; flags: number; limit: number; ident: number;
  q: number; qm: number; q_hat: number; w_hat: number; wm_hat: number; iq: number; iq_ref: number; th_ref: number; tw: number; th: number; vbus: number; d_hat: number;
}
export const TLM_FLOATS = ["q", "qm", "q_hat", "w_hat", "wm_hat", "iq", "iq_ref", "th_ref", "tw", "th", "vbus", "d_hat"] as const;
export function encodeTlm(t: Tlm): Uint8Array {
  const b = new DataView(new ArrayBuffer(TLM_LEN));
  b.setUint32(0, t.t_us >>> 0, true); b.setUint8(4, t.state); b.setUint8(5, t.mode); b.setUint16(6, t.fault, true); b.setUint16(8, t.flags, true); b.setUint8(10, t.limit); b.setUint8(11, t.ident);
  TLM_FLOATS.forEach((k, i) => b.setFloat32(12 + i * 4, t[k], true));
  return new Uint8Array(b.buffer);
}
export function decodeTlm(p: Uint8Array): Tlm {
  if (p.length !== TLM_LEN) throw new Error(`telemetry record is ${p.length} bytes, expected ${TLM_LEN}`);
  const b = new DataView(p.buffer, p.byteOffset, p.byteLength);
  const t = { t_us: b.getUint32(0, true), state: b.getUint8(4), mode: b.getUint8(5), fault: b.getUint16(6, true), flags: b.getUint16(8, true), limit: b.getUint8(10), ident: b.getUint8(11) } as Tlm;
  TLM_FLOATS.forEach((k, i) => { t[k] = b.getFloat32(12 + i * 4, true); });
  return t;
}

export const STATE = ["boot", "disarmed", "armed", "calibrating", "identifying", "fault"] as const;
export const MODE = ["idle", "position", "stream", "velocity", "torque", "policy track", "policy swing-up"] as const;
export const LIMIT = ["", "peak current", "winding temperature", "housing temperature", "driver heat budget", "user limit"];
export const IDENT_PHASE = ["", "breakaway", "velocity stairs", "backlash", "multisine", "heat", "done", "aborted"];
export const NAK_WHY: Record<number, string> = { 1: "the joint is in the wrong state for that", 2: "the value is out of range", 3: "a fault is present", 4: "the absolute position is not resolved yet", 5: "the joint does not know that command", 6: "that policy is not in this firmware" };
export const FAULTS = ["over-current", "winding too hot", "housing too hot", "driver heat budget used up", "motor encoder bad", "output encoder bad", "encoders disagree", "stall", "command went stale", "bus voltage low", "bus voltage high", "driver fault", "absolute position lost", "calibration aborted", "bad input value"];
export const faultNames = (bits: number, names: string[] = FAULTS) => names.filter((_, i) => bits & (1 << i));

export interface Hello { proto: number; fw: string; joint: string; build: string; virtual?: boolean; limits?: Record<string, number>; faults?: string[]; [k: string]: unknown }
export const decodeHello = (p: Uint8Array): Hello => JSON.parse(new TextDecoder().decode(p));
