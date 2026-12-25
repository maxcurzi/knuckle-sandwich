/** The page's side of the live joint: settings the panels change, buffers the scopes draw, and the clock that drives the worker. */
import { create } from "zustand";
import { loadCore, type Core, type PlantFile } from "../../core";
import { ScopeBuffer } from "../../kit";
import type { Firmware, Gains } from "./law";
import type { Job } from "./scenarios";
import { CH, type DriverSpec, type Frame, type FromTwin, type ToTwin } from "./twin.worker";

export type Who = "cascade" | "learned" | "classic" | "code" | "off";
export interface Rig {
  who: Who; job: Job; target: number;
  /** what hangs on the arm, kg; the rest are multiples of the data sheet */
  payload: number | null; friction: number; play: number; volts: number | null;
  speed: number; paused: boolean; gains: Gains | null;
  /** use the policy trained in this tab instead of the one from the build */ fresh: boolean;
  /** the text in the editor, and the version that was put at the wheel */ law: string; flying: string; lawError: string; fault: string; error: string; ready: boolean;
  /** a scene somebody asked for, until the live joint has taken it; then its title while it plays */ demo: Demo | null; showing: string;
}
/** A scene for the live joint: the conditions, and what happens when. Times are simulated seconds from a fresh start, hanging down. */
export interface Demo {
  title: string; who: Who; job?: Job; payload?: number | null; friction?: number; play?: number;
  /** target changes: [time, angle] */ moves: [number, number][]; /** pushes on the arm: [time, Nm, seconds] */ shoves?: [number, number, number][];
  /** the part worth seeing slowly: [from, to] */ slow?: [number, number]; end: number;
}
export const START_LAW = `// Runs 1000 times per second. Return the motor current in ampere.
// s: q (rad), w (rad/s), qm (motor angle), iq (A), tw (°C), limit (A)
// ref: q, w, a of the target.  mem: yours to keep.  p: the data sheet.
function control(s, ref, mem, p) {
  const e = ref.q - s.q, de = ref.w - s.w;
  const arm = (p.arm_m / 2 + p.payload_m) * p.arm_l * p.g;   // Nm at horizontal
  const torque = 25 * e + 0.8 * de + arm * Math.sin(ref.q);
  return torque / (p.Kt * p.ratio);
}`;
const KEEP = "knuckle.law";
const kept = () => { try { return localStorage.getItem(KEEP) || START_LAW; } catch { return START_LAW; } };
export const REST = { who: "cascade" as Who, job: "go" as Job, target: 0.8, payload: null, friction: 1, play: 1, volts: null, speed: 1, paused: false, gains: null, fresh: false, fault: "", lawError: "", error: "", ready: false, demo: null, showing: "" };
export const useRig = create<Rig>(() => ({ ...REST, law: kept(), flying: "" }));
export const setRig = useRig.setState;
export const keepLaw = (law: string) => { setRig({ law, lawError: "" }); try { localStorage.setItem(KEEP, law); } catch { /* private window: it lives until the tab closes */ } };

let shared: Promise<Core> | null = null;
/** One copy of the physics core for the whole page; workers get the compiled module. */
export const sharedCore = () => (shared ??= loadCore().catch((e) => { shared = null; throw e; }));

/** A worker with a queue in front, so nothing is lost while it starts. */
export class Post {
  private w: Worker | null = null; private wait: ToTwin[] = []; private up = false;
  constructor(readonly plant: PlantFile, readonly fw: Firmware | null, readonly hear: (m: FromTwin) => void, readonly broke: (m: string) => void) { void this.start(); }
  private async start() {
    try {
      const core = await sharedCore();
      if (this.dead) return;
      const w = (this.w = new Worker(new URL("./twin.worker.ts", import.meta.url), { type: "module" }));
      w.onmessage = (e: MessageEvent<FromTwin>) => { if (e.data.type === "ready") { this.up = true; for (const m of this.wait) w.postMessage(m); this.wait = []; } this.hear(e.data); };
      w.onerror = (e) => this.broke(e.message || "the simulation stopped");
      w.postMessage({ type: "init", module: core.module, plant: this.plant, fw: this.fw } satisfies ToTwin);
    } catch (e) { this.broke(e instanceof Error ? e.message : String(e)); }
  }
  private dead = false;
  send(m: ToTwin) { if (this.dead) return; if (this.up) this.w!.postMessage(m); else this.wait.push(m); }
  stop() { this.dead = true; this.w?.terminate(); this.w = null; }
}

let lives = 0;
export class Twin {
  readonly scopes = { angle: new ScopeBuffer(2), torque: new ScopeBuffer(2), current: new ScopeBuffer(3), speed: new ScopeBuffer(2), heat: new ScopeBuffer(3) };
  frame: Frame | null = null;
  readonly on = new Set<(f: Frame) => void>();
  /** share of real time the physics needs, smoothed */
  load = 0;
  private post: Post; private raf = 0; private last = 0; private asked = 0; private askedLaw = false; private owed = 0; private gone = false;
  private kept: ToTwin[] = [];
  /** one number per life: panels that belong to a twin are thrown away with it */
  readonly id = ++lives;
  constructor(readonly plant: PlantFile, readonly fw: Firmware | null) { this.post = this.open(); this.raf = requestAnimationFrame(this.loop); }
  private open() {
    return new Post(this.plant, this.fw, (m) => {
      if (m.type === "ready") setRig({ ready: true, error: "" });
      else if (m.type === "frame") this.take(m);
      else if (m.type === "lawError") setRig({ who: "off", lawError: m.message });
      else if (m.type === "error") { this.asked = 0; setRig({ error: m.message }); }
    }, (m) => { this.asked = 0; setRig({ error: m }); });
  }
  private take(f: Frame) {
    this.asked = 0;
    const n = CH.length, s = f.samples, { angle, torque, current, speed, heat } = this.scopes;
    for (let i = 0; i < s.length; i += n) {
      const t = s[i];
      angle.push(t, [s[i + 1], s[i + 2]]); speed.push(t, [s[i + 3], s[i + 4]]); current.push(t, [s[i + 5], s[i + 6], s[i + 7]]); torque.push(t, [s[i + 8], s[i + 9]]); heat.push(t, [s[i + 10], s[i + 11], s[i + 12]]);
    }
    if (f.ticks) this.load += ((f.work / f.ticks) - this.load) * 0.05; // ms of work per simulated ms
    this.frame = f;
    if (f.fault !== useRig.getState().fault) setRig({ fault: f.fault });
    // a scene starts when its reset has come through: simulated time jumps back
    if (this.film) { const t = f.state[0]; if (!this.film.on && t < 0.15) this.film.on = true; if (this.film.on) while (this.film.steps.length && t >= this.film.steps[0][0]) this.film.steps.shift()![1](); if (!this.film.steps.length) this.film = null; }
    for (const h of this.on) h(f);
  }
  private loop = (now: number) => {
    if (this.gone) return;
    this.raf = requestAnimationFrame(this.loop);
    const gap = Math.min(0.1, (now - this.last) / 1000); this.last = now;
    const { paused, speed, who, ready } = useRig.getState();
    if (paused) { this.owed = 0; return; }
    this.owed = Math.min(this.owed + gap * speed, 0.1 * Math.max(1, speed));
    if (this.asked) {
      // an endless loop in a hand-written law: the page is fine, the worker is not
      // (the person may have picked another controller meanwhile: what counts is who was flying when the question went out)
      if (now - this.asked > (this.askedLaw ? 3000 : 10_000)) {
        const law = this.askedLaw; this.restart();
        setRig(law ? { who: who === "code" ? "off" : who, lawError: "It did not return within 3 s. Is there an endless loop? The motor is off." } : {});
      }
      return;
    }
    if (!ready || this.owed < 1e-3) return;
    this.asked = now; this.askedLaw = this.flying === "code";
    this.post.send({ type: "tick", dt: this.owed, every: speed < 1 ? 1 : speed > 1 ? Math.round(4 * speed) : 4 });
    this.owed = 0;
  };
  send(m: ToTwin) {
    // remember the settings, not the pushes: a new worker has to be told them again. "set" always carries all of them
    if (m.type === "job" || m.type === "set") this.kept = [...this.kept.filter((k) => k.type !== m.type), m];
    this.post.send(m);
  }
  private flying: DriverSpec["kind"] = "off"; private wheel: DriverSpec | null = null;
  drive(driver: DriverSpec) { this.flying = driver.kind; this.wheel = driver; this.send({ type: "drive", driver }); }
  private film: { on: boolean; steps: [number, () => void][] } | null = null;
  /** Play a scene from the start. The conditions are already set; whoever touches the joint meanwhile simply joins in. */
  show(d: Demo) {
    const steps: [number, () => void][] = [
      ...d.moves.map(([t, q]): [number, () => void] => [t, () => setRig({ target: q })]),
      ...(d.shoves ?? []).map(([t, tau, seconds]): [number, () => void] => [t, () => this.send({ type: "shove", tau, seconds })]),
      ...(d.slow ? [[d.slow[0], () => setRig({ speed: 0.1 })], [d.slow[1], () => setRig({ speed: 1 })]] as [number, () => void][] : []),
      [d.end, () => setRig({ showing: "" })],
    ];
    this.clear(); this.send({ type: "reset", q: 0, warm: null });
    this.film = { on: false, steps: steps.sort((a, b) => a[0] - b[0]) };
  }
  cut() { this.film = null; setRig({ showing: "" }); }
  clear() { for (const b of Object.values(this.scopes)) b.clear(); }
  private restart() { this.post.stop(); this.asked = 0; setRig({ ready: false }); this.post = this.open(); for (const m of this.kept) this.post.send(m); if (this.wheel && this.wheel.kind !== "code") this.post.send({ type: "drive", driver: this.wheel }); }
  stop() { this.gone = true; cancelAnimationFrame(this.raf); this.post.stop(); setRig({ ready: false }); }
}
