/** How the robot goes over. Seen along the pair of wheels that stays down it is a stiff outline that rolls over its own corners: gravity pulls at the centre of
 *  gravity, every new corner that meets the ground takes a part of the swing away, until it lies still. The outline and the weights come from the 3D model, so
 *  this file holds no number of the design. It has no imports: a test can load it straight into Node. */
export type P2 = [number, number];
/** the four pairs of wheels it can go over, in the order right, back, left, front: which way that is in the robot's own axes */
export const OUT: readonly P2[] = [[1, 0], [0, 1], [-1, 0], [0, -1]];
const G = 9810; // mm/s²

/** The pair of wheels over which it goes first when `heading` points down the slope, by the same rule as R.tipAngle: the shortest way out for its size. */
export function overWhich(c: readonly [number, number, number, number], wheel: { x: number; y: number }, heading: number): number {
  const h = (heading * Math.PI) / 180, dx = Math.cos(h), dy = Math.sin(h);
  let best = 0, least = Infinity;
  OUT.forEach(([ox, oy], i) => { const d = dx * ox + dy * oy, room = (ox ? wheel.x : wheel.y) - (c[1] * ox + c[2] * oy); if (d > 1e-9 && room / d < least) { least = room / d; best = i; } });
  return best;
}
/** Outside corners, against the clock. */
function hull(points: P2[]): P2[] {
  const p = [...points].sort((a, b) => a[0] - b[0] || a[1] - b[1]), turn = (o: P2, a: P2, b: P2) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const half = (list: P2[]) => { const h: P2[] = []; for (const q of list) { while (h.length > 1 && turn(h[h.length - 2], h[h.length - 1], q) <= 1e-6) h.pop(); h.push(q); } h.pop(); return h; };
  return [...half(p), ...half([...p].reverse())];
}
/** One corner after the other as they meet the ground: `from` is the angle at which this one takes over, `x` how far down the slope it stands. */
export interface Corner { at: P2; from: number; x: number }
export interface Outline { corners: Corner[]; /** radius of gyration squared, mm² */ k2: number }
/** `points`: the model's outside as (out over the wheels, up) in mm */
export function outline(points: P2[], k2: number): Outline {
  const h = hull(points); let i = 0;
  h.forEach((q, k) => { if (q[1] < h[i][1] - 0.4 || (Math.abs(q[1] - h[i][1]) <= 0.4 && q[0] > h[i][0])) i = k; }); // the outermost of the lowest: where it stands
  const corners: Corner[] = [{ at: h[i], from: 0, x: h[i][0] }];
  for (let k = 1; k < h.length; k++) {
    const a = h[(i + k - 1) % h.length], b = h[(i + k) % h.length], angle = Math.atan2(b[1] - a[1], b[0] - a[0]); // turning it by this lays the side a-b flat on the ground
    const from = angle < 0 ? angle + 2 * Math.PI : angle;
    if (from > 1.2 * Math.PI) break;
    corners.push({ at: b, from, x: corners[k - 1].x + Math.hypot(b[0] - a[0], b[1] - a[1]) });
  }
  return { corners, k2 };
}
const cornerAt = (o: Outline, angle: number) => { let k = 0; while (k + 1 < o.corners.length && angle >= o.corners[k + 1].from) k++; return k; };
/** Turned by `angle`: the corner it stands on and where that corner lies on the ground. */
export const standsOn = (o: Outline, angle: number): Corner => o.corners[cornerAt(o, angle)];

export interface Fall { angle: number; speed: number; still: boolean }
/** One step of `dt` seconds. `out` and `flat`: the parts of gravity that point out over the wheels and straight into the ground, as shares of one g.
 *  `room` is the distance from the centre of gravity to the line between the wheels: as long as it stands on them that line counts, like in the design's own check,
 *  and not the outer edge of the tyres. */
export function step(o: Outline, f: Fall, c: P2, room: number, out: number, flat: number, dt: number): Fall {
  let { angle, speed } = f;
  const n = Math.max(1, Math.ceil(dt / 0.002)), h = dt / n;
  const arm = (k: number, a: number): P2 => { const q = o.corners[k].at, u = c[0] - q[0], z = c[1] - q[1], C = Math.cos(a), S = Math.sin(a); return [u * C + z * S, z * C - u * S]; };
  const pull = (k: number, a: number) => { const [u, z] = arm(k, a), r2 = u * u + z * z, lean = k === 0 ? -room * Math.cos(a) + z0(a) : u; return (G * (z * out + lean * flat)) / (o.k2 + r2); };
  const z0 = (a: number) => c[1] * Math.sin(a);
  for (let i = 0; i < n; i++) {
    const k = cornerAt(o, angle);
    speed = (speed + pull(k, angle) * h) * (1 - 0.8 * h); // grass and air take a little all the time
    const next = angle + speed * h, j = next < 0 ? 0 : cornerAt(o, next);
    if (next <= 0 && speed <= 0) return { angle: 0, speed: 0, still: true };
    if (j !== k) {
      // corner to corner without a bounce: what is left of the swing about the new one
      const to = j > k ? k + 1 : k - 1, a = arm(k, angle), b = arm(to, angle), edge = o.corners[Math.max(k, to)].from;
      speed *= Math.max(0, (o.k2 + a[0] * b[0] + a[1] * b[1]) / (o.k2 + b[0] * b[0] + b[1] * b[1]));
      const low = Math.min(k, to);
      if (Math.abs(speed) < 0.25 && pull(low, edge) >= 0 && pull(low + 1, edge) <= 0) return { angle: edge, speed: 0, still: true };
      angle = to > k ? edge : edge - 1e-6;
    } else angle = next;
  }
  return { angle, speed, still: false };
}
