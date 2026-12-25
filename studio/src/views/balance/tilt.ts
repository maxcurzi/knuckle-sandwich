/** The robot on a tilting piece of lawn, in the scene of the JointStage. Knows no React: the page says what it wants, this file moves there and then stops drawing. */
import * as THREE from "three";
import { calm, readToken, type JointScene, type Motion, type RobotData, type RobotModel } from "../../kit";
import { OUT, outline, overWhich, standsOn, step, type Fall, type Outline, type P2 } from "./fall";
import { clamp, rad, round360 } from "./sums";

export interface Setting { slope: number; heading: number; load: number }
/** degrees of slope per second when the page tilts the lawn by itself */
const SWEEP = 10;
/** the lawn turns about this place, mm down the slope from the robot, so that both the standing and the fallen robot stay in the picture */
const HINGE = 150;
export const MOST_SLOPE = 45;
const ease = (t: number) => { const x = clamp(t, 0, 1); return x * x * (3 - 2 * x); };

export class Tilt {
  private want: Setting; private is: Setting;
  private fall: Fall = { angle: 0, speed: 0, still: true }; private over = -1; private shape: Outline | null = null; private back: { from: number; t: number } | null = null;
  private sweeping: ((slope: number) => void) | null = null; private said = 0;
  private ground = new THREE.Group(); private frame = new THREE.Group(); private plumb = new THREE.Group(); private spot = new THREE.Group(); private ball = new THREE.Group();
  private ink: Record<"line" | "halo", THREE.MeshBasicMaterial>;
  /** the lawn is green in every skin, as on the pages Pull and Lawn: it does not go through the photocopier, which prints in the skin's own ink */
  private green = { turf: new THREE.MeshStandardMaterial({ roughness: 1, metalness: 0, envMapIntensity: 0 }), blade: new THREE.MeshBasicMaterial({ side: THREE.DoubleSide }) };
  private base = new THREE.Matrix4(); private shapes = new Map<string, Outline>(); private seen = true; private eye: IntersectionObserver;
  /** where the centre of gravity is, for the label */
  readonly centre = new THREE.Vector3();
  private s: JointScene; private M: Motion; private R: RobotModel; private D: RobotData;

  constructor(s: JointScene, M: Motion, R: RobotModel, D: RobotData, start: Setting) {
    this.s = s; this.M = M; this.R = R; this.D = D; this.want = { ...start }; this.is = { ...start };
    const flat = () => new THREE.MeshBasicMaterial({ toneMapped: false, transparent: true, depthTest: false, depthWrite: false, side: THREE.DoubleSide });
    this.ink = { line: flat(), halo: flat() };
    this.lawn(); this.wheels(); this.marks();
    for (const g of [this.ground, this.frame, this.plumb, this.spot, this.ball]) { g.matrixAutoUpdate = false; s.extras.add(g); }
    this.colours();
    M.set({}); s.setMotion(M.part);
    this.eye = new IntersectionObserver(([e]) => { this.seen = e.isIntersecting; if (!this.seen && s.onTick.has(this.tick)) this.finish(); });
    this.eye.observe(s.canvas);
    this.place();
    this.go();
  }
  dispose() { this.s.onTick.delete(this.tick); this.eye.disconnect(); this.M.base = null; this.s.setMotion(null); this.s.extras.traverse((o) => { const m = o as THREE.Mesh; m.geometry?.dispose(); if (m.material) (m.material as THREE.Material).dispose(); }); this.s.extras.clear(); }

  // ---------------------------------------------------------------- what the page asks for
  set(w: Setting) {
    // while the page tilts the lawn it hears its own words a moment late; anything else is a person taking over
    if (this.sweeping && (w.slope > this.said || w.slope < this.said - 3 || w.heading !== this.want.heading || w.load !== this.want.load)) this.sweeping = null;
    this.want = this.sweeping ? { ...w, slope: this.want.slope } : { ...w };
    this.go();
  }
  /** Tilts the lawn slowly until the robot goes over. `say` hears every half degree. */
  sweep(say: (slope: number) => void) {
    const end = this.end();
    if (calm()) { say(end); return; }
    this.sweeping = say; this.said = this.want.slope; this.is.slope = this.want.slope; this.go();
  }
  /** the first half degree on which it cannot stand */
  private end() { return Math.min(MOST_SLOPE, Math.floor(this.R.tipAngle(this.want.load, this.want.heading) * 2) / 2 + 0.5); }
  private go() { if (calm() || !this.seen) return this.finish(); this.s.onTick.add(this.tick); this.s.run(0); }
  private finish() { this.s.onTick.delete(this.tick); this.is = { ...this.want }; this.back = null; const over = this.is.slope > this.tip(); if (!over || this.pair() !== this.over) this.lie(0); if (over) for (let i = 0; i < 600 && this.move(1 / 60, true); i++); this.place(); }
  private tick = (dt: number) => { const more = this.move(dt); this.place(); if (!more) this.s.onTick.delete(this.tick); };

  // ---------------------------------------------------------------- how it moves
  private tip() { return this.R.tipAngle(this.is.load, this.is.heading); }
  private pair() { return overWhich(this.R.centre(this.is.load), this.D.params.wheel, this.is.heading); }
  private lie(angle: number) { this.fall = { angle, speed: 0, still: angle === 0 }; if (!angle) { this.over = -1; this.back = null; } }
  /** One step. False when nothing is left to do. */
  private move(dt: number, jump = false): boolean {
    const v = this.is, w = this.want, near = 1 - Math.exp(-dt * 13);
    let busy = false;
    if (this.sweeping) {
      const end = this.end(); v.slope = Math.min(end, v.slope + SWEEP * dt); w.slope = v.slope; busy = true;
      const r = Math.floor(v.slope * 2) / 2; if (r !== this.said) { this.said = r; this.sweeping(r); }
      if (v.slope >= end) this.sweeping = null;
    } else if (!jump) {
      const turn = round360(w.heading - v.heading + 180) - 180, set = (k: "slope" | "load", eps: number) => { const d = w[k] - v[k]; if (Math.abs(d) < eps) v[k] = w[k]; else { v[k] += d * near; busy = true; } };
      set("slope", 0.03); set("load", 1);
      if (Math.abs(turn) < 0.3) v.heading = w.heading; else { v.heading = round360(v.heading + turn * near); busy = true; }
    }
    const over = v.slope > this.tip(), k = this.pair(), f = this.fall;
    if (f.angle > 0 && (!over || k !== this.over)) { // stands up again, or has to go over another pair of wheels
      this.back ??= { from: f.angle, t: 0 }; this.back.t += dt / 0.6;
      this.lie(this.back.t >= 1 ? 0 : this.back.from * (1 - ease(this.back.t)));
      return true;
    }
    this.back = null;
    if (!over) return busy;
    if (this.over !== k) { this.over = k; this.shape = this.around(k); }
    const C = this.R.centre(v.load), [ox, oy] = OUT[k], h = rad(v.heading), c: P2 = [C[1] * ox + C[2] * oy, C[3]], q = this.D.params.wheel;
    this.fall = step(this.shape!, f, c, (ox ? q.x : q.y) - c[0], Math.sin(rad(v.slope)) * (Math.cos(h) * ox + Math.sin(h) * oy), Math.cos(rad(v.slope)), dt);
    return busy || !this.fall.still;
  }
  /** The model's outside and how its weight is spread, seen along one pair of wheels. */
  private around(k: number): Outline {
    const hit = this.shapes.get(`${k}`); if (hit) return hit;
    const [ox, oy] = OUT[k], c = this.D.centre, cu = c[1] * ox + c[2] * oy, pts: P2[] = []; let sum = 0, m = 0;
    for (const n of this.s.nodes.values()) {
      for (let i = 0; i < n.hull.length; i += 3) pts.push([n.hull[i] * ox + n.hull[i + 1] * oy, n.hull[i + 2]]);
      const a = n.box.getCenter(new THREE.Vector3()), d = n.box.getSize(new THREE.Vector3()), g = n.part.mass_g || 0, wide = Math.abs(ox) * d.x + Math.abs(oy) * d.y;
      sum += g * ((a.x * ox + a.y * oy - cu) ** 2 + (a.z - c[3]) ** 2 + (wide * wide + d.z * d.z) / 12); m += g;
    }
    const o = outline(pts, m ? sum / m : 1); this.shapes.set(`${k}`, o); return o;
  }

  // ---------------------------------------------------------------- where everything is
  private place() {
    const v = this.is, t = rad(v.slope), tilt = new THREE.Matrix4().makeTranslation(HINGE, 0, 0).multiply(new THREE.Matrix4().makeRotationY(t)).multiply(new THREE.Matrix4().makeTranslation(-HINGE, 0, 0)), stand = tilt.clone().multiply(new THREE.Matrix4().makeRotationZ(-rad(v.heading)));
    this.base.copy(stand);
    if (this.over >= 0 && this.shape && this.fall.angle > 0) {
      const [ox, oy] = OUT[this.over], q = standsOn(this.shape, this.fall.angle), T = new THREE.Matrix4();
      this.base.multiply(T.makeTranslation(ox * q.x, oy * q.x, 0)).multiply(T.makeRotationAxis(new THREE.Vector3(-oy, ox, 0), this.fall.angle)).multiply(T.makeTranslation(-ox * q.at[0], -oy * q.at[0], -q.at[1]));
    }
    const C = this.R.centre(v.load), c = this.centre.set(C[1], C[2], C[3]).applyMatrix4(this.base), drop = (c.x - HINGE) * Math.tan(t) + c.z;
    this.ground.matrix.copy(tilt); this.frame.matrix.copy(stand);
    this.ball.matrix.makeTranslation(c.x, c.y, c.z);
    this.plumb.matrix.makeTranslation(c.x, c.y, c.z - drop / 2).multiply(new THREE.Matrix4().makeScale(1, 1, drop));
    this.spot.matrix.makeRotationY(t).setPosition(c.x, c.y, c.z - drop);
    for (const g of [this.ground, this.frame, this.plumb, this.spot, this.ball]) g.matrixWorldNeedsUpdate = true;
    this.M.base = this.base; this.s.moved();
  }

  // ---------------------------------------------------------------- what is drawn
  /** a cut piece of lawn with grass on it */
  private lawn() {
    const earth = new THREE.MeshStandardMaterial({ color: "#8d8f84", roughness: 0.95, metalness: 0 }); earth.userData.stuff = "other"; this.green.turf.userData.plain = true;
    const x0 = -300, x1 = 640, y0 = -190, y1 = 190, deep = 44, soil = new THREE.Mesh(new THREE.BoxGeometry(x1 - x0, y1 - y0, deep), earth), turf = new THREE.Mesh(new THREE.BoxGeometry(x1 - x0, y1 - y0, 6), this.green.turf);
    soil.position.set((x0 + x1) / 2, 0, -6 - deep / 2 - 0.05); turf.position.set((x0 + x1) / 2, 0, -3.2);
    // blades along the edges only: between the wheels the ground has to be read
    let seed = 7; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647, v: number[] = [];
    const blade = (x: number, y: number) => { const a = rnd() * 6.28, w = 2.6, h = 9 + rnd() * 11, lx = (rnd() - 0.5) * 9, ly = (rnd() - 0.5) * 9; v.push(x - Math.cos(a) * w, y - Math.sin(a) * w, -1, x + Math.cos(a) * w, y + Math.sin(a) * w, -1, x + lx, y + ly, h); };
    for (let x = x0; x < x1; x += 5) { blade(x + rnd() * 5, y0 + rnd() * 9); blade(x + rnd() * 5, y1 - rnd() * 16); }
    for (let i = 0; i < 90; i++) blade(x0 + rnd() * (x1 - x0), y0 + 10 + rnd() * 30);
    for (let y = y0; y < y1; y += 6) blade(x0 + rnd() * 9, y);
    const g = new THREE.BufferGeometry().setAttribute("position", new THREE.Float32BufferAttribute(v, 3)); g.computeVertexNormals();
    const grass = new THREE.Mesh(g, this.green.blade);
    for (const m of [soil, turf, grass]) { m.receiveShadow = m !== grass; m.frustumCulled = false; this.ground.add(m); }
  }
  /** the frame between the four wheels, on the grass: strong where it can be seen, faint through the robot */
  private wheels() {
    const { x, y } = this.D.params.wheel;
    const ring = (w: number, m: THREE.Material, z: number, order: number) => {
      for (const [cx, cy, lx, ly] of [[0, y, 2 * x + w, w], [0, -y, 2 * x + w, w], [x, 0, w, 2 * y - w], [-x, 0, w, 2 * y - w]]) { const q = new THREE.Mesh(new THREE.PlaneGeometry(lx, ly), m); q.position.set(cx, cy, z); q.renderOrder = order; q.frustumCulled = false; this.frame.add(q); }
    };
    // black goes through the photocopier and comes out as the skin's toner, which stands out on its paper by day and by night
    const black = (o: THREE.MeshStandardMaterialParameters) => new THREE.MeshStandardMaterial({ color: "#000000", roughness: 1, metalness: 0, envMapIntensity: 0, side: THREE.DoubleSide, transparent: true, depthWrite: false, ...o });
    ring(9, black({}), 0.9, 20); ring(9, black({ depthTest: false, opacity: 0.4 }), 0.9, 40);
  }
  /** the centre of gravity, the line straight down from it, and where that line meets the ground */
  private marks() {
    const add = (g: THREE.Group, geo: THREE.BufferGeometry, m: THREE.Material, order: number) => { const q = new THREE.Mesh(geo, m); q.renderOrder = order; q.frustumCulled = false; g.add(q); };
    const up = (r: number) => new THREE.CylinderGeometry(r, r, 1, 16).rotateX(Math.PI / 2);
    add(this.plumb, up(4.4), this.ink.halo, 50); add(this.plumb, up(2.2), this.ink.line, 52);
    add(this.ball, new THREE.SphereGeometry(12.5, 28, 18), this.ink.halo, 51); add(this.ball, new THREE.SphereGeometry(9.5, 28, 18), this.ink.line, 53);
    add(this.spot, new THREE.CircleGeometry(21, 36), this.ink.halo, 51); add(this.spot, new THREE.RingGeometry(12, 18, 36), this.ink.line, 53); add(this.spot, new THREE.CircleGeometry(5, 20), this.ink.line, 53);
  }
  /** Again after every change of skin or theme. */
  colours() {
    const to = (m: THREE.MeshBasicMaterial | THREE.MeshStandardMaterial, token: string) => { const [r, g, b] = readToken(token); m.color.setRGB(r, g, b, THREE.SRGBColorSpace); };
    to(this.ink.line, "var(--s1)"); to(this.ink.halo, "var(--sheet-up)");
    to(this.green.turf, "color-mix(in oklab, var(--s6) 30%, var(--sheet))"); to(this.green.blade, "color-mix(in oklab, var(--s6) 80%, var(--ink))");
    this.s.invalidate();
  }
}
