/** One simulated outing, read from replay.json, plus what the page works out from it: what happened at every dig, what the camera has seen,
 *  and why a dandelion is still standing at the end. Lengths in cm, times in seconds after the start, x to the right, y up. */
import type { Lawn, Outing, Replay, RobotData } from "../../kit";

export type Act = "search" | "weed" | "drive" | "other";
/** Four kinds of work, in one fixed order and colour everywhere on this page. */
export const ACTS: { id: Act; name: string; slot: number }[] = [{ id: "search", name: "Looking for weeds", slot: 0 }, { id: "weed", name: "At a weed", slot: 1 }, { id: "drive", name: "Driving", slot: 2 }, { id: "other", name: "Emptying the bin, waiting", slot: 9 }];
/** the names of the driving program's states */
const ACT: Record<string, Act> = {
  search: "search", "close in": "weed", look: "weed", cover: "weed", pull: "weed", recover: "weed", "back off": "weed", check: "weed", travel: "drive", park: "drive", undock: "drive", retrace: "drive",
};
/** the names under `minutes` in lawn.json */
export const MINUTES: Record<string, Act> = { searching: "search", "closing in and looking": "weed", pulling: "weed", checking: "weed", driving: "drive" };

const SAY: Record<string, [say: string, why: string]> = {
  stopped: ["Stands still", "It waits until somebody presses the start button."],
  ready: ["Ready to go", "Somebody has pressed the start button."],
  undock: ["Backs off its dock", "Then the work begins."],
  search: ["Looks for weeds", "It drives strip after strip. The camera watches the grass right in front of it."],
  "close in": ["Creeps up to a weed", "Slowly, so that the camera does not lose it."],
  look: ["Looks closely", "It stands still and measures where the middle of the weed is."],
  cover: ["Rolls over the weed", "Now the weed is under the robot, where the camera cannot see it."],
  "back off": ["Backs off", "Until the camera can see the hole."],
  check: ["Checks the hole", "If the weed is still there, it tries once more."],
  "back in": ["Backs up to the mat", "In a straight line, tail first."],
  empty: ["Empties its bin", "The back door opens and the paddle sweeps the weeds out."],
  "pull away": ["Leaves the mat", "Straight ahead, so that it does not touch what lies there."],
  "wait fix": ["Waits for its satellites", "It does not know well enough where it is, so it stands still."],
  retrace: ["Goes back the way it came", "To a place where it knew where it was."],
  recover: ["Finishes what it was doing", "Something had stopped it in the middle of a weed."],
  park: ["Rolls onto its dock", "The last bit, slowly."],
  charge: ["Back on its dock", "The outing is over."],
  done: ["Done", "The outing is over."],
};

export interface Seg { a: number; b: number; s: string; act: Act }
/** What the big line says, why, and which kinds of work it stands for */
export type Line = [say: string, why: string, acts: Act[]];
/** The things that last, for a film that runs too fast to read every step. Everything else is "work". */
type Part = "work" | "mat" | "wait" | "home" | "end";
const PART: Record<string, Part> = { "back in": "mat", empty: "mat", "pull away": "mat", stopped: "wait", "wait fix": "wait", retrace: "wait", park: "home", charge: "end", done: "end" };
const GIST: Record<Part, Line> = {
  work: ["Looks, stops, pulls", "It works through the lawn in strips. At 10× or 30× you can read every step.", ["search", "weed"]],
  mat: ["Empties its bin", "It takes its load to the mat at the edge of the lawn.", ["other"]],
  wait: [...SAY["wait fix"], ["other"]], home: ["Drives home", "The two hours are nearly over.", ["drive"]], end: [...SAY.charge, ["other"]],
};
/** up to this many times real time every step can be read */
export const READABLE = 30;
/** One time the robot put its foot down over a weed. */
export interface Dig {
  /** from when to when; `at`: the second the plug came up, null when it never went deep */
  a: number; b: number; at: number | null;
  /** index of the dandelion; null: no dandelion stood there */
  weed: number | null; got: boolean;
  /** slipped off before it reached the bin. Known because the bin gets no fuller */
  fell: boolean;
  /** gave up on the way down */
  firm: boolean;
}
export type Fate = "out" | "left" | "passed" | "edge" | "time";

/** What the camera sees of the grass, in cm in front of the screw: near edge, far edge, half the width at both. */
export function eyeOf(D: RobotData): { near: number; far: number; nearHalf: number; farHalf: number } {
  const c = D.params.camera, h = c.height / 10, tilt = (c.tilt_deg * Math.PI) / 180, across = Math.tan((c.fov_across_deg * Math.PI) / 360), along = Math.tan((c.fov_along_deg * Math.PI) / 360), C = Math.cos(tilt), S = Math.sin(tilt);
  const g1 = (h * (S - along * C)) / (C + along * S), g2 = (h * (S + along * C)) / (C - along * S), half = (g: number) => (h * C + g * S) * across;
  return { near: c.ahead / 10 + g1, far: c.ahead / 10 + g2, nearHalf: half(g1), farHalf: half(g2) };
}

type Pt = readonly [number, number, ...number[]];
export function inside(pts: readonly Pt[], x: number, y: number) {
  let on = false;
  for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) { const [x1, y1] = pts[i], [x2, y2] = pts[j]; if (y1 > y !== y2 > y && x < x1 + ((y - y1) * (x2 - x1)) / (y2 - y1)) on = !on; }
  return on;
}
function toEdge(pts: readonly Pt[], x: number, y: number) {
  let best = Infinity;
  for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
    const [x1, y1] = pts[i], [x2, y2] = pts[j], dx = x2 - x1, dy = y2 - y1, u = Math.max(0, Math.min(1, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy || 1)));
    best = Math.min(best, Math.hypot(x - x1 - u * dx, y - y1 - u * dy));
  }
  return best;
}

const CELL = 3, FINE = 4; // cm; looks per second
/** When did the camera first see each bit of lawn? Sorted by time, so that going forwards or backwards only touches what changes. */
export class Seen {
  readonly nx: number; readonly ny: number; readonly x0: number; readonly y1: number;
  /** cells in the order they were seen, and how many of them were seen after each quarter of a second */
  readonly order: Uint32Array; readonly upto: Uint32Array;
  readonly first: Uint16Array;
  static readonly cell = CELL;
  constructor(tape: Tape, eye: ReturnType<typeof eyeOf>) {
    const { outline, bed, trunk } = tape.P.lawn, xs = outline.map((q) => q[0]), ys = outline.map((q) => q[1]);
    this.x0 = Math.min(...xs); this.y1 = Math.max(...ys);
    const nx = (this.nx = Math.ceil((Math.max(...xs) - this.x0) / CELL)), ny = (this.ny = Math.ceil((this.y1 - Math.min(...ys)) / CELL));
    const first = (this.first = new Uint16Array(nx * ny)), ground = new Uint8Array(nx * ny); // 0 not asked yet, 1 lawn, 2 something else
    const steps = (tape.last + 1) * FINE, upto = (this.upto = new Uint32Array(steps + 1)), order: number[] = [];
    let px = NaN, py = NaN, ph = NaN;
    for (let q = 0; q < steps; q++) {
      const { x, y, h } = tape.at(q / FINE);
      if (x !== px || y !== py || h !== ph) {
        px = x; py = y; ph = h;
        const c = Math.cos(h), s = Math.sin(h), mx = x + ((eye.near + eye.far) / 2) * c, my = y + ((eye.near + eye.far) / 2) * s, r = Math.hypot((eye.far - eye.near) / 2, eye.farHalf);
        for (let i = Math.max(0, Math.floor((mx - r - this.x0) / CELL)); i <= Math.min(nx - 1, Math.floor((mx + r - this.x0) / CELL)); i++) for (let j = Math.max(0, Math.floor((this.y1 - my - r) / CELL)); j <= Math.min(ny - 1, Math.floor((this.y1 - my + r) / CELL)); j++) {
          const k = j * nx + i; if (first[k] || ground[k] === 2) continue;
          const gx = this.x0 + (i + 0.5) * CELL, gy = this.y1 - (j + 0.5) * CELL, f = (gx - x) * c + (gy - y) * s, w = Math.abs((gy - y) * c - (gx - x) * s);
          if (f < eye.near || f > eye.far || w > eye.nearHalf + ((eye.farHalf - eye.nearHalf) * (f - eye.near)) / (eye.far - eye.near)) continue;
          if (!ground[k]) ground[k] = inside(outline, gx, gy) && !inside(bed, gx, gy) && Math.hypot(gx - trunk[0], gy - trunk[1]) > trunk[2] ? 1 : 2;
          if (ground[k] === 1) { first[k] = q + 1; order.push(k); }
        }
      }
      upto[q + 1] = order.length;
    }
    this.order = Uint32Array.from(order);
  }
  count(t: number) { return this.upto[Math.max(0, Math.min(this.upto.length - 1, Math.floor(t * FINE) + 1))]; }
  /** m² of lawn the camera has looked at */
  area(t: number) { return (this.count(t) * CELL * CELL) / 1e4; }
  has(x: number, y: number) { const i = Math.floor((x - this.x0) / CELL), j = Math.floor((this.y1 - y) / CELL); return i >= 0 && j >= 0 && i < this.nx && j < this.ny && this.first[j * this.nx + i] > 0; }
}

export class Tape {
  readonly last: number; readonly segs: Seg[] = []; readonly digs: Dig[] = [];
  /** the same outing in the table of outings; null when the two files do not belong together */
  readonly run: Outing | null;
  readonly out: number[]; readonly fates: Fate[]; readonly seen: Seen; readonly eye: ReturnType<typeof eyeOf>;
  /** weeds that still lie on the grass at the end: index of the dandelion, and since when */
  readonly lying: { x: number; y: number; weed: number; from: number }[];
  /** metres driven since the start */
  readonly far: Float32Array;
  /** clumps in the bin, every ten seconds like the bin itself */
  readonly aboard: Uint8Array;
  private readonly parts: { a: number; b: number; is: Part }[] = [];
  private readonly turn: Float32Array; private readonly dig: Int16Array; private readonly seg: Int16Array;

  readonly P: Replay; readonly D: RobotData;
  constructor(P: Replay, D: RobotData, lawn: Lawn) {
    this.P = P; this.D = D;
    const n = P.x.length;
    this.last = n - 1;
    this.turn = new Float32Array(n); this.far = new Float32Array(n); this.seg = new Int16Array(n); this.dig = new Int16Array(n).fill(-1);
    for (let i = 0; i < n; i++) {
      const s = P.states[P.state[i]], old = this.segs.at(-1);
      if (old?.s === s) old.b = i + 1; else this.segs.push({ a: i, b: i + 1, s, act: ACT[s] ?? "other" });
      this.seg[i] = this.segs.length - 1;
      if (!i) { this.turn[0] = P.heading[0]; continue; }
      this.turn[i] = this.turn[i - 1] + ((((P.heading[i] - P.heading[i - 1] + 180) % 360) + 360) % 360) - 180;
      this.far[i] = this.far[i - 1] + Math.hypot(P.x[i] - P.x[i - 1], P.y[i] - P.y[i - 1]) / 100;
    }
    for (const g of this.segs) { const next = g.s === "travel" ? this.leadsTo(g) : "", is = PART[g.s] ?? (next === "empty" || next === "back in" ? "mat" : next === "park" || next === "charge" ? "home" : "work"), old = this.parts.at(-1); if (old?.is === is) old.b = g.b; else this.parts.push({ a: g.a, b: g.b, is }); }
    this.aboard = new Uint8Array(P.bin_ml.length);
    for (let i = 1, k = 0; i < P.bin_ml.length; i++) { const d = P.bin_ml[i] - P.bin_ml[i - 1]; if (d > 0) k++; else if (d < 0) k = 0; this.aboard[i] = k; }

    // every dig, and what came of it
    const tries: { t: number; weed: number | null; got: boolean }[] = [...P.weeds.flatMap((w, i) => w.tries.map(([t, got]) => ({ t, weed: i as number | null, got: !!got }))), ...P.needless.map((t) => ({ t, weed: null, got: false }))];
    const ml = (t: number) => P.bin_ml[Math.max(0, Math.min(P.bin_ml.length - 1, t))];
    for (const s of this.segs) if (s.s === "pull") {
      const e = tries.find((q) => q.t >= s.a - 2 && q.t <= s.b + 1);
      let weed = e ? e.weed : null;
      if (!e) { let near = 8; P.weeds.forEach((w, i) => { const d = Math.hypot(w.x - P.x[s.a], w.y - P.y[s.a]); if (d < near) { near = d; weed = i; } }); }
      for (let i = s.a; i < s.b; i++) this.dig[i] = this.digs.length;
      this.digs.push({ a: s.a, b: s.b, at: e ? e.t : null, weed, got: !!e?.got, fell: !!e?.got && ml(Math.ceil((s.b + 5) / 10)) <= ml(Math.floor(s.a / 10)), firm: false });
    }
    const got = this.digs.filter((d) => d.got), long = got.map((d) => d.b - d.a).sort((a, b) => a - b)[got.length >> 1] ?? 0;
    for (const d of this.digs) d.firm = d.at != null && !d.got && d.b - d.a < 0.75 * long;
    // what was concluded from the length of a dig and from the bin has to add up to what the simulation itself wrote down, or it is not said at all
    const run = lawn.scenarios[0]?.runs[P.seed];
    this.run = run && run.pulled === P.weeds.filter((w) => w.pulled != null).length ? run : null;
    if (this.digs.filter((d) => d.firm).length !== this.run?.too_firm) for (const d of this.digs) d.firm = false;
    if (this.digs.filter((d) => d.fell).length !== this.run?.fell_on_lawn) for (const d of this.digs) d.fell = false;

    this.out = P.weeds.flatMap((w) => (w.pulled == null ? [] : [w.pulled])).sort((a, b) => a - b);
    this.eye = eyeOf(D);
    this.seen = new Seen(this, this.eye);

    // one that fell lies next to where it stood
    this.lying = P.lawn.lying.map(([x, y]) => { let weed = -1, from = this.last, best = Infinity; P.weeds.forEach((w, i) => { const d = Math.hypot(w.x - x, w.y - y); if (w.pulled != null && d < best) { best = d; weed = i; from = w.pulled; } }); return { x, y, weed, from }; });

    const { outline, bed, trunk, canopy_radius } = P.lawn, keep = D.params.mission.keep_out * 100;
    this.fates = P.weeds.map((w) => {
      if (w.pulled != null) return "out";
      if (w.tries.length) return "left";
      const tree = Math.hypot(w.x - trunk[0], w.y - trunk[1]);
      if (Math.min(toEdge(outline, w.x, w.y), toEdge(bed, w.x, w.y), tree - trunk[2]) < keep || tree < canopy_radius) return "edge";
      return this.seen.has(w.x, w.y) ? "passed" : "time";
    });
  }
  segAt(t: number) { return this.segs[this.seg[Math.max(0, Math.min(this.last, Math.floor(t)))]]; }
  digAt(t: number): Dig | null { const i = this.dig[Math.max(0, Math.min(this.last, Math.floor(t)))]; return i < 0 ? null : this.digs[i]; }
  /** place in cm, heading in radians */
  at(t: number) {
    const i = Math.max(0, Math.min(this.last - 1, Math.floor(t))), f = Math.max(0, Math.min(1, t - i)), P = this.P, mix = (a: ArrayLike<number>) => a[i] + (a[i + 1] - a[i]) * f;
    return { x: mix(P.x), y: mix(P.y), h: (mix(this.turn) * Math.PI) / 180, far: mix(this.far) };
  }
  /** how the four steered wheels must stand for the way it moves, radians to the left of straight ahead: front right, front left, back right, back left */
  steer(t: number): number[] {
    const w = this.D.params.wheel, X = w.x / 10, Y = w.y / 10, spots = [[Y, -X], [Y, X], [-Y, -X], [-Y, X]];
    if (this.segAt(t).s === "pull") return spots.map(([f, l]) => Math.atan(l / f)); // all four point at the screw, so that it cannot turn the robot
    const one = (i: number) => {
      const a = this.at(Math.max(0, i - 0.7)), b = this.at(Math.min(this.last, i + 0.7)), h = this.at(i).h, dx = b.x - a.x, dy = b.y - a.y, vf = dx * Math.cos(h) + dy * Math.sin(h), vl = dy * Math.cos(h) - dx * Math.sin(h), dh = b.h - a.h;
      return spots.map(([f, l]) => { const p = vf - dh * l, q = vl + dh * f; return Math.hypot(p, q) < 2.5 ? 0 : Math.atan(q / (Math.abs(p) < 1e-3 ? 1e-3 : p)); });
    };
    return one(t);
  }
  battery(t: number) { const b = this.P.battery_pct, u = Math.min(b.length - 1, t / 10), i = Math.min(b.length - 2, Math.floor(u)); return b[i] + (b[i + 1] - b[i]) * (u - i); }
  bin(t: number) { const i = Math.min(this.P.bin_ml.length - 1, Math.floor(t / 10)); return { ml: this.P.bin_ml[i], n: this.aboard[i] }; }
  pulled(t: number) { let n = 0; for (const s of this.out) if (s <= t) n++; else break; return n; }

  /** the first thing it does after a drive */
  private leadsTo(g: Seg) { return this.segs.slice(this.segs.indexOf(g) + 1).find((s) => !["travel", "wait fix", "retrace"].includes(s.s))?.s; }
  /** The line for a film at this pace: the exact step while it can be read, otherwise a summary that changes only for what lasts. At 600× even that would be too much. */
  line(t: number, pace: number): Line {
    if (pace <= READABLE) return [...this.say(t), [this.segAt(t).act]];
    const p = this.parts.find((q) => t < q.b) ?? this.parts[this.parts.length - 1];
    return GIST[p.is === "end" || (pace <= 120 && p.b - p.a >= 15) ? p.is : "work"];
  }
  say(t: number): [say: string, why: string] {
    const g = this.segAt(t);
    if (g.s === "travel") {
      const next = this.leadsTo(g), clumps = this.bin(t).n;
      return next === "empty" || next === "back in" ? ["Drives to the mat", clumps ? `With ${clumps === 1 ? "one clump" : `${clumps} clumps`} of soil and weed in the bin.` : "To empty its bin."] : next === "park" || next === "charge" ? ["Drives home", "The two hours are nearly over."] : next === "close in" ? ["Drives to the next weed", "One that it has already seen."] : ["Drives to the next strip", "Without looking for weeds on the way."];
    }
    const d = g.s === "pull" ? this.digAt(t) : null;
    if (d) {
      if (d.at == null) return ["Stands over the weed", "It puts its foot down, does not pull, and lets go again."];
      if (t < d.at) return ["Winds the corkscrew in", d.firm ? "It turns, but it does not get deep." : "Around the root, then straight up."];
      return d.fell ? ["Drops the weed", "It slipped off the screw. Now the robot looks around the hole for it."] : d.got ? ["Has it! Into the bin", "The screw tips back and winds the weed off."] : d.firm ? ["Gives up here", "The soil is too firm. It winds the screw out again."] : d.weed == null ? ["Digs where no weed stood", "The camera was wrong. It only brings up a clump of lawn."] : ["The root stays in", "It brings up soil, but not the weed."];
    }
    return SAY[g.s] ?? [g.s.charAt(0).toUpperCase() + g.s.slice(1), ""];
  }
  /** one dandelion's story, in words */
  story(i: number): { text: string; from: number | null } {
    const w = this.P.weeds[i], tries = this.digs.filter((d) => d.weed === i), fate = this.fates[i], first = tries[0];
    const from = first ? this.segs.findLast((s) => s.s === "close in" && s.a <= first.a)?.a ?? first.a : null;
    if (w.pulled != null) return { text: this.lying.some((l) => l.weed === i) ? "Out, but it slipped off and lies on the grass" : tries.some((d) => d.fell) ? "Out. It slipped off, and the robot picked it up again" : w.tries.length > 1 ? "Out at the second try" : "Out at the first try", from };
    const why = fate === "left" ? (tries.every((d) => d.firm) ? "Tried, but the soil was too firm" : w.tries.length > 1 ? "Tried twice, the root stayed in" : "Tried, the root stayed in") : fate === "edge" ? "Still there: too close to an edge or a tree" : fate === "time" ? "Still there: the time was up first" : tries.length ? "Still there: it stood over it but did not pull" : "Still there: driven past without a try";
    return { text: why, from };
  }
}

/** "1:04:09" */
export const clockOf = (t: number) => { const s = Math.max(0, Math.floor(t)); return `${Math.floor(s / 3600)}:${String(Math.floor(s / 60) % 60).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`; };
export const median = (v: number[]) => { const s = [...v].sort((a, b) => a - b), n = s.length; return n ? (s[(n - 1) >> 1] + s[n >> 1]) / 2 : NaN; };
