/** The lawn from above, the corkscrew's coil to scale, and a few hundred crowns that land in it or beside it. Plain canvas, millimetres in, no React inside.
 *  Every crown keeps its own dice, so when somebody moves a slider the same crowns move outwards or inwards instead of being dealt anew. */
import { calm, readToken, type CrownRule, type RobotModel } from "../../kit";
import { seeded } from "./sums";

export interface Look { error: number; bore: number; wire: number; rule: CrownRule }
type Two = [number, number];
export interface Crown { own: Two; one: Two; two: Two; r: number; q: Two; turn: number }
/** out: comes up with its root. broken: the coil has it, the root tears. missed: the coil does not have it */
export type Fate = "out" | "broken" | "missed";
export interface Landing { x: number; y: number; off: number; r: number; grip: number; fate: Fate; turn: number }
export interface Count { thrown: number; out: number; broken: number; missed: number }

export function deal(seed: number, n: number, [lo, hi]: Two): Crown[] {
  const rnd = seeded(seed), normal = () => Math.sqrt(-2 * Math.log(1 - rnd())) * Math.cos(2 * Math.PI * rnd()), two = (): Two => [normal(), normal()];
  return Array.from({ length: n }, () => ({ own: two(), one: two(), two: two(), r: lo + (hi - lo) * rnd(), q: [rnd(), rnd()] as Two, turn: rnd() * 7 }));
}
/** Where the crown lies in the coil at the first or second look. The same split of the error as in R.hits: one part comes from the plant and is there again at the second look. */
export function land(c: Crown, try_: 0 | 1, look: Look, own: number, holds: number, R: RobotModel): Landing {
  const a = look.error * Math.sqrt(own), b = look.error * Math.sqrt(1 - own), l = try_ ? c.two : c.one, x = c.own[0] * a + l[0] * b, y = c.own[1] * a + l[1] * b, off = Math.hypot(x, y);
  const grip = R.grip(off, c.r, look.bore / 2, look.rule), q = c.q[try_];
  return { x, y, off, r: c.r, grip, turn: c.turn, fate: q < grip * holds ? "out" : q < grip ? "broken" : "missed" };
}

/** All of them at the first look, and where they end up: with a second look, the ones that stayed in the lawn are tried once more. */
export function landAll(crowns: Crown[], look: Look, second: boolean, own: number, holds: number, R: RobotModel): { firsts: Landing[]; lands: Landing[] } {
  const firsts = crowns.map((c) => land(c, 0, look, own, holds, R));
  return { firsts, lands: second ? crowns.map((c, i) => (firsts[i].fate === "out" ? firsts[i] : land(c, 1, look, own, holds, R))) : firsts };
}

const gap = (i: number) => 9 + 150 * Math.exp(-i / 7), FLY = 300, HIT = 0.34; // ms: slow enough to see the first ones, then a hail
const TOKENS = ["ink", "ink-2", "ink-3", "sheet", "sheet-up", "sheet-down", "rule", "rule-strong", "s1", "s2"] as const;
/** the lawn is the olive of the charts, as on the pages Pull and Lawn: fresh grass under everything, and blades in two greens */
const GRASS = { turf: "color-mix(in oklab, var(--s6) 18%, var(--sheet))", blade: "color-mix(in oklab, var(--s6) 38%, var(--sheet))", dark: "color-mix(in oklab, var(--s6) 60%, var(--sheet))" };
type Pal = Record<(typeof TOKENS)[number] | keyof typeof GRASS, string>;
const css = (token: string) => `rgb(${readToken(token).map((v) => Math.round(v * 255)).join(" ")})`;
export const palette = (): Pal => Object.fromEntries([...TOKENS.map((t) => [t, css(`var(--${t})`)]), ...Object.entries(GRASS).map(([k, v]) => [k, css(v)])]) as Pal;

export class Field {
  /** mm from the middle to the nearer edge of the picture */
  static readonly HALF = 29;
  crowns: Crown[] = [];
  picked: number | null = null;
  /** told whenever the count changes: write it to the page without React */
  tell: (c: Count, running: boolean) => void = () => {};
  /** 0: first look only. 1: the ones that stayed in the lawn get a second one */
  second = false;
  private look: Look | null = null;
  private lands: Landing[] = [];
  private firsts: Landing[] = [];
  /** the crowns that take part in the present throw, in order, and when each one lands */
  private order: number[] = [];
  private times: number[] = [];
  private t0: number | null = null;
  private raf = 0;
  private W = 0; private H = 0; private dpr = 1;
  private turf: HTMLCanvasElement | null = null;
  private pal: Pal | null = null;
  private family = "sans-serif";
  private spin = 0; private last = 0;
  private seen = false;

  constructor(private readonly cv: HTMLCanvasElement, private readonly R: RobotModel, private readonly own: number, private readonly holds: number) {}

  get running() { return this.t0 != null; }
  get scale() { return Math.min(this.W, this.H) / 2 / Field.HALF; }
  resize(w: number, h: number) {
    if (!w || !h) return;
    this.dpr = Math.min(2, devicePixelRatio || 1); this.W = w; this.H = h;
    this.cv.width = Math.round(w * this.dpr); this.cv.height = Math.round(h * this.dpr);
    this.turf = null; this.ask();
  }
  theme() { this.pal = null; this.turf = null; this.ask(); }
  /** off screen nothing moves: a throw that nobody sees is over */
  visible(on: boolean) { this.seen = on; if (!on && this.running) this.finish(); else if (on) this.ask(); }
  setLook(l: Look) { this.look = l; this.settle(); this.ask(); }
  private settle() {
    if (!this.look) return;
    ({ firsts: this.firsts, lands: this.lands } = landAll(this.crowns, this.look, this.second, this.own, this.holds, this.R));
    if (!this.running) this.report(this.crowns.length);
  }
  /** Throw them one after the other. When calm, they simply lie there. */
  throwAll() {
    this.settle();
    this.order = this.crowns.map((_, i) => i).filter((i) => !this.second || this.firsts[i].fate !== "out");
    if (calm() || !this.seen || !this.order.length) return this.finish();
    let t = 60; this.times = this.order.map((_, i) => (t += gap(i)));
    this.t0 = performance.now(); this.last = this.t0; this.ask();
  }
  finish() { this.t0 = null; this.report(this.crowns.length); this.ask(); }
  dispose() { cancelAnimationFrame(this.raf); this.raf = 0; }
  /** the crown nearest to a point of the picture, within a finger's width */
  at(px: number, py: number): number | null {
    const k = this.scale, x = (px - this.W / 2) / k, y = (py - this.H / 2) / k; let best = 18 / k, hit: number | null = null;
    this.lands.forEach((l, i) => { const d = Math.hypot(l.x - x, l.y - y); if (d < best) { best = d; hit = i; } });
    return hit;
  }
  landing = (i: number): Landing | undefined => this.lands[i];
  pick(i: number | null) { this.picked = i; this.ask(); }
  counts(): Count { return this.tally(this.crowns.length); }

  private tally(n: number): Count {
    const c: Count = { thrown: n, out: 0, broken: 0, missed: 0 };
    if (this.running) { c.out = this.second ? this.firsts.filter((l) => l.fate === "out").length : 0; for (let j = 0; j < n; j++) c[this.lands[this.order[j]].fate]++; }
    else for (const l of this.lands) c[l.fate]++;
    return c;
  }
  private told = "";
  private report(n: number) { const c = this.tally(n), k = JSON.stringify([c, this.running]); if (k !== this.told) { this.told = k; this.tell(c, this.running); } }
  private ask() { if (!this.raf && this.W) this.raf = requestAnimationFrame(this.frame); }

  private frame = (now: number) => {
    this.raf = 0;
    if (!this.look || !this.W) return;
    let landed = this.crowns.length;
    if (this.t0 != null) {
      const t = now - this.t0; landed = 0;
      while (landed < this.order.length && this.times[landed] + FLY * HIT <= t) landed++;
      this.report(landed);
      if (t > this.times[this.times.length - 1] + FLY) this.t0 = null;
      const left = 1 - Math.min(1, t / this.times[this.times.length - 1]);
      this.spin += Math.min(50, now - this.last) * 0.0032 * (0.15 + 0.85 * Math.sqrt(left)); this.last = now;
      if (this.t0 == null) this.report(this.crowns.length);
    }
    this.paint(now);
    if (this.t0 != null) this.ask();
  };

  private grass(p: Pal) { // the lawn from above: short blades, still, printed once
    const c = document.createElement("canvas"), g = c.getContext("2d")!, rnd = seeded(41), k = this.scale; c.width = this.cv.width; c.height = this.cv.height; g.scale(this.dpr, this.dpr);
    g.fillStyle = p.turf; g.fillRect(0, 0, this.W, this.H); g.lineCap = "round";
    const n = Math.round((this.W * this.H) / (k * k) * 0.62);
    for (let i = 0; i < n; i++) {
      const x = rnd() * this.W, y = rnd() * this.H, a = rnd() * 6.283, l = (2.2 + 4.2 * rnd()) * k, b = (rnd() - 0.5) * 0.9;
      g.strokeStyle = i % 3 ? p.blade : p.dark; g.globalAlpha = 0.35 + 0.5 * rnd(); g.lineWidth = (0.28 + 0.3 * rnd()) * k;
      g.beginPath(); g.moveTo(x, y); g.quadraticCurveTo(x + (Math.cos(a) * l) / 2, y + (Math.sin(a) * l) / 2, x + Math.cos(a + b) * l, y + Math.sin(a + b) * l); g.stroke();
    }
    return c;
  }

  private paint(now: number) {
    const g = this.cv.getContext("2d")!, L = this.look!, { W, H } = this, k = this.scale, X = W / 2, Y = H / 2, p = (this.pal ??= palette());
    if (!this.turf) { this.turf = this.grass(p); this.family = getComputedStyle(this.cv).fontFamily; }
    g.setTransform(1, 0, 0, 1, 0, 0); g.globalAlpha = 1; g.drawImage(this.turf, 0, 0); g.scale(this.dpr, this.dpr);
    const disc = (r: number) => { g.beginPath(); g.arc(X, Y, r * k, 0, 7); };
    const inner = L.bore / 2, outer = inner + L.wire;
    // what the coil cuts out: clean paper, so that the marks can be read
    g.fillStyle = p["sheet-up"]; disc(inner); g.globalAlpha = 0.93; g.fill(); g.globalAlpha = 1;
    // the wire, seen from above
    g.beginPath(); g.arc(X, Y, outer * k, 0, 7); g.arc(X, Y, inner * k, 0, 7, true); g.fillStyle = p["sheet-down"]; g.fill();
    g.save(); g.clip(); g.strokeStyle = p["rule-strong"]; g.lineWidth = Math.max(1.5, 0.55 * k); g.beginPath();
    for (let i = 0; i < 26; i++) { const a = this.spin + (i * Math.PI) / 13, b = a + 0.34; g.moveTo(X + Math.cos(a) * inner * k, Y + Math.sin(a) * inner * k); g.lineTo(X + Math.cos(b) * outer * k, Y + Math.sin(b) * outer * k); }
    g.stroke(); g.restore();
    g.strokeStyle = p.ink; g.lineWidth = 2.5; disc(inner); g.stroke(); disc(outer); g.stroke();
    if (this.running) {
      const t = now - this.t0!, thrown = new Set<number>();
      if (this.second) this.firsts.forEach((l, i) => { if (l.fate === "out") { this.mark(g, l, p, 1); thrown.add(i); } });
      let j = 0; for (; j < this.order.length && this.times[j] + FLY <= t; j++) thrown.add(this.order[j]);
      this.lands.forEach((l, i) => { if (!thrown.has(i)) this.mark(g, l, p, 0.16); });
      for (let i = 0; i < j; i++) this.mark(g, this.lands[this.order[i]], p, 1);
      for (; j < this.order.length && this.times[j] <= t; j++) this.fly(g, this.lands[this.order[j]], p, (t - this.times[j]) / FLY);
    } else for (const f of ["missed", "broken", "out"] as Fate[]) for (const l of this.lands) if (l.fate === f) this.mark(g, l, p, 1);

    // half of all landings are nearer to the middle than this
    for (const [c, wide] of [[p["sheet-up"], 5], [p.ink, 2]] as const) { g.lineWidth = wide; g.strokeStyle = c; g.globalAlpha = wide > 2 ? 0.8 : 1; g.setLineDash([7, 5]); disc(half(L.error)); g.stroke(); g.setLineDash([]); g.beginPath(); g.moveTo(X - 7, Y); g.lineTo(X + 7, Y); g.moveTo(X, Y - 7); g.lineTo(X, Y + 7); g.stroke(); }
    g.globalAlpha = 1;
    const l = this.picked == null ? null : this.lands[this.picked];
    if (l && !this.running) {
      const x = X + l.x * k, y = Y + l.y * k; g.beginPath(); g.arc(x, y, l.r * k, 0, 7); g.globalAlpha = 0.85; g.fillStyle = p["sheet-up"]; g.fill(); g.globalAlpha = 1; g.lineWidth = 3; g.strokeStyle = p.ink; g.stroke();
      g.beginPath(); g.moveTo(X, Y); g.lineTo(x, y); g.lineWidth = 2; g.stroke(); this.mark(g, l, p, 1);
    }
    this.labels(g, p, k, X, Y, outer);
  }
  private labels(g: CanvasRenderingContext2D, p: Pal, k: number, X: number, Y: number, outer: number) {
    const say = (s: string, x: number, y: number, align: CanvasTextAlign) => { g.textAlign = align; g.lineWidth = 5; g.lineJoin = "round"; g.strokeStyle = p.turf; g.strokeText(s, x, y); g.fillStyle = p.ink; g.fillText(s, x, y); };
    g.font = `700 13px ${this.family}`; g.textBaseline = "alphabetic";
    // a ruler in the corner
    const x0 = 14, y0 = this.H - 14; g.lineCap = "butt";
    for (const [c, w] of [[p.turf, 7], [p.ink, 3]] as const) { g.strokeStyle = c; g.lineWidth = w; g.beginPath(); g.moveTo(x0, y0 - 5); g.lineTo(x0, y0); g.lineTo(x0 + 10 * k, y0); g.lineTo(x0 + 10 * k, y0 - 5); g.stroke(); }
    say("10 mm", x0 + 5 * k, y0 - 7, "center");
    // the opening
    const y = Y - (outer + 2.2) * k; if (y > 18) say(`${this.look!.bore} mm inside`, X, y, "center");
  }
  private mark(g: CanvasRenderingContext2D, l: Landing, p: Pal, alpha: number) {
    const k = this.scale, m = 7, x = this.W / 2 + l.x * k, y = this.H / 2 + l.y * k, r = Math.max(2.4, 0.5 * k);
    g.globalAlpha = alpha;
    if (x < m || y < m || x > this.W - m || y > this.H - m) { // landed outside the picture: an arrow at its edge
      const cx = Math.min(this.W - m, Math.max(m, x)), cy = Math.min(this.H - m, Math.max(m, y)), a = Math.atan2(y - cy, x - cx);
      g.save(); g.translate(cx, cy); g.rotate(a); g.beginPath(); g.moveTo(6, 0); g.lineTo(-4, -5); g.lineTo(-4, 5); g.closePath(); g.fillStyle = p.s2; g.fill(); g.restore(); g.globalAlpha = 1; return;
    }
    if (l.fate === "missed") {
      g.strokeStyle = p.s2; g.lineWidth = 1; g.globalAlpha = alpha * 0.55; g.beginPath(); g.arc(x, y, l.r * k, 0, 7); g.stroke();
      g.globalAlpha = alpha; g.beginPath(); g.moveTo(x - r, y - r); g.lineTo(x + r, y + r); g.moveTo(x + r, y - r); g.lineTo(x - r, y + r);
      g.strokeStyle = p["sheet-up"]; g.lineWidth = 5; g.stroke(); g.strokeStyle = p.s2; g.lineWidth = 2.4; g.stroke();
    } else {
      g.beginPath(); g.arc(x, y, r + (l.fate === "broken" ? 0.8 : 0), 0, 7);
      if (l.fate === "out") { g.fillStyle = p.s1; g.fill(); g.strokeStyle = p["sheet-up"]; g.lineWidth = 0.8; g.stroke(); } else { g.fillStyle = p["sheet-up"]; g.fill(); g.strokeStyle = p.s1; g.lineWidth = 2; g.stroke(); }
    }
    g.globalAlpha = 1;
  }
  /** One crown on its way: it drops, lands in its true size, and shrinks to its mark. */
  private fly(g: CanvasRenderingContext2D, l: Landing, p: Pal, f: number) {
    const k = this.scale, x = this.W / 2 + l.x * k, y = this.H / 2 + l.y * k, col = l.fate === "missed" ? p.s2 : p.s1;
    if (f < HIT) { const q = f / HIT, s = 1 + 1.6 * (1 - q) ** 2; g.globalAlpha = 0.25 + 0.75 * q; rosette(g, x, y, l.r * k * s, l.turn); g.fillStyle = p.ink; g.fill(); }
    else {
      const q = (f - HIT) / (1 - HIT); this.mark(g, l, p, 1); // struck: a ring runs outwards in the colour of what became of it
      g.globalAlpha = (1 - q) * 0.9; g.strokeStyle = col; g.lineWidth = 1 + 5 * (1 - q); g.beginPath(); g.arc(x, y, l.r * k * (1 + 0.5 * q), 0, 7); g.stroke();
      g.globalAlpha = (1 - q) * 0.6; rosette(g, x, y, l.r * k * (1 - 0.7 * q), l.turn); g.fillStyle = col; g.fill();
    }
    g.globalAlpha = 1;
  }
}
/** Half of all landings lie nearer to the middle than this, when the error is the same in both directions. */
export const half = (error: number) => error * Math.sqrt(2 * Math.log(2));
/** the crown from above, with the stumps of its leaves; `r` reaches their tips */
function rosette(g: CanvasRenderingContext2D, x: number, y: number, r: number, turn: number) {
  g.beginPath();
  for (let i = 0; i <= 36; i++) { const a = turn + (i * Math.PI) / 18, s = r * [1, 0.72, 0.5, 0.72][i % 4]; if (i) g.lineTo(x + Math.cos(a) * s, y + Math.sin(a) * s); else g.moveTo(x + Math.cos(a) * s, y + Math.sin(a) * s); }
  g.closePath();
}
