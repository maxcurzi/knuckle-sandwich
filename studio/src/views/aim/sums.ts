/** R.hits for many settings without holding up the page. The same seed every time, so a number never jitters and a curve is smooth.
 *  R.hits draws its random numbers one after the other, so four calls that share one generator are exactly one call four times as long. */
import { useEffect, useMemo, useRef, useState } from "react";
import type { CrownRule, RobotModel } from "../../kit";

export interface Setting { error: number; bore: number; rule: CrownRule }
export type Shares = [first: number, both: number];
const SLICE = 10000, SLICES = 4, SEED = 9;
/** how many landings stand behind every printed share */
export const LANDINGS = SLICE * SLICES;
/** mulberry32: small, fast, the same everywhere */
export const seeded = (s: number) => () => { s |= 0; s = (s + 0x6d2b79f5) | 0; let t = Math.imul(s ^ (s >>> 15), 1 | s); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
const key = (s: Setting) => `${s.error.toFixed(2)}/${s.bore.toFixed(1)}/${s.rule}`;

interface Part { rnd: () => number; first: number; both: number; k: number }
export class Sums {
  private readonly parts = new Map<string, Part>();
  private groups: { s: Setting; k: number }[][] = [];
  private timer = 0;
  tell: () => void = () => {};
  constructor(private readonly R: RobotModel) {}
  /** the finished shares; with `rough`, also what a quarter of the landings say so far: good enough to draw a line, not to print a number */
  get = (s: Setting, rough = false): Shares | undefined => { const p = this.parts.get(key(s)); return p && (rough || p.k === SLICES) ? [p.first / p.k, p.both / p.k] : undefined; };
  /** What the page needs now, most urgent group first. Replaces what it needed before. The page hears about it after each group. The last group is drawn roughly first. */
  want(groups: Setting[][]) {
    const line = groups[groups.length - 1];
    this.groups = [...groups.slice(0, -1).map((g) => g.map((s) => ({ s, k: SLICES }))), line.map((s) => ({ s, k: 1 })), line.map((s) => ({ s, k: SLICES }))].filter((g) => g.some(this.open));
    if (this.groups.length && !this.timer) this.timer = window.setTimeout(this.work, 0);
  }
  stop() { clearTimeout(this.timer); this.timer = 0; this.groups = []; }
  private open = ({ s, k }: { s: Setting; k: number }) => (this.parts.get(key(s))?.k ?? 0) < k;
  private work = () => {
    this.timer = 0;
    const end = performance.now() + 8;
    let finished = false;
    while (this.groups.length) {
      const g = this.groups[0];
      while (g.length && !this.open(g[0])) g.shift();
      if (!g.length) { this.groups.shift(); finished = true; continue; }
      if (performance.now() > end) break;
      const s = g[0].s, id = key(s); let p = this.parts.get(id); if (!p) this.parts.set(id, (p = { rnd: seeded(SEED), first: 0, both: 0, k: 0 }));
      const [a, b] = this.R.hits({ ...s, n: SLICE, rnd: p.rnd });
      p.first += a; p.both += b; p.k++;
    }
    if (this.groups.length) this.timer = window.setTimeout(this.work, 4);
    if (finished) this.tell();
  };
}
export type Get = (s: Setting, rough?: boolean) => Shares | undefined;
/** The shares for these settings as soon as they are worked out. */
export function useSums(R: RobotModel | null, groups: Setting[][]): Get {
  const sums = useMemo(() => (R ? new Sums(R) : null), [R]), [, again] = useState(0), id = groups.map((g) => g.map(key).join()).join(";");
  useEffect(() => { if (!sums) return; sums.tell = () => again((n) => n + 1); return () => sums.stop(); }, [sums]);
  useEffect(() => { sums?.want(groups); }, [sums, id]);
  return sums?.get ?? (() => undefined);
}
/** The last thing there was, while the next one is being worked out. */
export function useLast<T>(v: T | undefined): T | undefined { const r = useRef<T | undefined>(undefined); if (v !== undefined) r.current = v; return v ?? r.current; }
