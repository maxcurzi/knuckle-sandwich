/** Drivers of an open design: a crank, a motor, a lever. Each has one slider, and the parts that follow it say how (Part.motion in knuckle/schema.py): they turn about an
 *  axis or slide along it, by a ratio or by a curve, and may be carried by another part. All of it is exact, straight from the design's program. */
import { Matrix4, Vector3 } from "three";
import type { Driver, Motion, Part } from "../data/types";

/** Faster than this the eye sees nothing, or sees it turn backwards: turns a minute of the fastest part on screen. */
const SEEN = 60;
export interface Lever extends Driver {
  /** the movement comes back to where it began, so it may run on for ever; otherwise, or when the driver may not make a whole turn (a lid), it goes there and back */
  round: boolean;
  /** turns a minute on screen, and whether that is slower than the real thing */
  shown: number; slowed: boolean;
}
/** revolutions of the part, or millimetres, for this many revolutions of the driver */
export function travel(m: Motion, turns: number): number {
  const c = m.curve;
  if (!c.length) return m.ratio * turns;
  if (c.length === 1) return c[0][1];
  const lo = c[0][0], hi = c[c.length - 1][0], span = hi - lo;
  let t = turns, more = 0;
  if ((t < lo || t > hi) && whole(m)) { const n = Math.floor((t - lo) / span); t -= n * span; more = n * (c[c.length - 1][1] - c[0][1]); }
  t = Math.min(hi, Math.max(lo, t));
  let i = 1; while (i < c.length - 1 && c[i][0] < t) i++;
  const [a, x] = c[i - 1], [b, y] = c[i];
  return more + x + (b > a ? ((t - a) / (b - a)) * (y - x) : 0);
}
/** a curve over whole turns can be read on and on */
const whole = (m: Motion) => { const s = m.curve.length > 1 ? m.curve[m.curve.length - 1][0] - m.curve[0][0] : 0; return s > 0.5 && Math.abs(s - Math.round(s)) < 1e-3; };
const comesBack = (m: Motion) => {
  if (!m.curve.length) return m.kind === "turn" || m.ratio === 0;
  const d = m.curve[m.curve.length - 1][1] - m.curve[0][1];
  return whole(m) && (m.kind === "turn" ? Math.abs(d - Math.round(d)) < 1e-3 : Math.abs(d) < 1e-3);
};

export class Drive {
  readonly levers: Lever[];
  readonly at: Record<string, number> = {};
  private by: Map<string, Part>; private done = new Map<string, Matrix4>();
  constructor(parts: Part[], drivers: Driver[]) {
    this.by = new Map(parts.filter((p) => p.motion).map((p) => [p.id, p]));
    this.levers = drivers.flatMap((d) => {
      const ms = [...this.by.values()].map((p) => p.motion!).filter((m) => m.driver === d.key);
      if (!ms.length) return [];
      const fast = Math.max(1, ...ms.filter((m) => m.kind === "turn").map((m) => (m.curve.length ? 1 : Math.abs(m.ratio)))), rpm = Math.abs(d.rpm) || 10, shown = Math.min(rpm, SEEN / fast);
      return [{ ...d, turns: d.turns || 1, round: (d.turns || 1) > 0.99 && ms.every(comesBack), shown, slowed: shown < rpm * 0.99 }];
    });
    for (const l of this.levers) this.at[l.key] = 0;
  }
  /** Which driver moves this part, itself or through what carries it. */
  leverOf(id: string): string | null { for (let p = this.by.get(id), n = 0; p && n < 12; n++) { if (this.at[p.motion!.driver] != null) return p.motion!.driver; p = this.by.get(p.motion!.carried_by); } return null; }
  get moving() { return [...this.by.keys()]; }
  /** told after every change: a slider that has to follow */
  readonly heard = new Set<() => void>();
  set(key: string, turns: number) { this.at[key] = turns; this.done.clear(); this.heard.forEach((f) => f()); }
  /** The movement of a part against the model as drawn, in assembly coordinates; null when it stands still. */
  readonly part = (id: string): Matrix4 | null => (this.by.has(id) ? this.pose(id, 0) : null);
  private pose(id: string, deep: number): Matrix4 {
    const hit = this.done.get(id); if (hit) return hit;
    const m = this.by.get(id)?.motion, own = new Matrix4();
    // a chain that bites its own tail stops somewhere
    if (!m || deep > 12) return own;
    const x = travel(m, this.at[m.driver] ?? 0), a = new Vector3(...m.axis); if (a.lengthSq() < 1e-12) a.set(0, 0, 1); a.normalize();
    if (m.kind === "slide") own.makeTranslation(a.multiplyScalar(x));
    else { const o = new Vector3(...m.origin); own.makeTranslation(o).multiply(new Matrix4().makeRotationAxis(a, x * 2 * Math.PI)).multiply(new Matrix4().makeTranslation(o.negate())); }
    if (m.carried_by) own.premultiply(this.pose(m.carried_by, deep + 1));
    this.done.set(id, own);
    return own;
  }
}
