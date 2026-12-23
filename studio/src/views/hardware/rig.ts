/** Everything about the connection that must not live in React state: the session, the live buffers, the recordings. React reads it ten times a second. */
import { loadCore, type Core, type PlantFile } from "../../core";
import { ScopeBuffer } from "../../kit";
import { identify, Shadow, type FitResult, type Iter, type Log } from "./fit";
import { faultNames, type Hello, type Tlm } from "./proto";
import { openSerial, closeHook, Session } from "./session";
import { VirtualJoint } from "./virtual";

export class Recorder {
  cols = ["t", "q", "qm", "q_hat", "w_hat", "iq", "iq_ref", "th_ref", "tw", "th", "state", "mode", "fault"] as const;
  rows: number[][] = []; on = false;
  clear() { this.rows = []; }
  push(t: number, x: Tlm) { this.rows.push([t, x.q, x.qm, x.q_hat, x.w_hat, x.iq, x.iq_ref, x.th_ref, x.tw, x.th, x.state, x.mode, x.fault]); }
  get seconds() { return this.rows.length > 1 ? this.rows.at(-1)![0] - this.rows[0][0] : 0; }
  csv() { return `${this.cols.join(",")}\n${this.rows.map((r) => r.map((v, i) => (i === 0 ? v.toFixed(6) : Number.isInteger(v) ? v : v.toPrecision(7))).join(",")).join("\n")}\n`; }
  log(): Log { const n = this.rows.length; return { t: Float64Array.from(this.rows, (r) => r[0]), q: Float64Array.from(this.rows, (r) => r[1]), iq_ref: Float64Array.from(this.rows, (r) => r[6]), n }; }
}

export type IdentState = { phase: "idle" | "running" | "fitting" | "done" | "failed"; error?: string; iters: Iter[]; result?: FitResult; started?: number };

export class Rig {
  core: Core | null = null; plant: PlantFile | null = null;
  session: Session | null = null; virtual: VirtualJoint | null = null; hello: Hello | null = null;
  scope = new ScopeBuffer(3, 60000); current = new ScopeBuffer(2, 60000);
  rec = new Recorder(); ident = new Recorder(); identState: IdentState = { phase: "idle", iters: [] };
  live: Tlm | null = null; tNow = 0; sim: Shadow | null = null; note = ""; version = 0;
  private tOff = 0; private tPrev = -1; private wasIdent = false; private listeners = new Set<() => void>();
  subscribe(f: () => void) { this.listeners.add(f); return () => { this.listeners.delete(f); }; }
  private changed() { this.version++; this.listeners.forEach((f) => f()); }

  async ensureCore() { if (!this.core) this.core = await loadCore(); return this.core; }
  private attach(s: Session, hello: Hello) {
    this.session = s; this.hello = hello; this.tOff = 0; this.tPrev = -1; this.scope.clear(); this.current.clear(); this.rec.clear(); this.ident.clear(); this.identState = { phase: "idle", iters: [] }; this.live = null; this.wasIdent = false;
    this.sim?.free(); this.sim = this.core && this.plant ? new Shadow(this.core, this.plant) : null;
    s.onTlm.push((x) => this.take(x)); s.onClose.push(() => { this.session = null; this.virtual?.close(); this.virtual = null; this.sim?.free(); this.sim = null; this.changed(); });
    void s.tlmRate(250).catch(() => { /* the default rate is 250 Hz anyway */ });
    this.changed();
  }
  private take(x: Tlm) {
    let t = x.t_us * 1e-6 + this.tOff;
    if (this.tPrev >= 0 && t < this.tPrev - 1000) { this.tOff += 4294.967296; t += 4294.967296; }      // the microsecond clock wraps after 71 minutes
    this.tPrev = t; this.tNow = t; this.live = x;
    const qs = this.sim ? this.sim.push(t, x.q, x.w_hat, x.iq_ref) : NaN;
    this.scope.push(t, [x.state >= 2 ? x.th_ref : NaN, x.q, qs]); this.current.push(t, [x.iq, x.iq_ref]);
    if (this.rec.on) this.rec.push(t, x);
    if (this.identState.phase === "running") {
      this.ident.push(t, x);
      if (this.wasIdent && x.state !== 4) { this.wasIdent = false; void this.fit(); }
      if (x.state === 4) this.wasIdent = true;
    }
  }
  async connectUsb(plant: PlantFile | null) {
    this.plant = plant; await this.ensureCore();
    const wire = await openSerial(); const s = new Session(wire, "usb"); closeHook.set(wire, () => void s.close(false));
    try { const h = await s.open(); this.attach(s, h); } catch (e) { await s.close(false); throw e; }
  }
  async connectVirtual(plant: PlantFile, name = "Joint") {
    this.plant = plant; const core = await this.ensureCore();
    const v = new VirtualJoint(core, plant, { name }); const s = new Session(v, "virtual"); this.virtual = v; v.start();
    try { const h = await s.open(); this.attach(s, h); } catch (e) { await s.close(false); throw e; }
  }
  async disconnect() { await this.session?.close(true); }
  get connected() { return !!this.session; }
  get faults() { return this.live ? faultNames(this.live.fault, this.hello?.faults) : []; }

  async runIdent() {
    const s = this.session; if (!s) return;
    this.ident.clear(); this.identState = { phase: "running", iters: [], started: this.tNow }; this.wasIdent = false; if (this.virtual) this.virtual.speed = 8; this.changed();
    try { await s.ident(); } catch (e) { this.identState = { phase: "failed", error: (e as Error).message, iters: [] }; if (this.virtual) this.virtual.speed = 1; this.changed(); }
  }
  private async fit() {
    if (this.virtual) this.virtual.speed = 1;
    if (!this.core || !this.plant) { this.identState = { phase: "failed", error: "The design has no plant.json to compare against.", iters: [] }; this.changed(); return; }
    if (this.ident.rows.length < 200) { this.identState = { phase: "failed", error: "The identification ended before enough telemetry came in.", iters: [] }; this.changed(); return; }
    this.identState = { ...this.identState, phase: "fitting", iters: [] }; this.changed();
    try {
      const result = await identify(this.core, this.plant, this.ident.log(), (it) => { this.identState = { ...this.identState, iters: [...this.identState.iters, it] }; this.changed(); });
      this.identState = { ...this.identState, phase: "done", result }; this.changed();
    } catch (e) { this.identState = { ...this.identState, phase: "failed", error: (e as Error).message }; this.changed(); }
  }
  /** Fit a log that was recorded earlier, e.g. with the Record button. */
  async fitRecording() { this.ident.rows = this.rec.rows.slice(); this.identState = { phase: "running", iters: [] }; await this.fit(); }
}
