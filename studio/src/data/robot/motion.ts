/** Moves the parts of a robot: motion.json lists its joints, this file turns joint values into one matrix per part.
 *  Axes are written for the model as it stands in assembly.glb, so a part's movement is simply the product of its joints' movements, from the chassis outwards. */
import { Matrix4, Vector3 } from "three";

export interface JointDef {
  id: string; slides: boolean;
  /** value in the model as drawn, mm or degrees; everything is measured from there */
  at: number; limits: [number, number] | null;
  point: [number, number, number]; way: [number, number, number];
  /** mm along the axis per turn, for a joint on a thread */
  pitch: number;
  after: string | null; follows: { joint: string; ratio: number } | null; parts: string[];
}
/** joints that a mechanism ties to another one */
export interface Tie { joint: string; by: string; rule: "crank" | "link"; r: number; at?: number }
export interface MotionFile {
  joints: JointDef[]; ties: Tie[];
  /** touch: the lift's value at which the screw's tip meets the turf while the foot stands on it; disc: how far above that tip the release disc rests, mm */
  marks: { touch: number; disc: number };
}
export type Values = Record<string, number>;
const deg = (r: number) => (r * 180) / Math.PI, clamp = (x: number, a: number, b: number) => Math.min(b, Math.max(a, x));

export class Motion {
  readonly joints: Map<string, JointDef>;
  readonly at: Values;
  private readonly of = new Map<string, string>();
  private readonly world = new Map<string, Matrix4>();
  private readonly order: JointDef[] = [];
  /** moves the whole robot, for instance onto a slope; null leaves it where it stands */
  base: Matrix4 | null = null;

  readonly file: MotionFile;

  constructor(file: MotionFile) {
    this.file = file;
    this.joints = new Map(file.joints.map((j) => [j.id, j]));
    this.at = Object.fromEntries(file.joints.map((j) => [j.id, j.at]));
    const add = (j: JointDef) => { if (this.order.includes(j)) return; const up = j.after && this.joints.get(j.after); if (up) add(up); this.order.push(j); };
    file.joints.forEach(add);
    for (const j of file.joints) { this.world.set(j.id, new Matrix4()); for (const p of j.parts) this.of.set(p, j.id); }
    this.set({});
  }
  /** Joint values in mm or degrees. What is not named stays as drawn; geared and tied joints follow by themselves. Returns every value. */
  set(v: Values): Values {
    const all: Values = { ...this.at, ...v };
    for (const t of this.file.ties) if (!(t.joint in v) && t.by in v) all[t.joint] = t.rule === "crank" ? deg(Math.acos(clamp(1 - all[t.by] / t.r, -1, 1))) : deg(Math.asin(clamp((all[t.by] - (t.at ?? 0)) / t.r, 0, 1)));
    for (const j of this.file.joints) if (j.follows && !(j.id in v)) all[j.id] = j.at + j.follows.ratio * (all[j.follows.joint] - this.at[j.follows.joint]);
    const w = new Vector3(), T = new Matrix4();
    for (const j of this.order) {
      const change = (j.limits ? clamp(all[j.id], ...j.limits) : all[j.id]) - j.at, m = this.world.get(j.id)!;
      w.fromArray(j.way);
      if (j.slides) T.makeTranslation(w.x * change, w.y * change, w.z * change);
      else {
        T.makeRotationAxis(w, (change * Math.PI) / 180);
        const p = new Vector3().fromArray(j.point), q = p.clone().applyMatrix4(T), along = (j.pitch * change) / 360;
        T.setPosition(p.x - q.x + w.x * along, p.y - q.y + w.y * along, p.z - q.z + w.z * along);
      }
      const up = j.after ? this.world.get(j.after) : null;
      if (up) m.multiplyMatrices(up, T); else m.copy(T);
    }
    return all;
  }
  /** movement of one part against the model as drawn; null: it does not move. Hand this to `JointScene.setMotion`. */
  part = (id: string): Matrix4 | null => {
    const j = this.of.get(id), m = j ? this.world.get(j)! : null;
    return this.base ? (m ? new Matrix4().multiplyMatrices(this.base, m) : this.base) : m;
  };
  /** where a point goes that is fixed to a part, both in the model's millimetres */
  carry(id: string, p: readonly [number, number, number]): [number, number, number] { const m = this.part(id); return m ? (new Vector3(...p).applyMatrix4(m).toArray() as [number, number, number]) : [...p]; }
}

/** One weed, from standing over it to a packed bin, in the order of the robot's own program (robots/dentist/autopilot/pull.py). Faster than in life.
 *  The screw tips over only while the foot is up and the paddle stands at the back of the bin. Lower down, or with the paddle at the front, screw and disc would run
 *  through the paddle. */
export const STEPS = [
  { id: "aim", say: "Stands over the weed", s: 0.6 }, { id: "stand", say: "Tips the screw upright", s: 1.2 }, { id: "foot", say: "Presses the foot and its fins into the turf", s: 1.4 },
  { id: "down", say: "Lowers the screw to the grass", s: 1.0 }, { id: "in", say: "Screws in, held by the fins", s: 4.2 }, { id: "out", say: "Pulls straight up, without turning", s: 2.6 },
  { id: "shake", say: "Shakes loose soil back into the hole", s: 1.2 }, { id: "rise", say: "Lifts the foot, and the screw to the top", s: 1.4 }, { id: "tip", say: "Tips the screw back over the bin", s: 1.2 },
  { id: "open", say: "Swings the paddle out of the way", s: 0.7 }, { id: "off", say: "Winds the weed off with the release disc", s: 2.6 }, { id: "pack", say: "Presses it down with the paddle", s: 2.4 },
  { id: "ready", say: "Looks for the next one", s: 1.0 }] as const;
export type StepId = (typeof STEPS)[number]["id"];
export const CYCLE_S = STEPS.reduce((s, x) => s + x.s, 0);
const ease = (x: number) => { const t = clamp(x, 0, 1); return t * t * (3 - 2 * t); }, mix = (a: number, b: number, t: number) => a + (b - a) * t;
/** mm above the grass where the tip waits before it screws in and where it shakes; degrees to each side while it shakes */
const OVER = 3, SHAKE = 30;

/** joint values with the foot on the turf and the screw's tip `depth` mm under it (negative: above). The release disc lies on the turf while the coil winds through it. */
export function screwed(M: Motion, depth: number): Values {
  const { touch, disc } = M.file.marks, turn = 360 / M.joints.get("release")!.pitch, slide = clamp(depth - disc, -disc, 0) * turn;
  return { foot_lift: 0, lift: touch - depth, release: slide, spin: M.at.spin - slide - disc * turn };
}
/** The cycle at a moment 0..CYCLE_S, slowed down or sped up as the caller likes; it ends as it began. `packs`: degrees the paddle goes from the front of the bin when it packs,
 *  bin.pack in params.toml. With a negative `depth` nothing is on the screw.
 *  `depth`: of the tip under the turf; `tipped`: the screw does not stand upright; `weed`: what the weed is attached to; `off`: how far it is pushed off the screw, 0..1. */
export function cycle(M: Motion, t: number, depth: number, packs = 22): { step: StepId; part: number; values: Values; depth: number; tipped: boolean; weed: "soil" | "screw" | "bin"; off: number } {
  let i = 0, left = clamp(t, 0, CYCLE_S - 1e-6);
  while (left >= STEPS[i].s) left -= STEPS[i++].s;
  const step = STEPS[i].id, f = left / STEPS[i].s, now = (s: StepId) => STEPS.findIndex((x) => x.id === s);
  /** how far a step has got at this moment: 0 before it, 1 after it */
  const done = (s: StepId) => (i < now(s) ? 0 : i > now(s) ? 1 : f), e = (s: StepId) => ease(done(s)), before = i < now("in");
  const { touch } = M.file.marks, end = (id: string, k: 0 | 1) => M.joints.get(id)!.limits![k], top = end("lift", 1);
  const straight = M.file.ties.find((q) => q.joint === "tip")?.at ?? top; // above this the carriage tips the screw
  const lift = before ? mix(mix(top, straight, e("stand")), touch + OVER, e("down")) : step === "in" ? touch - mix(-OVER, depth, f) : mix(mix(touch - mix(depth, -OVER, e("out")), straight, e("rise")), top, e("tip"));
  const foot_lift = end("foot_lift", 1) * (before ? 1 - e("foot") : e("rise")), at = touch - Math.min(lift, straight) - foot_lift;
  // the paddle keeps to the back of the bin, comes to the front only for the weed, and packs it with three strokes, as in the program
  const press = done("pack") * 3, swung = i < now("pack") ? packs * (1 - e("open")) : step === "ready" ? packs : packs * (press < 1 ? ease(press) : 1 - 0.5 * Math.sin(Math.PI * press) ** 2);
  // empty, the disc closes the tip. On the way out the screw does not turn, so the disc stays where the turf left it on the coil until it winds the weed off
  const empty = screwed(M, -OVER), full = screwed(M, depth), off = done("off"), back = off * (full.release - empty.release), shaken = step === "shake" ? SHAKE * Math.sin(3 * 2 * Math.PI * f) : 0;
  return {
    step, part: f, depth: at, tipped: lift > straight + 1e-6, off, weed: i <= now("in") ? "soil" : i <= now("open") || (step === "off" && f < 0.92) ? "screw" : "bin",
    values: { ...(before ? empty : step === "in" ? screwed(M, at) : { release: full.release - back, spin: full.spin + back + shaken }), foot_lift, lift, sweep: end("sweep", 0) + swung },
  };
}
