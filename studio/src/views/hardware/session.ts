/** One conversation with a joint, real or virtual: request and answer, the handshake, and telemetry going out to whoever listens. */
import { buildFrame, decodeHello, decodeTlm, f32, NAK_WHY, Parser, T, type Frame, type Hello, type Tlm } from "./proto";

export interface Wire { write(b: Uint8Array): void | Promise<void>; onData: ((b: Uint8Array) => void) | null; close(): Promise<void> | void }
export class JointError extends Error { constructor(msg: string, readonly reason = 0) { super(msg); } }
const NAME: Record<number, string> = { [T.ARM]: "Arm", [T.DISARM]: "Disarm", [T.CLEAR]: "Clear fault", [T.MOVE]: "Move", [T.IDLE]: "Idle", [T.IDENT]: "Identify", [T.ZERO]: "Set zero", [T.ALIGN]: "Align", [T.SAVE]: "Save", [T.TLM_CFG]: "Telemetry rate", [T.HELLO]: "Hello" };

export class Session {
  hello: Hello | null = null;
  last: Tlm | null = null; lastAt = 0; frames = 0;
  onTlm: ((t: Tlm) => void)[] = []; onEvent: ((fault: number, state: number) => void)[] = []; onClose: (() => void)[] = [];
  private parser = new Parser(); private seq = 0; private wait = new Map<number, { ok: (r: Frame) => void; no: (e: Error) => void; timer: number }>(); private helloWait: ((h: Hello) => void) | null = null; private closed = false;
  constructor(readonly wire: Wire, readonly kind: "usb" | "virtual") { wire.onData = (b) => this.feed(b); }
  get badFrames() { return this.parser.bad; }
  private feed(b: Uint8Array) {
    for (const f of this.parser.feed(b)) {
      this.frames++;
      if (f.type === T.TLM) { try { const t = decodeTlm(f.payload); this.last = t; this.lastAt = performance.now(); for (const h of this.onTlm) h(t); } catch { /* wrong length: dropped like the joint does */ } }
      else if (f.type === T.EVENT) { const d = new DataView(f.payload.buffer, f.payload.byteOffset, f.payload.byteLength); for (const h of this.onEvent) h(d.getUint16(0, true), d.getUint8(2)); }
      else if (f.type === T.HELLO_R) { try { const h = decodeHello(f.payload); this.helloWait?.(h); } catch { /* not JSON */ } }
      else if (f.type === T.ACK || f.type === T.NAK) { const req = f.payload[0], w = this.wait.get(req); if (w) { clearTimeout(w.timer); this.wait.delete(req); f.type === T.ACK ? w.ok(f) : w.no(new JointError(`${NAME[req] ?? "That"} was refused: ${NAK_WHY[f.payload[1]] ?? `reason ${f.payload[1]}`}.`, f.payload[1])); } }
    }
  }
  private async tx(type: number, payload?: Uint8Array) { if (this.closed) throw new JointError("The joint is not connected."); await this.wire.write(buildFrame(type, this.seq++, payload)); }
  async ask(type: number, payload?: Uint8Array, ms = 1500): Promise<void> {
    const p = new Promise<void>((ok, no) => { const timer = window.setTimeout(() => { this.wait.delete(type); no(new JointError(`The joint did not answer ${(NAME[type] ?? "that").toLowerCase()} in ${ms / 1000} s.`)); }, ms); this.wait.set(type, { ok: () => ok(), no, timer }); });
    await this.tx(type, payload); return p;
  }
  async open(): Promise<Hello> {
    const h = new Promise<Hello>((ok, no) => { this.helloWait = ok; window.setTimeout(() => no(new JointError("Nothing answered the hello. Is this the joint's USB port, and is the firmware running?")), 2500); });
    await this.tx(T.HELLO);
    const hello = await h; this.hello = hello;
    if (hello.proto !== 1) throw new JointError(`This joint speaks protocol ${hello.proto}; this page knows version 1 only.`);
    return hello;
  }
  arm = () => this.ask(T.ARM);
  disarm = () => this.ask(T.DISARM, undefined, 800);
  clear = () => this.ask(T.CLEAR);
  idle = () => this.ask(T.IDLE);
  move = (th: number, vmax: number, amax: number) => this.ask(T.MOVE, f32(th, vmax, amax));
  ident = () => this.ask(T.IDENT);
  tlmRate = (hz: number) => this.ask(T.TLM_CFG, Uint8Array.of(hz & 0xff, hz >> 8));
  async close(disarm = true) {
    if (this.closed) return;
    if (disarm) { try { await this.disarm(); } catch { /* already gone */ } }
    this.closed = true; for (const w of this.wait.values()) clearTimeout(w.timer); this.wait.clear();
    try { await this.wire.close(); } catch { /* ignore */ }
    for (const h of this.onClose) h();
  }
}

/** Web Serial. USB CDC has no baud rate that matters. Chrome and Edge only, and only on https or localhost. */
export const serialSupported = () => typeof navigator !== "undefined" && "serial" in navigator;
export async function openSerial(): Promise<Wire> {
  const nav = navigator as unknown as { serial: { requestPort: (o?: object) => Promise<SerialPortLike> } };
  const port = await nav.serial.requestPort();
  await port.open({ baudRate: 115200 });
  const reader = port.readable.getReader(), writer = port.writable.getWriter();
  const wire: Wire = { onData: null, write: (b) => writer.write(b), close: async () => { try { await reader.cancel(); } catch { /* */ } try { reader.releaseLock(); writer.releaseLock(); await port.close(); } catch { /* */ } } };
  (async () => { try { for (;;) { const { value, done } = await reader.read(); if (done) break; if (value) wire.onData?.(value); } } catch { /* unplugged */ } wire.onData?.(new Uint8Array(0)); closeHook.get(wire)?.(); })();
  return wire;
}
interface SerialPortLike { open(o: { baudRate: number }): Promise<void>; close(): Promise<void>; readable: ReadableStream<Uint8Array>; writable: WritableStream<Uint8Array> }
/** Called when the cable is pulled. */
export const closeHook = new WeakMap<Wire, () => void>();
