/** Draws the lawn: the whole of it from above, or a close-up that rides along with the robot. Everything is in cm; the canvas turns it into pixels. */
import { calm, readToken, seriesColor } from "../../kit";
import { ACTS, Seen, type Fate, type Tape } from "./tape";

export type Pal = ReturnType<typeof palette>;
/** The colours of the page as a canvas can use them. Read again when the look changes. */
export function palette() {
  const mix = (a: string, share: number, b: string) => `color-mix(in oklab, ${a} ${share}%, ${b})`, raw = (v: string) => readToken(v).map((c) => Math.round(c * 255)) as [number, number, number], css = (v: string) => `rgb(${raw(v).join(" ")})`;
  // grass is the olive of the charts, as on the page Pull: the skin's own paint is blue in Poster
  const fresh = mix("var(--s6)", 18, "var(--sheet)"), cut = mix("var(--s6)", 48, "var(--sheet)");
  return {
    fresh: css(fresh), cut: css(cut), cutRaw: raw(cut), sheet: css("var(--sheet)"), up: css("var(--sheet-up)"), down: css("var(--sheet-down)"), earth: css(mix("var(--ink)", 22, "var(--sheet-down)")),
    ink: css("var(--ink)"), ink2: css("var(--ink-2)"), rule: css("var(--rule-strong)"), leaf: css(mix("var(--s6)", 72, "var(--ink)")), bloom: css("var(--s4)"), shade: getComputedStyle(document.documentElement).getPropertyValue("--under").trim() || css("var(--ink)"),
    act: Object.fromEntries(ACTS.map((a) => [a.id, css(seriesColor(a.slot))])) as Record<(typeof ACTS)[number]["id"], string>,
    font: getComputedStyle(document.documentElement).getPropertyValue("--text").trim() || "sans-serif", calm: calm(),
  };
}

/** Middle of the picture in cm, and px per cm. */
export interface View { x: number; y: number; k: number }
export interface Pop { x: number; y: number; born: number }
export interface Show { ride: boolean; /** a picture so small that words would not fit */ small: boolean; lit: Fate | null; picked: number | null; pops: Pop[]; now: number; /** how many times its size the robot is drawn */ times: number }

/** The whole lawn in a box, resting on its lower edge. */
export function whole(S: Tape, w: number, h: number, pad = 10): View {
  const L = S.P.lawn, pts = [...L.outline, [L.dock[0], L.dock[1] - S.D.params.dock.far / 10] as [number, number]], xs = pts.map((q) => q[0]), ys = pts.map((q) => q[1]), x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  const k = Math.min((w - 2 * pad) / (x1 - x0), (h - 2 * pad - 8) / (y1 - y0));
  return { k, x: (x0 + x1) / 2, y: y0 + (h / 2 - pad - 6) / k };
}

/** The seen lawn as a picture that is only touched where it changes. */
export class Swath {
  readonly el = document.createElement("canvas");
  private img: ImageData; private at = 0; private readonly g: CanvasRenderingContext2D;
  constructor(private readonly seen: Seen) {
    this.el.width = seen.nx; this.el.height = seen.ny; this.g = this.el.getContext("2d")!; this.img = this.g.createImageData(seen.nx, seen.ny);
  }
  tint([r, g, b]: [number, number, number]) { const d = this.img.data; for (let i = 0; i < d.length; i += 4) { d[i] = r; d[i + 1] = g; d[i + 2] = b; } this.g.putImageData(this.img, 0, 0); }
  to(t: number) {
    const n = this.seen.count(t), { order, nx } = this.seen; if (n === this.at) return;
    const [a, b, v] = n > this.at ? [this.at, n, 255] : [n, this.at, 0], d = this.img.data;
    let x0 = nx, x1 = 0, y0 = this.seen.ny, y1 = 0;
    for (let i = a; i < b; i++) { const c = order[i], x = c % nx, y = (c / nx) | 0; d[c * 4 + 3] = v; if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
    this.g.putImageData(this.img, 0, 0, x0, y0, x1 - x0 + 1, y1 - y0 + 1); this.at = n;
  }
}

const TRAIL = 200, CHUNK = 240; // seconds
/** Shapes that never change, in cm. */
export class Shapes {
  readonly lawn = new Path2D(); readonly bed = new Path2D(); readonly grass = new Path2D(); readonly mat = new Path2D(); readonly path: Path2D[] = [];
  constructor(S: Tape) {
    const ring = (p: Path2D, pts: readonly (readonly number[])[]) => { pts.forEach(([x, y], i) => (i ? p.lineTo(x, y) : p.moveTo(x, y))); p.closePath(); };
    const L = S.P.lawn; ring(this.lawn, L.outline); ring(this.bed, L.bed); ring(this.grass, L.outline); ring(this.grass, L.bed); ring(this.mat, L.mat);
    for (let a = 0; a < S.last; a += CHUNK) { const p = new Path2D(); p.moveTo(S.P.x[a], S.P.y[a]); for (let i = a + 1; i <= Math.min(S.last, a + CHUNK); i++) if (S.P.x[i] !== S.P.x[i - 1] || S.P.y[i] !== S.P.y[i - 1]) p.lineTo(S.P.x[i], S.P.y[i]); this.path.push(p); }
  }
}
/** how far a weed is turned: any fixed number per weed will do */
const spin = (i: number) => ((i * 2.399) % (2 * Math.PI)), TAU = 2 * Math.PI;

export function paint(cv: HTMLCanvasElement, S: Tape, Z: Shapes, swath: Swath, e: View, t: number, p: Pal, o: Show) {
  const W = cv.clientWidth, H = cv.clientHeight, dpr = Math.min(2, devicePixelRatio || 1), g = cv.getContext("2d")!; if (!W || !H) return;
  if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) { cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); }
  const L = S.P.lawn, X = (x: number) => W / 2 + (x - e.x) * e.k, Y = (y: number) => H / 2 - (y - e.y) * e.k, far = Math.hypot(W, H) / 2 / e.k + 30;
  const flat = () => g.setTransform(dpr, 0, 0, dpr, 0, 0), world = (dx = 0, dy = 0) => g.setTransform(dpr * e.k, 0, 0, -dpr * e.k, dpr * (W / 2 - e.x * e.k + dx), dpr * (H / 2 + e.y * e.k + dy));
  const disc = (x: number, y: number, r: number) => { g.beginPath(); g.arc(x, y, r, 0, TAU); }, near = (x: number, y: number, r = 0) => Math.abs(x - e.x) < W / 2 / e.k + r && Math.abs(y - e.y) < H / 2 / e.k + r;
  flat(); g.clearRect(0, 0, W, H); g.lineJoin = "round"; g.lineCap = "round"; g.globalAlpha = 1;

  // the lawn is one cut sheet; what the camera has looked at turns darker
  if (!o.small) { world(o.ride ? 0 : -5, o.ride ? 0 : 7); g.fillStyle = p.shade; g.fill(Z.lawn); }
  world(); g.fillStyle = p.fresh; g.fill(Z.lawn);
  g.save(); g.clip(Z.grass, "evenodd"); swath.to(t);
  if (o.ride) { // from close by: every single look, and what the far edge of the picture swept over from one look to the next
    const { near: n, far: f, nearHalf: a, farHalf: b } = S.eye, reach = far + f, swept = new Path2D(); let px = NaN, py = NaN, ph = NaN, was = -2, old = [0, 0, 0, 0]; g.beginPath();
    for (let i = 0; i <= t; i++) if (Math.abs(S.P.x[i] - e.x) < reach && Math.abs(S.P.y[i] - e.y) < reach) for (let q = i; q < i + 1 && q <= t; q += 0.5) {
      const { x, y, h } = S.at(q); if (x === px && y === py && h === ph) { was = q; break; } px = x; py = y; ph = h;
      const c = Math.cos(h), s = Math.sin(h), now = [x + f * c - b * s, y + f * s + b * c, x + f * c + b * s, y + f * s - b * c];
      if (q - was < 1.1) { const [ax, ay, bx, by] = old, [cx, cy, dx, dy] = now, turn = (dx - ax) * (cy - by) - (cx - bx) * (dy - ay); swept.moveTo(ax, ay); if (turn < 0) { swept.lineTo(cx, cy); swept.lineTo(dx, dy); swept.lineTo(bx, by); } else { swept.lineTo(bx, by); swept.lineTo(dx, dy); swept.lineTo(cx, cy); } swept.closePath(); }
      old = now; was = q; g.moveTo(x + n * c - a * s, y + n * s + a * c); g.lineTo(x + f * c - b * s, y + f * s + b * c); g.lineTo(x + f * c + b * s, y + f * s - b * c); g.lineTo(x + n * c + a * s, y + n * s - a * c); g.closePath();
    }
    g.fillStyle = p.cut; g.fill(); g.fill(swept);
  } else { flat(); g.imageSmoothingEnabled = true; const c = Seen.cell * e.k; g.drawImage(swath.el, X(S.seen.x0), Y(S.seen.y1), S.seen.nx * c, S.seen.ny * c); }
  g.restore();
  world(); g.strokeStyle = p.ink; g.lineWidth = (o.small ? 1.25 : 2.5) / e.k; g.stroke(Z.lawn);
  // small crosses every metre, so that one sees how fast the ground goes by
  if (o.ride) { flat(); g.strokeStyle = p.ink; g.globalAlpha = 0.28; g.lineWidth = 1.25; g.beginPath(); for (let x = Math.ceil((e.x - far) / 50) * 50; x < e.x + far; x += 50) for (let y = Math.ceil((e.y - far) / 50) * 50; y < e.y + far; y += 50) { g.moveTo(X(x) - 4, Y(y)); g.lineTo(X(x) + 4, Y(y)); g.moveTo(X(x), Y(y) - 4); g.lineTo(X(x), Y(y) + 4); } g.stroke(); g.globalAlpha = 1; }

  // flower bed: dug earth
  world(); g.fillStyle = p.earth; g.fill(Z.bed); g.lineWidth = (o.small ? 1 : 1.75) / e.k; g.stroke(Z.bed);
  if (!o.small) { g.save(); g.clip(Z.bed); flat(); g.strokeStyle = p.ink; g.globalAlpha = 0.35; g.lineWidth = 1; g.beginPath(); const xs = L.bed.map((q) => X(q[0])), ys = L.bed.map((q) => Y(q[1])), a = Math.min(...xs), b = Math.max(...xs), u = Math.min(...ys), v = Math.max(...ys), gap = o.ride ? 22 : 7; for (let q = a - (v - u); q < b; q += gap) { g.moveTo(q, v); g.lineTo(q + v - u, u); } g.stroke(); g.restore(); g.globalAlpha = 1; }

  // mat, and the weeds that were put down there
  world(); g.fillStyle = p.up; g.fill(Z.mat); g.strokeStyle = p.ink; g.lineWidth = (o.small ? 1 : 1.75) / e.k; g.setLineDash([5 / e.k, 3.5 / e.k]); g.stroke(Z.mat); g.setLineDash([]); flat();
  if (L.heaps.length) { const done = S.segs.reduce((n, s) => (s.s === "empty" && s.b <= t ? s.b : n), 0), n = Math.min(L.heaps.length, S.pulled(done)); for (let i = 0; i < n; i++) { const [x, y] = L.heaps[i]; if (!near(x, y, 20)) continue; if (o.ride) plant(g, X(x), Y(y), e.k * 6, spin(i), p, true); else { g.fillStyle = p.leaf; disc(X(x), Y(y), o.small ? 1 : 2); g.fill(); } } }

  // the way it has come: all of it thin, the last minutes strong
  if (!o.small || !o.ride) {
    world(); g.strokeStyle = p.ink; g.lineWidth = (o.small ? 0.75 : 1) / e.k; g.globalAlpha = o.ride ? 0.4 : 0.3;
    const full = Math.floor(Math.max(0, t) / CHUNK); for (let i = 0; i < full && i < Z.path.length; i++) g.stroke(Z.path[i]);
    const line = (from: number) => { g.beginPath(); g.moveTo(S.P.x[from], S.P.y[from]); for (let i = from + 1; i <= t; i++) g.lineTo(S.P.x[i], S.P.y[i]); const q = S.at(t); g.lineTo(q.x, q.y); g.stroke(); };
    line(Math.min(S.last, full * CHUNK)); g.globalAlpha = 1; g.lineWidth = (o.small ? 1.25 : 2) / e.k; line(Math.max(0, Math.floor(t) - (o.ride ? 60 : TRAIL)));
  }
  flat();

  // things nobody told it about
  for (const [x, y] of L.objects) if (near(x, y, 30)) { const r = Math.max(o.small ? 2 : 5, 9 * e.k), a = X(x), b = Y(y); g.beginPath(); g.moveTo(a - r, b + r * 0.7); g.lineTo(a - r * 0.35, b - r * 0.9); g.lineTo(a + r * 0.9, b - r * 0.35); g.lineTo(a + r * 0.7, b + r * 0.75); g.closePath(); g.fillStyle = p.ink; g.fill(); g.strokeStyle = p.sheet; g.lineWidth = 1.25; g.stroke(); }

  // dandelions
  const r = o.small ? 1.6 : Math.max(2.9, Math.min(4.6, 9 * e.k)), hole = Math.max(o.small ? 1.1 : 2.1, (S.D.params.screw.outside_d / 20) * e.k);
  S.P.weeds.forEach((w, i) => {
    if (!near(w.x, w.y, 20)) return;
    const a = X(w.x), b = Y(w.y), out = w.pulled != null && w.pulled <= t, tried = w.tries.some((q) => q[0] <= t);
    g.globalAlpha = o.lit && S.fates[i] !== o.lit ? 0.22 : 1;
    if (out) { disc(a, b, hole); g.fillStyle = o.ride ? p.earth : p.sheet; g.fill(); g.strokeStyle = p.ink; g.lineWidth = o.small ? 1 : 1.5; g.stroke(); }
    else {
      if (o.ride) plant(g, a, b, e.k * 6, spin(i), p); else { disc(a, b, r); g.fillStyle = p.bloom; g.fill(); g.strokeStyle = p.ink; g.lineWidth = o.small ? 0.75 : 1.25; g.stroke(); }
      if (tried && !o.small) { const q = o.ride ? e.k * 5 : r + 2.6; for (const [col, wide] of [[p.sheet, 4], [p.ink, 2]] as const) { g.strokeStyle = col; g.lineWidth = wide; g.beginPath(); g.moveTo(a - q, b - q); g.lineTo(a + q, b + q); g.moveTo(a + q, b - q); g.lineTo(a - q, b + q); g.stroke(); } }
    }
    if ((o.lit && S.fates[i] === o.lit) || o.picked === i) { disc(a, b, r + (o.picked === i ? 9 : 5)); g.strokeStyle = p.ink; g.lineWidth = 2.25; g.stroke(); }
    g.globalAlpha = 1;
  });
  for (const w of S.lying) if (w.from <= t && near(w.x, w.y, 20)) { const a = X(w.x) + (o.ride ? 5 * e.k : 0), b = Y(w.y) + (o.ride ? 3 * e.k : 0), q = o.small ? 2.5 : 6; if (o.ride) plant(g, a, b, e.k * 6, 1, p, true); else { g.beginPath(); g.moveTo(a, b - q); g.lineTo(a + q, b); g.lineTo(a, b + q); g.lineTo(a - q, b); g.closePath(); g.fillStyle = p.ink; g.fill(); if (!o.small) { disc(a, b, 2); g.fillStyle = p.bloom; g.fill(); } } }
  for (const q of o.pops) { const f = (o.now - q.born) / 520; if (f < 1) { disc(X(q.x), Y(q.y), 5 + 24 * (1 - (1 - f) ** 3)); g.strokeStyle = p.ink; g.globalAlpha = 1 - f; g.lineWidth = 3.5 * (1 - f) + 0.5; g.stroke(); g.globalAlpha = 1; } }

  // dock: a stand with two contacts, in front of the parked robot
  { const [x, y, h] = L.dock, D = S.D.params.dock, q = (h * Math.PI) / 180, s = o.ride || o.small ? 1 : Math.min(o.times, 2.6); g.save(); g.translate(X(x + (D.near / 10) * Math.cos(q)), Y(y + (D.near / 10) * Math.sin(q))); g.rotate(-q); g.scale(e.k * s, e.k * s); g.fillStyle = p.ink; g.fillRect(0, -D.half_width / 10, (D.far - D.near) / 10, D.half_width / 5); g.fillRect(-1.5, -D.half_width / 14, 2, 1.8); g.fillRect(-1.5, D.half_width / 14 - 1.8, 2, 1.8); g.restore(); }

  const at = S.at(t), u = e.k * o.times;
  if (o.ride && S.segAt(t).act !== "other" && !["pull", "cover", "travel", "park"].includes(S.segAt(t).s)) { // what the camera sees right now
    const { near: n, far: f, nearHalf, farHalf } = S.eye; g.save(); g.translate(X(at.x), Y(at.y)); g.rotate(-at.h); g.scale(e.k, e.k); g.beginPath(); g.moveTo(n, -nearHalf); g.lineTo(f, -farHalf); g.lineTo(f, farHalf); g.lineTo(n, nearHalf); g.closePath(); g.fillStyle = p.up; g.globalAlpha = 0.34; g.fill(); g.globalAlpha = 1; g.strokeStyle = p.ink; g.lineWidth = 1.25 / e.k; g.setLineDash([4 / e.k, 3 / e.k]); g.stroke(); g.restore(); g.setLineDash([]);
  }
  g.save(); g.translate(X(at.x), Y(at.y)); g.rotate(-at.h); g.scale(u, u); robot(g, u, S, t, p); g.restore();

  // tree: the trunk, and a crown one can see the robot through
  { const [x, y, tr] = L.trunk, R = L.canopy_radius; if (near(x, y, R)) {
    const a = X(x), b = Y(y), Q = R * e.k; g.fillStyle = p.ink;
    if (p.calm || o.small) { g.globalAlpha = 0.2; disc(a, b, Q); g.fill(); g.globalAlpha = 1; }
    else { const step = o.ride ? 24 : 6.2; g.globalAlpha = o.ride ? 0.4 : 0.75; g.beginPath(); for (let i = Math.max(-Math.ceil((Q * 1.5) / step), -90); i <= Math.min(90, (Q * 1.5) / step); i++) for (let j = -90; j <= 90; j++) { const m = ((i + j) * step) / Math.SQRT2, n = ((i - j) * step) / Math.SQRT2, d = Math.hypot(m, n) / Q; if (d >= 1 || a + m < -9 || a + m > W + 9 || b + n < -9 || b + n > H + 9) continue; const s = step * (0.13 + 0.2 * d); g.moveTo(a + m + s, b + n); g.arc(a + m, b + n, s, 0, TAU); } g.fill(); g.globalAlpha = 1; }
    disc(a, b, Q); g.strokeStyle = p.ink; g.lineWidth = o.small ? 1 : 1.5; g.setLineDash([2, 4]); g.stroke(); g.setLineDash([]); disc(a, b, Math.max(o.small ? 2 : 4, tr * e.k)); g.fillStyle = p.ink; g.fill(); g.strokeStyle = p.sheet; g.lineWidth = 1.5; g.stroke();
  } }

  if (!o.small && !o.ride) {
    const mid = (pts: readonly (readonly number[])[]) => [pts.reduce((s, q) => s + q[0], 0) / pts.length, pts.reduce((s, q) => s + q[1], 0) / pts.length], word = (s: string, x: number, y: number) => { g.font = `700 13px ${p.font}`; g.textAlign = "left"; g.textBaseline = "middle"; const w = g.measureText(s).width, a = Math.max(3, Math.min(W - w - 13, x - w / 2 - 5)); g.fillStyle = p.sheet; g.fillRect(a, y - 9, w + 10, 18); g.fillStyle = p.ink; g.fillText(s, a + 5, y + 0.5); return a + w + 10; }; // cut paper tags
    const [bx, by] = mid(L.bed), [mx, my] = mid(L.mat); word("Flower bed", X(bx), Y(by)); word("Tree", X(L.trunk[0]), Y(L.trunk[1]) - Math.max(14, L.trunk[2] * e.k + 12));
    const dy = Y(L.dock[1]) - 13 * u - 9, end = word("Dock", X(L.dock[0]), dy); let a = X(mx), b = Y(my) - Math.abs(Y(L.mat[0][1]) - Y(my)) - 12;
    if (Math.abs(b - dy) < 22) { a = Math.max(a, end + 23); b = dy; } word("Mat", a, b);
  }
  if (!o.small) { const m = o.ride ? (W < 90 ? 10 : W < 260 ? 20 : 50) : 200, x = W - (W < 260 ? 9 : 14), y = W < 260 ? 13 : 16; g.strokeStyle = p.ink; g.lineWidth = 2; g.beginPath(); g.moveTo(x - m * e.k, y); g.lineTo(x, y); g.moveTo(x, y - 4); g.lineTo(x, y + 4); g.moveTo(x - m * e.k, y - 4); g.lineTo(x - m * e.k, y + 4); g.stroke(); g.font = `650 12px ${p.font}`; g.textAlign = "right"; g.textBaseline = "middle"; const s = o.ride ? `${m} cm` : "2 m"; g.lineWidth = 4; g.strokeStyle = o.ride ? p.cut : p.sheet; g.strokeText(s, x - m * e.k - 7, y); g.fillStyle = p.ink; g.fillText(s, x - m * e.k - 7, y); }
}

/** A dandelion from above: a flat star of leaves and the flower. `down`: it lies there, pulled. */
function plant(g: CanvasRenderingContext2D, x: number, y: number, r: number, turn: number, p: Pal, down = false) {
  g.save(); g.translate(x, y); g.rotate(turn); g.fillStyle = p.leaf; g.strokeStyle = p.ink; g.lineWidth = Math.min(1.25, r / 8);
  for (let i = 0; i < 7; i++) { const a = down ? (i / 6 - 0.5) * 1.9 : (i * TAU) / 7, q = r * (1 - (i % 3) * 0.13); g.save(); g.rotate(a); g.beginPath(); g.moveTo(r * 0.1, 0); g.quadraticCurveTo(q * 0.45, -q * 0.26, q, 0); g.quadraticCurveTo(q * 0.45, q * 0.26, r * 0.1, 0); g.fill(); g.stroke(); g.restore(); }
  if (down) { g.strokeStyle = p.ink; g.lineWidth = r * 0.13; g.beginPath(); g.moveTo(0, 0); g.lineTo(-r * 0.75, 0); g.stroke(); }
  g.beginPath(); g.arc(down ? r * 0.35 : 0, 0, r * 0.3, 0, TAU); g.fillStyle = p.bloom; g.fill(); g.strokeStyle = p.ink; g.lineWidth = Math.min(1.5, r / 7); g.stroke(); g.restore();
}

/** The robot from above, cut open, in its own size: x points forward, y to its right, both in cm. `u` is how many px a cm takes.
 *  Bin, battery, wheels, eyes and antenna stand where the 3D model has them. */
function robot(g: CanvasRenderingContext2D, u: number, S: Tape, t: number, p: Pal) {
  const D = S.D.params, L = D.body.length / 20, W = D.body.width / 20, w = D.wheel, line = (px: number) => px / u, seg = S.segAt(t), at = S.at(t), big = u > 1.55, c = 0.34 * W;
  const box = (x: number, y: number, a: number, b: number) => { g.beginPath(); g.rect(x, y, a, b); };
  const shell = () => { g.beginPath(); g.moveTo(L - c, -W); g.lineTo(L, -W + c * 1.25); g.lineTo(L, W - c * 1.25); g.lineTo(L - c, W); g.lineTo(-L + c * 0.7, W); g.lineTo(-L, W - c * 0.7); g.lineTo(-L, -W + c * 0.7); g.lineTo(-L + c * 0.7, -W); g.closePath(); };
  if (!big) { shell(); g.save(); g.translate(line(-2.5), line(3)); g.fillStyle = p.shade; g.fill(); g.restore(); shell(); }
  shell(); g.fillStyle = p.up; g.fill();
  // four wheels, each steered by itself
  const wide = w.width / 10, round = w.d / 10, turns = S.steer(t), spots = [[w.y / 10, w.x / 10], [w.y / 10, -w.x / 10], [-w.y / 10, w.x / 10], [-w.y / 10, -w.x / 10]];
  if (big) spots.forEach(([x, y], i) => {
    g.save(); g.translate(x, y); g.rotate(-turns[i]); box(-round / 2, -wide / 2, round, wide); g.fillStyle = p.ink; g.fill(); g.clip(); g.strokeStyle = p.up; g.globalAlpha = 0.75; g.lineWidth = line(1.25); g.beginPath();
    const roll = ((at.far * 100) % 1.5) - round / 2 - 1.5; for (let q = roll; q < round / 2 + 1.5; q += 1.5) { g.moveTo(q, -wide / 2); g.lineTo(q + 0.7, 0); g.lineTo(q, wide / 2); } g.stroke(); g.restore();
  });
  // the bin, with what is in it
  const b = D.bin, half = 4.95, n = S.bin(t).n, dump = seg.s === "empty" ? Math.min(1, (t - seg.a) / (seg.b - seg.a)) : 0;
  box(-b.back / 10, -half, (b.back - b.front) / 10, 2 * half); g.fillStyle = p.down; g.fill(); g.strokeStyle = p.ink; g.lineWidth = line(big ? 1.5 : 1); g.stroke();
  const most = Math.max(b.max_weeds, 4);
  if (big) { g.save(); if (dump) { g.translate(-dump * 14, 0); g.globalAlpha = 1 - dump * 0.6; } for (let i = 0; i < n; i++) plant(g, -b.back / 10 + 1.9 + (i % 2) * 3.6, (i < 2 ? -1 : 1) * 2.4, 2.5, spin(i + 3), p, true); g.restore(); }
  else { g.fillStyle = p.leaf; g.fillRect(-b.back / 10, -half, ((b.back - b.front) / 10) * Math.min(1, n / most) * (1 - dump), 2 * half); }
  if (seg.s === "empty") { g.strokeStyle = p.ink; g.lineWidth = line(2); g.beginPath(); g.moveTo(-b.back / 10, -half); g.lineTo(-b.back / 10 - 5, -half - 2); g.stroke(); }
  if (big) { box(6.2, -3.6, 4.9, 7.2); g.fillStyle = p.down; g.fill(); g.lineWidth = line(1.25); g.strokeStyle = p.ink; g.stroke(); g.beginPath(); for (const q of [-1.2, 1.2]) { g.moveTo(6.2, q); g.lineTo(11.1, q); } g.stroke(); } // three battery cells
  // the corkscrew in the middle
  const r = D.screw.outside_d / 20, dig = S.digAt(t), deep = dig ? Math.min(1, (t - dig.a) / ((dig.at ?? dig.b) - dig.a)) : 0, going = !!dig && (dig.at == null || t < dig.at);
  if (dig && big) { g.beginPath(); g.arc(0, 0, D.foot.across / 20, 0, TAU); g.fillStyle = p.sheet; g.fill(); g.strokeStyle = p.ink; g.lineWidth = line(1.5); g.stroke(); g.beginPath(); g.arc(0, 0, D.foot.across / 20 - line(4), -Math.PI / 2, -Math.PI / 2 + TAU * (going ? deep : 1)); g.lineWidth = line(4); g.strokeStyle = p.act.weed; g.stroke(); }
  g.save(); g.rotate(dig ? (going ? 1 : -1) * t * 2.2 : 0); g.strokeStyle = p.ink; g.lineWidth = big ? 0.6 : line(1.75); g.beginPath(); for (let q = 0; q <= 40; q++) { const a = (q / 40) * TAU * 1.6, d = r * (0.45 + 0.55 * (q / 40)); if (q) g.lineTo(d * Math.cos(a), d * Math.sin(a)); else g.moveTo(d * Math.cos(a), d * Math.sin(a)); } g.stroke(); g.restore();
  if (dig?.got && !going && big && t < dig.b - 1) plant(g, -3.2 * Math.min(1, (t - dig.at!) / 9), 0, 3.2, spin(dig.weed ?? 0), p, true);
  shell(); g.strokeStyle = p.ink; g.lineWidth = line(big ? 2.25 : 1.75); g.stroke();
  // the face looks ahead, or down at the weed; the antenna is the dandelion on its back
  const look = seg.s === "search" ? Math.sin(t * 0.6) * 0.28 : 0, eye = big ? 1.45 : 1.9;
  for (const y of [-2.9, 2.9]) { g.beginPath(); g.arc(L - 1.5, y * (big ? 1 : 1.5), eye, 0, TAU); g.fillStyle = p.up; g.fill(); g.lineWidth = line(1.5); g.strokeStyle = p.ink; g.stroke(); g.beginPath(); g.arc(L - 1.5 + (dig ? -0.5 : 0.45), y * (big ? 1 : 1.5) + look, eye * 0.5, 0, TAU); g.fillStyle = p.ink; g.fill(); }
  if (big) plant(g, -10, 6.55, 2.9, 0.4, p);
}
