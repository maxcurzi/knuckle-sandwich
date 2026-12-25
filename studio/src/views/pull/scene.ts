/** The ground under the robot, cut open, with a dandelion in it. Everything here is drawn; only the movements come from the simulation.
 *  Coordinates are the robot's (mm, x right, front is -y, z up from the turf); `tilt` lays all of it onto the slope, the robot too. */
import * as THREE from "three";
import { readToken, type JointScene, type Motion, type Way } from "../../kit";
import type { Moment } from "./act";

const HALF = 134, FRONT = -126, BELOW = 116, D2R = Math.PI / 180, clamp = (x: number, a: number, b: number) => Math.min(b, Math.max(a, x)), smooth = (a: number, b: number, x: number) => { const t = clamp((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t); };
/** the front fins stand at this angle; the cut runs along them, so that they are seen pressed into the turf */
const FIN = 38 * D2R, WALL = 60, PLUG = 19.6, NEAR = 29;
/** mulberry32: the same lawn every time */
function rng(seed: number) { return () => { seed = (seed + 0x6d2b79f5) | 0; let t = Math.imul(seed ^ (seed >>> 15), 1 | seed); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
type Rgb = [number, number, number];
const mixed = (a: Rgb, b: Rgb, t: number): Rgb => [0, 1, 2].map((i) => a[i] + (b[i] - a[i]) * t) as Rgb;
const css = (c: Rgb) => `rgb(${c.map((v) => Math.round(v * 255)).join(" ")})`;

/** where the ground ends towards the outside, seen from the screw */
const rim = (a: number) => { const c = Math.cos(a), s = Math.sin(a); return Math.min(HALF / Math.max(1e-6, Math.abs(c)), (s > 0 ? HALF : -FRONT) / Math.max(1e-6, Math.abs(s))); };
/** pieces of the ground round the screw: from angle, to angle, inner edge */
const A = Math.atan2(-FRONT, WALL);
const PIECES: { a: number; b: number; r: (t: number) => number }[] = [
  { a: -A, b: -FIN, r: (t) => WALL / Math.cos(t) }, { a: -FIN, b: 0, r: () => NEAR }, { a: 0, b: Math.PI, r: () => PLUG },
  { a: Math.PI, b: Math.PI + FIN, r: () => NEAR }, { a: Math.PI + FIN, b: Math.PI + A, r: (t) => WALL / Math.abs(Math.cos(t)) }];

/** A growing pile of triangles with a texture coordinate that runs along the cut in mm and down in mm. */
class Pile {
  p: number[] = []; uv: number[] = [];
  quad(a: number[], b: number[], c: number[], d: number[], ua: number, ub: number) { // a, b on top; c under b, d under a
    for (const [q, u] of [[a, ua], [d, ua], [c, ub], [a, ua], [c, ub], [b, ub]] as const) { this.p.push(...q); this.uv.push(u / 256, 1 + Math.min(0, q[2]) / 128); }
  }
  geometry() { const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(this.p, 3)); g.setAttribute("uv", new THREE.Float32BufferAttribute(this.uv, 2)); g.computeVertexNormals(); return g; }
}

export class Garden {
  readonly root = new THREE.Group();
  private tilt = new THREE.Matrix4(); private bump = 0; private kpa = 0; private grass = "";
  private soil = new THREE.MeshStandardMaterial({ roughness: 1, side: THREE.DoubleSide }); private dark = new THREE.MeshStandardMaterial({ roughness: 1, side: THREE.DoubleSide });
  private turf = new THREE.MeshStandardMaterial({ roughness: 1, side: THREE.DoubleSide });
  private line = new THREE.LineBasicMaterial(); private level = new THREE.LineDashedMaterial({ dashSize: 7, gapSize: 5, transparent: true });
  private leaf = new THREE.MeshBasicMaterial({ side: THREE.DoubleSide }); private leafDark = new THREE.MeshBasicMaterial({ side: THREE.DoubleSide }); private rootMat = new THREE.MeshBasicMaterial(); private pen = new THREE.MeshBasicMaterial({ side: THREE.BackSide }); private petal = new THREE.MeshBasicMaterial({ side: THREE.DoubleSide }); private heart = new THREE.MeshBasicMaterial();
  private blade = new THREE.MeshBasicMaterial({ side: THREE.DoubleSide });
  private ground = new THREE.Group(); private blades: THREE.InstancedMesh; private pressed: THREE.InstancedMesh; private levelLine: THREE.LineSegments;
  /** soil that falls off while the screw shakes, each crumb with its place on the plug and the second at which it lets go */
  private crumbs: THREE.InstancedMesh; private loose: { x: number; y: number; z: number; t: number; r: number }[] = [];
  /** what comes up */
  private weed = new THREE.Group(); private leaves: THREE.Object3D[] = []; private flower = new THREE.Group(); private plug = new THREE.Group();
  private planes = [new THREE.Plane(), new THREE.Plane()]; private footMat = new THREE.MeshStandardMaterial({ roughness: 0.6, side: THREE.DoubleSide }); private footLine = new THREE.LineBasicMaterial(); private foot: THREE.Mesh | null = null; private footLines: THREE.LineSegments | null = null;
  /** the cradle with the screw all the way in, on level ground, and the lift's value there */
  private rest: THREE.Matrix4; private restLift: number; private own: THREE.BufferGeometry[] = [];

  constructor(private s: JointScene, private M: Motion, private depth: number) {
    for (const m of [this.soil, this.dark, this.turf]) m.userData.stuff = "other";
    this.footMat.userData.stuff = "carrier"; this.footMat.clippingPlanes = this.footLine.clippingPlanes = this.planes; this.footMat.clipIntersection = this.footLine.clipIntersection = true;
    M.base = null; this.restLift = M.file.marks.touch - depth; M.set({ foot_lift: 0, lift: this.restLift }); this.rest = M.part("part:cradle")!.clone();
    this.root.matrixAutoUpdate = this.weed.matrixAutoUpdate = false;
    const R = rng(7), spots: [number, number][] = [], under: [number, number][] = [];
    // blades stand everywhere, closer together along the cut, where they are seen from the side
    const add = (x: number, y: number) => { (Math.abs(x) < 62 && y > -62 && y < 60 ? under : spots).push([x, y]); };
    for (const q of PIECES) {
      const n = Math.round(520 * (q.b - q.a));
      for (let i = 0; i < n; i++) { const t = q.a + (q.b - q.a) * R(), r0 = q.r(t), r1 = rim(t), r = Math.sqrt(r0 * r0 + (r1 * r1 - r0 * r0) * R()); add(r * Math.cos(t), r * Math.sin(t)); }
    }
    for (let i = 0; i < 230; i++) { const u = R(); for (const k of [-1, 1]) { const r = NEAR + u * (WALL / Math.cos(FIN) - NEAR); add(k * r * Math.cos(FIN) + (R() - 0.5), -r * Math.sin(FIN) + R() * 2); if (u < 0.75) add(k * (WALL + R() * 2), FRONT + u / 0.75 * (WALL * Math.tan(FIN) * -1 - FRONT)); } add(-HALF + 2 * HALF * R(), HALF - R() * 2); if (u < 0.55) for (const k of [-1, 1]) add(k * (WALL + (HALF - WALL) * R()), FRONT + R() * 2); }
    const shape = new THREE.BufferGeometry(); shape.setAttribute("position", new THREE.Float32BufferAttribute([-0.9, 0, 0, 0.9, 0, 0, 0.5, 0.25, 0.62, -0.9, 0, 0, 0.5, 0.25, 0.62, -0.35, 0.22, 0.6, -0.35, 0.22, 0.6, 0.5, 0.25, 0.62, 0.2, 0.7, 1], 3)); this.own.push(shape);
    const plant = (at: [number, number][], tall: number) => {
      const m = new THREE.InstancedMesh(shape, this.blade, at.length), o = new THREE.Object3D(); m.userData.at = at; m.userData.tall = at.map(() => tall * (0.55 + 0.75 * R())); m.userData.turn = at.map(() => R() * 6.283); m.userData.shade = at.map(() => R());
      m.frustumCulled = false; m.raycast = () => {}; o.updateMatrix(); return m;
    };
    this.blades = plant(spots, 13); this.pressed = plant(under, 9);
    this.levelLine = new THREE.LineSegments(new THREE.BufferGeometry().setAttribute("position", new THREE.Float32BufferAttribute([-HALF * 1.25, 0, 0, HALF * 1.25, 0, 0, 0, FRONT * 1.1, 0, 0, HALF * 1.2, 0], 3)), this.level); this.levelLine.computeLineDistances(); this.levelLine.raycast = () => {};
    this.own.push(this.levelLine.geometry);
    this.makeWeed(R);
    const lump = new THREE.OctahedronGeometry(1); this.own.push(lump); for (let i = 0; i < 26; i++) { const a = Math.PI * 2 * R(), q = PLUG * (0.45 + 0.5 * R()); this.loose.push({ x: q * Math.cos(a), y: q * Math.sin(a), z: 4 + 58 * R(), t: 0.05 + 0.75 * R(), r: 1 + 1.7 * R() }); }
    this.crumbs = new THREE.InstancedMesh(lump, this.turf, this.loose.length); this.crumbs.frustumCulled = this.crumbs.visible = false; this.crumbs.raycast = () => {};
    this.root.add(this.ground, this.blades, this.pressed, this.crumbs);
    s.extras.add(this.root, this.weed);
  }

  /** turf is a little higher or lower round the screw than under the wheels */
  private high(x: number, y: number) { return this.bump * (1 - smooth(66, 88, Math.max(Math.abs(x), Math.abs(y) * 1.02))); }

  // ------------------------------------------------------------------ the dandelion
  private tube(r: (z: number) => number, bend: (z: number) => [number, number], z0: number, z1: number, n: number, grow = 0) {
    const p: number[] = [], ix: number[] = [], K = 10;
    for (let i = 0; i <= n; i++) { const z = z0 + (z1 - z0) * i / n, [x, y] = bend(z), q = r(z) + grow; for (let k = 0; k < K; k++) { const a = k / K * 2 * Math.PI; p.push(x + q * Math.cos(a), y + q * Math.sin(a), z); } }
    for (let i = 0; i < n; i++) for (let k = 0; k < K; k++) { const a = i * K + k, b = i * K + (k + 1) % K; ix.push(a, a + K, b, b, a + K, b + K); }
    const top = p.length / 3; p.push(...[0, 1].map((q) => bend(z0)[q]), z0, ...[0, 1].map((q) => bend(z1)[q]), z1);
    for (let k = 0; k < K; k++) { ix.push(top, k, (k + 1) % K, top + 1, n * K + (k + 1) % K, n * K + k); }
    const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(p, 3)); g.setIndex(ix); this.own.push(g); return g;
  }
  private rooty(to: THREE.Group, z0: number, z1: number, side: [number, number, number][]) {
    const thick = (z: number) => 0.8 + 4.6 * Math.pow(clamp((z + 230) / 232, 0, 1), 1.7), bend = (z: number): [number, number] => [2.4 * Math.sin(z / 23) * smooth(0, -30, z), -0.4];
    const put = (g: THREE.BufferGeometry, m: THREE.Material) => { const o = new THREE.Mesh(g, m); o.raycast = () => {}; o.frustumCulled = false; to.add(o); };
    put(this.tube(thick, bend, z0, z1, 28), this.rootMat); put(this.tube(thick, bend, z0, z1, 28, 0.75), this.pen);
    // side roots: thin, a little crooked, away from the main one
    for (const [z, way, len] of side) {
      const [x0] = bend(z), r = (q: number) => 1.15 * (1 - 0.75 * q), at = (q: number) => [x0 + way * (3 + len * q), -0.4 - 0.4 * q, z - len * 0.55 * q * q - 2.4 * Math.sin(q * 7)];
      const p: number[] = [], K = 8; for (let i = 0; i < K; i++) { const a = at(i / K), b = at((i + 1) / K), ra = r(i / K), rb = r((i + 1) / K); p.push(a[0], a[1], a[2] + ra, a[0], a[1], a[2] - ra, b[0], b[1], b[2] + rb, a[0], a[1], a[2] - ra, b[0], b[1], b[2] - rb, b[0], b[1], b[2] + rb); }
      const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(p, 3)); this.own.push(g);
      const o = new THREE.Mesh(g, new THREE.MeshBasicMaterial({ side: THREE.DoubleSide })); o.userData.root = true; o.raycast = () => {}; to.add(o);
    }
  }
  private makeWeed(R: () => number) {
    const flat = (g: THREE.BufferGeometry, m: THREE.Material) => { const o = new THREE.Mesh(g, m); o.raycast = () => {}; o.frustumCulled = false; this.own.push(g); return o; };
    // leaves with teeth that point back to the middle, the sign of a dandelion
    for (let i = 0; i < 11; i++) {
      const L = 44 + 26 * R(), W = 7.5 + 2.5 * R(), a = i / 11 * 2 * Math.PI + (R() - 0.5) * 0.35, N = 6, e: [number, number][] = [[1.5, 1.6]];
      for (let k = 1; k <= N; k++) { const f = k / N, w = W * Math.sin(Math.PI * Math.min(0.94, 0.16 + 0.72 * f)); e.push([L * (f - 0.115), w], [L * (f - 0.03), w * (k === N ? 0.75 : 0.36)]); }
      e.push([L * 1.05, 0]);
      const lift = (x: number) => 3 + 11 * Math.sin(Math.PI * clamp(x / L * 0.86, 0, 1)), p: number[] = [], q: number[] = [];
      for (let k = 0; k + 1 < e.length; k++) for (const m of [-1, 1]) { const [x0, w0] = e[k], [x1, w1] = e[k + 1], c0 = [x0, 0, lift(x0) - 1.2], c1 = [x1, 0, lift(x1) - 1.2], b0 = [x0, m * w0, lift(x0)], b1 = [x1, m * w1, lift(x1)]; p.push(...c0, ...b0, ...b1, ...c0, ...b1, ...c1); q.push(...b0, ...b1); }
      const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(p, 3));
      const rib: number[] = []; for (let k = 0; k + 1 < e.length; k++) { const [x0] = e[k], [x1] = e[k + 1], t = (x: number) => 0.9 * (1 - x / L * 0.7); rib.push(x0, -t(x0), lift(x0) - 0.7, x0, t(x0), lift(x0) - 0.7, x1, -t(x1), lift(x1) - 0.7, x0, t(x0), lift(x0) - 0.7, x1, t(x1), lift(x1) - 0.7, x1, -t(x1), lift(x1) - 0.7); }
      const h = new THREE.BufferGeometry(); h.setAttribute("position", new THREE.Float32BufferAttribute(rib, 3));
      const l = new THREE.BufferGeometry(); l.setAttribute("position", new THREE.Float32BufferAttribute(q, 3)); this.own.push(l);
      const o = new THREE.Group(), n = new THREE.Group(); n.add(flat(g, this.leaf), flat(h, this.leafDark), new THREE.LineSegments(l, this.line)); o.rotation.z = a; o.add(n); this.leaves.push(n); this.weed.add(o);
    }
    // the flower: three rings of narrow petals on a short stalk
    for (let k = 0; k < 3; k++) {
      const p: number[] = [], n = 22 - k * 4, r = 13.5 - k * 3.6, up = [1.5, 5, 8][k];
      for (let i = 0; i < n; i++) { const a = (i + k * 0.5) / n * 2 * Math.PI, w = 2.5 / r, c = Math.cos, s = Math.sin; p.push(1.5 * c(a), 1.5 * s(a), 0, r * 0.9 * c(a - w), r * 0.9 * s(a - w), up, r * 0.9 * c(a + w), r * 0.9 * s(a + w), up, r * 0.9 * c(a - w), r * 0.9 * s(a - w), up, r * c(a), r * s(a), up + 0.4, r * 0.9 * c(a + w), r * 0.9 * s(a + w), up); }
      const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(p, 3)); this.flower.add(flat(g, k % 2 ? this.heart : this.petal));
    }
    this.flower.add(flat(new THREE.SphereGeometry(3.6, 10, 6).scale(1, 1, 0.8).translate(0, 0, 6), this.heart)); this.weed.add(this.flower);
    this.rooty(this.weed, 4, -this.depth, [[-24, 1, 11], [-41, -1, 12], [-58, 1, 9]]); this.weed.add(this.plug);
  }

  // ------------------------------------------------------------------ the ground
  setGround(q: { slope: number; way: Way; bump: number; kpa: number; grass: string }) {
    const a = q.slope * D2R, t = new THREE.Matrix4(); if (q.way === "across") t.makeRotationY(a); else t.makeRotationX(q.way === "up" ? -a : a);
    const same = this.ground.children.length > 0 && q.bump === this.bump && this.tilt.equals(t), inked = q.kpa === this.kpa && q.grass === this.grass;
    this.bump = q.bump; this.tilt.copy(t); this.kpa = q.kpa; this.grass = q.grass;
    this.root.matrix.copy(t); this.root.matrixWorldNeedsUpdate = true;
    // the soil in front of the cut is taken away, and the foot with it, so that the crown and the fins are seen
    const n = [new THREE.Vector3(Math.sin(FIN), Math.cos(FIN), 0), new THREE.Vector3(-Math.sin(FIN), Math.cos(FIN), 0)]; this.planes.forEach((p, i) => { p.set(n[i], 0); p.applyMatrix4(t); });
    if (!same) this.dig();
    if (!inked) this.look();
  }
  private dig() {
    for (const o of [...this.ground.children, ...this.plug.children]) { (o as THREE.Mesh).geometry.dispose(); o.removeFromParent(); }
    // the bottom of the block stays level, so the slope is a wedge of hill
    const e = this.tilt.elements, floor = (x: number, y: number) => (-BELOW - e[2] * x - e[6] * y) / e[10], z = (x: number, y: number) => this.high(x, y);
    const side = new Pile(), hole = new Pile(), top: number[] = [], line: number[] = [], L = this.depth;
    const wall = (to: Pile, from: [number, number], till: [number, number], u: number, bottom: (x: number, y: number) => number, start: (x: number, y: number) => number = z, rows = 1) => {
      const len = Math.hypot(till[0] - from[0], till[1] - from[1]), n = Math.max(1, Math.round(len / 9));
      for (let i = 0; i < n; i++) {
        const [x0, y0, x1, y1] = [0, 1].flatMap((k) => [from[0] + (till[0] - from[0]) * (i + k) / n, from[1] + (till[1] - from[1]) * (i + k) / n]);
        for (let r = 0; r < rows; r++) { const at = (x: number, y: number, f: number) => start(x, y) + (bottom(x, y) - start(x, y)) * f; to.quad([x0, y0, at(x0, y0, r / rows)], [x1, y1, at(x1, y1, r / rows)], [x1, y1, at(x1, y1, (r + 1) / rows)], [x0, y0, at(x0, y0, (r + 1) / rows)], u + len * i / n, u + len * (i + 1) / n); }
        if (start === z) line.push(x0, y0, start(x0, y0), x1, y1, start(x1, y1));
        if (to === side && start === z) line.push(x0, y0, bottom(x0, y0), x1, y1, bottom(x1, y1));
      }
      return u + len;
    };
    const upright = (x: number, y: number) => line.push(x, y, z(x, y), x, y, floor(x, y));
    for (const q of PIECES) {
      const N = Math.max(4, Math.round((q.b - q.a) / 0.09)), K = 12;
      for (let i = 0; i < N; i++) {
        const a = q.a + (q.b - q.a) * i / N, b = q.a + (q.b - q.a) * (i + 1) / N, pt = (t: number, f: number): number[] => { const r0 = q.r(t), r = r0 + (rim(t) - r0) * Math.pow(f, 1.3), x = r * Math.cos(t), y = r * Math.sin(t); return [x, y, z(x, y)]; };
        for (let k = 0; k < K; k++) { const [p, r, s, t] = [pt(a, k / K), pt(b, k / K), pt(b, (k + 1) / K), pt(a, (k + 1) / K)]; top.push(...p, ...t, ...s, ...p, ...s, ...r); }
        if (q.r(a) < WALL) { // round the screw: the hole that the plug leaves, and the soil beside it
          const own = q.r(a) === PLUG, [p, r] = [a, b].map((t) => [q.r(t) * Math.cos(t), q.r(t) * Math.sin(t)] as [number, number]); wall(own ? hole : side, p, r, q.r(a) * a, own ? () => -L + this.bump : floor);
        }
      }
    }
    const ray = (k: number, r: number): [number, number] => [k * r * Math.cos(FIN), -r * Math.sin(FIN)], far = WALL / Math.cos(FIN), yw = -far * Math.sin(FIN);
    for (const k of [1, -1]) {
      wall(side, [k * PLUG, 0], [k * NEAR, 0], k * PLUG, floor); wall(side, ray(k, NEAR), ray(k, far), k * 40, floor); wall(side, [k * WALL, yw], [k * WALL, FRONT], 90, floor);
      wall(side, [k * WALL, FRONT], [k * HALF, FRONT], k * 60, floor); wall(side, [k * HALF, FRONT], [k * HALF, HALF], 20, floor);
      for (const [x, y] of [ray(k, NEAR), ray(k, far), [k * WALL, FRONT], [k * HALF, FRONT], [k * HALF, HALF]] as [number, number][]) upright(x, y);
    }
    wall(side, [-HALF, HALF], [HALF, HALF], 0, floor);
    // under the plug the soil goes on
    const deep = () => -L + this.bump; wall(side, [-PLUG, 0], [PLUG, 0], -PLUG, floor, deep, 3);
    { const p: number[] = []; for (let i = 0; i < 14; i++) { const a = Math.PI * i / 14, b = Math.PI * (i + 1) / 14; p.push(0, 0, deep(), PLUG * Math.cos(a), PLUG * Math.sin(a), deep(), PLUG * Math.cos(b), PLUG * Math.sin(b), deep()); } const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(p, 3)); g.setAttribute("uv", new THREE.Float32BufferAttribute(p.filter((_, i) => i % 3 < 2).map((v) => v / 128), 2)); g.computeVertexNormals(); this.mesh(this.ground, g, this.dark); }
    // the end of the root stays in the ground, down to the edge of the block
    const kept = this.own.length; this.rooty(this.ground, -L - 0.5, -200, []); const low = floor(0, 0);
    for (const g of this.own.splice(kept)) { const p = g.getAttribute("position"); for (let i = 0; i < p.count; i++) if (p.getZ(i) < low) p.setZ(i, low); }
    this.mesh(this.ground, side.geometry(), this.soil); this.mesh(this.ground, hole.geometry(), this.dark);
    const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(top, 3)); g.computeVertexNormals(); this.mesh(this.ground, g, this.turf);
    const l = new THREE.BufferGeometry(); l.setAttribute("position", new THREE.Float32BufferAttribute(line, 3)); const o = new THREE.LineSegments(l, this.line); o.frustumCulled = false; o.raycast = () => {}; this.ground.add(o);
    // the plug: a half round of soil, flat side to the reader
    const pl = new Pile(), H = z(0, 0); wall(pl, [-PLUG, 0], [PLUG, 0], -PLUG, () => -L + H, () => H, 4);
    for (let i = 0; i < 14; i++) { const a = Math.PI * i / 14, b = Math.PI * (i + 1) / 14, P = (t: number): [number, number] => [PLUG * Math.cos(t), PLUG * Math.sin(t)]; wall(pl, P(a), P(b), PLUG * a, () => -L + H, () => H, 4); }
    const pg = pl.geometry(), pos = pg.getAttribute("position"); // torn off below, not cut
    for (let i = 0; i < pos.count; i++) if (pos.getZ(i) < -L + H + 1) pos.setZ(i, pos.getZ(i) + 3.2 * Math.sin(pos.getX(i) * 1.3) + 2 * Math.cos(pos.getY(i) * 2.1));
    this.mesh(this.plug, pg, this.soil); const lid: number[] = []; for (let i = 0; i < 14; i++) { const a = Math.PI * i / 14, b = Math.PI * (i + 1) / 14; lid.push(0, 0, H, PLUG * Math.cos(a), PLUG * Math.sin(a), H, PLUG * Math.cos(b), PLUG * Math.sin(b), H); }
    const lg = new THREE.BufferGeometry(); lg.setAttribute("position", new THREE.Float32BufferAttribute(lid, 3)); lg.computeVertexNormals(); this.mesh(this.plug, lg, this.turf);
    this.press(-1);
  }
  private mesh(to: THREE.Group, g: THREE.BufferGeometry, m: THREE.Material) { const o = new THREE.Mesh(g, m); o.castShadow = o.receiveShadow = true; o.frustumCulled = false; o.raycast = () => {}; to.add(o); }

  /** blades and leaves flatten under the foot: 0 free, 1 pressed */
  private pressing = -1;
  private press(f: number) {
    const o = new THREE.Object3D(), lay = (m: THREE.InstancedMesh, k: number) => { const { at, tall, turn } = m.userData as { at: [number, number][]; tall: number[]; turn: number[] }; at.forEach(([x, y], i) => { o.position.set(x, y, this.high(x, y) - 0.4); o.rotation.z = turn[i]; o.scale.set(1.1, 5 + 6 * (1 - k), tall[i] * k); o.updateMatrix(); m.setMatrixAt(i, o.matrix); }); m.instanceMatrix.needsUpdate = true; };
    if (f < 0) { lay(this.blades, 1); f = Math.max(0, this.pressing); this.pressing = -1; }
    if (Math.abs(f - this.pressing) < 0.004) return;
    this.pressing = f; lay(this.pressed, 1 - 0.8 * f);
  }

  // ------------------------------------------------------------------ colours
  /** Every colour comes from the skin. Leaves, flower and root keep theirs; soil and turf go through the photocopier. */
  look() {
    const T = (v: string) => readToken(`var(--${v})`) as Rgb, ink = T("ink"), paper = T("sheet"), leaf = T("s6"), gold = T("s4"), night = ink[0] + ink[1] > paper[0] + paper[1], set = (m: { color: THREE.Color }, c: Rgb) => m.color.setRGB(c[0], c[1], c[2], "srgb"), toner: Rgb = night ? paper : ink, white: Rgb = night ? ink : paper;
    set(this.leaf, mixed(leaf, white, night ? 0.12 : 0.2)); set(this.leafDark, mixed(leaf, toner, 0.45)); set(this.petal, mixed(gold, white, 0.3)); set(this.heart, mixed(gold, toner, 0.22)); set(this.rootMat, mixed(gold, white, 0.84)); set(this.pen, toner); set(this.line, toner); set(this.level, ink); set(this.footLine, toner);
    this.root.traverse(this.rootlets); this.weed.traverse(this.rootlets);
    const base = this.grass === "dry" ? mixed(leaf, gold, 0.75) : this.grass === "slippery" ? mixed(leaf, T("s3"), 0.35) : leaf, c = new THREE.Color();
    for (const m of [this.blades, this.pressed]) { (m.userData.shade as number[]).forEach((f, i) => { const q = mixed(base, f < 0.5 ? white : toner, Math.abs(f - 0.5) * (this.grass === "slippery" && f < 0.12 ? 1.8 : 0.9)); m.setColorAt(i, c.setRGB(q[0], q[1], q[2], "srgb")); }); if (m.instanceColor) m.instanceColor.needsUpdate = true; }
    this.paint(); this.s.invalidate();
  }
  private rootlets = (o: THREE.Object3D) => { if (o.userData.root) ((o as THREE.Mesh).material as THREE.MeshBasicMaterial).color.copy(this.pen.color); };
  /** The cut face: thatch on top, then soil with crumbs and stones. Firmer soil is darker and packed closer. In greys, the copier turns them into dots. */
  private paint() {
    const W = 1024, H = 512, c = (this.soil.map?.image as HTMLCanvasElement) ?? document.createElement("canvas"), g = c.getContext("2d")!, R = rng(11), firm = clamp((this.kpa - 6) / 39, 0, 1), grey = (v: number) => css([v, v, v]); c.width = W; c.height = H;
    const base = 0.88 - 0.2 * firm; g.fillStyle = grey(base); g.fillRect(0, 0, W, H);
    for (let i = 0; i < 900 + 1700 * firm; i++) { const y = H * R(), r = 1.5 + 5 * R() * R(); g.fillStyle = grey(base + (R() < 0.5 ? -0.24 : 0.1) * (0.4 + R())); g.beginPath(); g.ellipse(W * R(), y, r * 1.5, r, R() * 3, 0, 7); g.fill(); }
    for (let i = 0; i < 26; i++) { const x = W * R(), y = 90 + (H - 100) * R(), r = 7 + 15 * R(); g.save(); g.translate(x, y); g.rotate(R() - 0.5); g.fillStyle = grey(0.98); g.strokeStyle = grey(0.08); g.lineWidth = 3; g.beginPath(); g.ellipse(0, 0, r * 1.5, r, 0, 0, 7); g.fill(); g.stroke(); g.beginPath(); g.ellipse(-r * 0.2, -r * 0.15, r * 0.75, r * 0.4, 0, 2.6, 4.6); g.stroke(); g.restore(); }
    // roots of the grass hang down from the thatch
    g.fillStyle = grey(0.1); g.fillRect(0, 0, W, 12); g.strokeStyle = grey(0.14); g.lineWidth = 2; for (let i = 0; i < 330; i++) { let x = W * R(), y = 8; const len = 26 + 90 * R() * R(); g.beginPath(); g.moveTo(x, y); for (let k = 0; k < 5; k++) { x += (R() - 0.5) * 12; y += len / 5; g.lineTo(x, y); } g.stroke(); }
    if (!this.soil.map) { const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.wrapS = THREE.RepeatWrapping; t.anisotropy = 4; this.soil.map = t; this.soil.needsUpdate = true; }
    this.soil.map!.needsUpdate = true; this.dark.color.setScalar(0.12); this.turf.color.setScalar(0.42);
  }

  // ------------------------------------------------------------------ the robot's foot, opened along the cut
  openFoot(on: boolean) {
    const n = this.s.nodes.get("part:foot"); if (!n) return;
    if (!this.foot) { this.foot = new THREE.Mesh(n.mesh.geometry, this.footMat); this.footLines = new THREE.LineSegments(n.lines.geometry, this.footLine); for (const o of [this.foot, this.footLines]) { o.matrixAutoUpdate = false; o.frustumCulled = false; o.raycast = () => {}; this.s.extras.add(o); } this.foot.castShadow = this.foot.receiveShadow = true; this.footLines.renderOrder = 2; }
    this.foot.visible = this.footLines!.visible = on;
  }

  // ------------------------------------------------------------------ a moment
  private frame(m: Moment) {
    const B = new THREE.Matrix4(), [dx, dy] = m.toward, axis = new THREE.Vector3(-dy, dx, 0), px = dx * 88, py = dy * 76;
    B.makeTranslation(0, 0, m.rise);
    if (m.lean > 0.05) B.multiply(new THREE.Matrix4().makeTranslation(px, py, 0)).multiply(new THREE.Matrix4().makeRotationAxis(axis, m.lean * D2R)).multiply(new THREE.Matrix4().makeTranslation(-px, -py, 0));
    return B.multiply(new THREE.Matrix4().makeRotationZ(m.yaw * D2R));
  }
  /** Loose soil on its way back into the hole, `s` seconds after the shaking began. Slower than in life, or nobody would see it. */
  private crumble(s: number | undefined) {
    this.crumbs.visible = s != null; if (s == null) return;
    const o = new THREE.Object3D(); this.loose.forEach((c, i) => { const t = s - c.t, z = c.z - 520 * Math.max(0, t) ** 2; o.position.set(c.x, c.y, this.bump + z); o.rotation.set(t * 5, c.x + t * 7, 0); o.scale.setScalar(t > 0 && z > 2 - this.depth ? c.r : 0); o.updateMatrix(); this.crumbs.setMatrixAt(i, o.matrix); });
    this.crumbs.instanceMatrix.needsUpdate = true;
  }
  /** Move robot, weed and grass. `steer`: degrees by which the wheels point at the screw. */
  pose(m: Moment, steer: number) {
    const B = this.frame(m), v = { ...m.joints, lift: this.level0(m, B) };
    const t = steer * m.foot; Object.assign(v, { steer_fr: t, steer_fl: -t, steer_rr: -t, steer_rl: t });
    this.M.base = this.tilt.clone().multiply(B); this.M.set(v);
    this.press(m.foot); this.crumble(m.shake?.s);
    // the weed: in the ground, then with the screw's cradle, then in the bin
    const down = 1 - 0.78 * m.foot;
    if (m.weed === "soil") this.weed.matrix.copy(this.tilt);
    else {
      // against the cradle the weed does not move: it hangs there as it did at the deepest point
      const from = m.from ?? m, B0 = this.frame(from), at = this.rest.clone().premultiply(new THREE.Matrix4().makeTranslation(0, 0, this.level0(from, B0) - this.restLift));
      this.weed.matrix.copy(this.M.part("part:cradle")!).multiply(at.premultiply(B0).invert()).multiply(new THREE.Matrix4().makeTranslation(0, 0, -m.off * 78));
      if (m.shake) this.weed.matrix.multiply(new THREE.Matrix4().makeRotationZ(m.shake.turn * D2R));
      if (m.fall > 0) { const q = this.weed.matrix, x = new THREE.Vector3(), r = new THREE.Quaternion(), k = new THREE.Vector3(); q.decompose(x, r, k); x.lerp(new THREE.Vector3(0, 90, 88).applyMatrix4(this.tilt), m.fall); r.slerp(new THREE.Quaternion().setFromRotationMatrix(this.tilt), m.fall); /* root down, between paddle and back door */ k.setScalar(1 - 0.32 * m.fall); this.weed.matrix.compose(x, r, k); }
    }
    this.weed.matrixWorldNeedsUpdate = true;
    // leaves: pressed flat under the foot, hanging down once they are pulled out from under it
    const hang = m.weed === "soil" ? 0 : smooth(2, 46, m.lifted) * 62 * D2R;
    for (const l of this.leaves) { l.scale.z = down + (1 - down) * smooth(6, 30, m.lifted); l.rotation.y = hang; }
    const gap = 78.8 - m.depth - 3, inside = m.foot > 0.99 || m.weed !== "soil"; const air = !inside ? 20 : m.weed === "soil" ? gap : 78.8 - this.depth - 3; this.flower.position.z = this.bump + clamp(air - 9, 2, 9); this.flower.scale.z = clamp(air / 10, 0.3, 1);
    if (this.foot) { const f = this.M.part("part:foot"); if (f) { this.foot.matrix.copy(f); this.footLines!.matrix.copy(f); this.foot.matrixWorldNeedsUpdate = this.footLines!.matrixWorldNeedsUpdate = true; } }
    this.s.moved();
  }
  /** The lift's value that puts the tip where the simulation says it is, however the robot leans. */
  private level0(m: Moment, B: THREE.Matrix4) { const p = new THREE.Vector3(0, 0, -(m.depth - this.bump)), z = p.z; return m.joints.lift - (m.foot > 0.99 ? p.applyMatrix4(B).z - z : 0); }
  /** a line that is truly level, to read the slope against */
  showLevel(on: boolean) { if (on) this.s.extras.add(this.levelLine); else this.levelLine.removeFromParent(); this.s.invalidate(); }
  /** a point on the ground, in the scene's coordinates */
  place(p: [number, number, number]): [number, number, number] { return new THREE.Vector3(...p).applyMatrix4(this.tilt).toArray() as [number, number, number]; }
  dispose() {
    this.root.removeFromParent(); this.weed.removeFromParent(); this.levelLine.removeFromParent(); this.foot?.removeFromParent(); this.footLines?.removeFromParent();
    for (const g of this.own) g.dispose(); for (const o of [...this.ground.children, ...this.plug.children]) (o as THREE.Mesh).geometry.dispose();
    this.weed.traverse((o) => { if (o.userData.root) ((o as THREE.Mesh).material as THREE.Material).dispose(); });
    this.soil.map?.dispose(); for (const m of [this.soil, this.dark, this.turf, this.line, this.level, this.leaf, this.leafDark, this.rootMat, this.pen, this.petal, this.heart, this.blade, this.footMat, this.footLine]) m.dispose();
    this.blades.dispose(); this.pressed.dispose(); this.crumbs.dispose();
  }
}
