/** Thousands of joints drawn at once. One draw call: every arm is an instance of the same little machine, turned in the vertex shader.
 *  Angles come straight from the trainers: these are the joints that are learning, at the speed they are being simulated. */
import * as THREE from "three";
import type { School } from "./school";
import { lookStamp } from "../motion/bits";
import { whenStill } from "../../skins/engine/stillness";

const VERT = /* glsl */ `
attribute float kind; attribute vec3 grow; attribute vec3 offset; attribute float angle; attribute float aim; attribute vec3 tone; attribute float pick;
varying vec3 vN; varying float vUp; varying float vKind; varying vec3 vTone; varying float vFar; varying float vPick;
uniform float uTrack, uNear, uFar, uLine, uPx;
void main() {
  // kind: 0 hub, 1 arm, 2 weight turn with the joint; 3 the mark of a moving target
  float a = kind > 2.5 ? aim : angle, turns = step(0.5, kind);
  float s = sin(a), c = cos(a);
  // the drawn outline is the same machine a little fatter: as wide on paper near the reader as far away, but never thicker than the far ones can carry
  float deep = max(1.0, -(modelViewMatrix * vec4(offset, 1.0)).z);
  vec3 q = position + grow * min(uLine * uPx * deep, 0.07);
  vec3 p = q, n = normal;
  if (turns > 0.5) { p = vec3(q.x * c - q.y * s, q.x * s + q.y * c, q.z); n = vec3(normal.x * c - normal.y * s, normal.x * s + normal.y * c, normal.z); }
  float e = uTrack > 0.5 ? abs(atan(sin(angle - aim), cos(angle - aim))) : 0.0;
  vUp = uTrack > 0.5 ? 1.0 - smoothstep(0.02, 0.35, e) : smoothstep(0.55, 0.995, 0.5 - 0.5 * cos(angle));
  if (kind > 2.5 && uTrack < 0.5) p *= 0.0;
  vN = n; vKind = kind; vTone = tone; vPick = pick;
  vec4 v = modelViewMatrix * vec4(p + offset, 1.0);
  vFar = clamp((-v.z - uNear) / (uFar - uNear), 0.0, 1.0);
  gl_Position = projectionMatrix * v;
}`;
/** Paper cut-outs: white arms with an ink edge; one that does it right is printed in its class's colour. Two flat tones, no shine. */
const FRAG = /* glsl */ `
varying vec3 vN; varying float vUp; varying float vKind; varying vec3 vTone; varying float vFar; varying float vPick;
uniform vec3 uInk, uPaper, uSheet, uPink; uniform float uLine;
void main() {
  vec3 n = normalize(vN);
  float side = step(n.z, 0.55);
  vec3 c = vKind < 0.5 || vKind > 2.5 ? uInk : mix(uPaper, vTone, smoothstep(0.35, 0.8, vUp));
  if (vPick > 0.5 && vKind > 0.5) c = uPink;
  c = mix(c, uInk, side * (vKind < 0.5 ? 0.0 : 0.42));
  if (uLine > 0.0) c = uInk;
  gl_FragColor = vec4(mix(c, uSheet, min(0.78, vFar * 1.15)), 1.0);
  #include <colorspace_fragment>
}`;

/** hub, arm, weight and target mark as one geometry; the arm hangs along -y at angle 0 and is 1 long */
function machine() {
  const parts: [THREE.BufferGeometry, number][] = [
    [new THREE.CylinderGeometry(0.2, 0.2, 0.4, 12).rotateX(Math.PI / 2).translate(0, 0, -0.1), 0],
    [new THREE.BoxGeometry(0.2, 1, 0.12).translate(0, -0.5, 0.14), 1],
    [new THREE.BoxGeometry(0.5, 0.46, 0.46).translate(0, -0.98, 0.14), 2],
    [new THREE.BoxGeometry(0.16, 0.34, 0.08).translate(0, -1.42, 0.1), 3],
  ];
  const pos: number[] = [], nor: number[] = [], kind: number[] = [], grow: number[] = [], idx: number[] = [], mid = new THREE.Vector3(), out = new THREE.Vector3();
  for (const [g, k] of parts) {
    const base = pos.length / 3, p = g.getAttribute("position"), n = g.getAttribute("normal");
    g.computeBoundingBox(); g.boundingBox!.getCenter(mid);
    for (let i = 0; i < p.count; i++) { pos.push(p.getX(i), p.getY(i), p.getZ(i)); nor.push(n.getX(i), n.getY(i), n.getZ(i)); kind.push(k);
      // away from the middle of the part along every edge, so that corners stay closed
      out.fromBufferAttribute(p, i).sub(mid); out.set(Math.sign(out.x) * Math.min(1, Math.abs(out.x) * 1e3), Math.sign(out.y) * Math.min(1, Math.abs(out.y) * 1e3), Math.sign(out.z)); if (k === 0) { const r = Math.hypot(p.getX(i), p.getY(i)) || 1; out.x = p.getX(i) / r; out.y = p.getY(i) / r; } grow.push(out.x, out.y, out.z); }
    for (let i = 0; i < g.index!.count; i++) idx.push(g.index!.getX(i) + base);
    g.dispose();
  }
  const g = new THREE.InstancedBufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute("normal", new THREE.Float32BufferAttribute(nor, 3)); g.setAttribute("kind", new THREE.Float32BufferAttribute(kind, 1)); g.setAttribute("grow", new THREE.Float32BufferAttribute(grow, 3)); g.setIndex(idx);
  return g;
}
const PI = Math.PI, wrap = (a: number) => a - 2 * PI * Math.round(a / (2 * PI));

/** Where one class is in its film. */
interface Reel { at: number; rate: number; last: number; fed: number; every: number }
export interface Watched { cls: number; joint: number }

export class Field {
  readonly renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene(); private cam = new THREE.PerspectiveCamera(44, 1, 1, 1500);
  private geo = machine(); private mat: THREE.ShaderMaterial; private edge: THREE.ShaderMaterial; private rails: THREE.LineSegments; private railMat = new THREE.LineBasicMaterial({ transparent: true, opacity: 0.55 });
  private angle!: THREE.InstancedBufferAttribute; private aim!: THREE.InstancedBufferAttribute; private pick!: THREE.InstancedBufferAttribute;
  private n = 0; private shape = ""; private reels: Reel[] = [];
  private w = 1; private h = 1; private raf = 0; private last = 0; private dead = false; private theme = "";
  /** the person's push on the camera, both -1..1 */
  look = { x: 0, y: 0 }; private eased = { x: 0, y: 0 };
  private at: Float32Array = new Float32Array(0); // x, y, z per joint
  watched: Watched | null = null;
  /** joints that do it right in the frame on screen, and how fast time runs there */
  doing = 0; shown = 0; pace = 1;
  readonly onFrame = new Set<() => void>();
  constructor(readonly canvas: HTMLCanvasElement, readonly school: () => School | null, readonly task: () => string, readonly crew: () => [number, number]) {
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: "high-performance" });
    this.renderer.setPixelRatio(Math.min(2, devicePixelRatio || 1));
    this.mat = new THREE.ShaderMaterial({ vertexShader: VERT, fragmentShader: FRAG, uniforms: { uInk: { value: new THREE.Color() }, uPaper: { value: new THREE.Color() }, uSheet: { value: new THREE.Color() }, uPink: { value: new THREE.Color() }, uTrack: { value: 0 }, uNear: { value: 20 }, uFar: { value: 120 }, uPx: { value: 0.002 }, uLine: { value: 0 } } });
    // the edge shares every number with the faces but one: how fat it is
    this.edge = new THREE.ShaderMaterial({ vertexShader: VERT, fragmentShader: FRAG, side: THREE.BackSide, uniforms: { ...this.mat.uniforms, uLine: { value: 1.7 } } });
    const m = new THREE.Mesh(this.geo, this.mat), rim = new THREE.Mesh(this.geo, this.edge); m.frustumCulled = rim.frustumCulled = false;
    this.rails = new THREE.LineSegments(new THREE.BufferGeometry(), this.railMat); this.rails.frustumCulled = false;
    this.scene.add(rim, m, this.rails);
    this.raf = requestAnimationFrame(this.loop);
  }
  resize(w: number, h: number) { if (!w || !h) return; this.w = w; this.h = h; this.renderer.setSize(w, h, false); this.cam.aspect = w / h; this.cam.updateProjectionMatrix(); }

  private cast: unknown = null;
  /** a new round: everybody back to hanging, nothing left of the last film */
  private clear() {
    (this.angle.array as Float32Array).fill(0); (this.aim.array as Float32Array).fill(PI); this.angle.needsUpdate = this.aim.needsUpdate = true;
    this.doing = this.shown = 0; this.pace = 1; this.reels = this.reels.map(() => ({ at: 0, rate: 1, last: 0, fed: 0, every: 0 }));
  }
  /** Blocks of rows, one block per class, receding from the viewer. */
  private lay(classes: number, envs: number) {
    const key = `${classes}/${envs}/${this.w > 700}`; if (key === this.shape) return; this.shape = key;
    const total = classes * envs, wide = this.w / this.h;
    // big in front, an army behind: about thirty across on a wide screen, as many rows as it takes
    const across = Math.max(10, Math.round(15.5 * wide)), cols = Math.max(4, Math.round(across / classes)), rows = Math.ceil(envs / cols), dx = 2.1, dz = 2.15, gap = 2.4;
    const width = classes * cols * dx + (classes - 1) * gap;
    this.at = new Float32Array(total * 3); const tone = new Float32Array(total * 3), rail: number[] = [];
    for (let c = 0; c < classes; c++) {
      const x0 = -width / 2 + c * (cols * dx + gap) + dx / 2;
      for (let i = 0; i < envs; i++) this.at.set([x0 + (i % cols) * dx, 0, -Math.floor(i / cols) * dz], (c * envs + i) * 3);
      for (let r = 0; r < rows; r++) rail.push(x0 - dx * 0.45, 0, -r * dz - 0.28, x0 + (cols - 0.55) * dx, 0, -r * dz - 0.28);
    }
    const inst = (a: Float32Array, n: number) => new THREE.InstancedBufferAttribute(a, n);
    this.n = total;
    this.geo.setAttribute("offset", inst(this.at, 3)); this.geo.setAttribute("tone", inst(tone, 3));
    this.angle = inst(new Float32Array(total), 1); this.aim = inst(new Float32Array(total).fill(PI), 1); this.pick = inst(new Float32Array(total), 1);
    this.angle.setUsage(THREE.DynamicDrawUsage); this.aim.setUsage(THREE.DynamicDrawUsage);
    this.geo.setAttribute("angle", this.angle); this.geo.setAttribute("aim", this.aim); this.geo.setAttribute("pick", this.pick);
    this.geo.instanceCount = total;
    this.rails.geometry.dispose(); this.rails.geometry = new THREE.BufferGeometry().setAttribute("position", new THREE.Float32BufferAttribute(rail, 3));
    this.span = { width, depth: rows * dz, cols, classes, gap, dx };
    this.reels = Array.from({ length: classes }, () => ({ at: 0, rate: 1, last: 0, fed: 0, every: 0 }));
    this.theme = ""; this.watch(this.watched);
  }
  private span = { width: 1, depth: 1, cols: 1, classes: 1, gap: 0, dx: 1 };
  private paint() {
    const t = lookStamp(); if (t === this.theme) return; this.theme = t;
    const css = getComputedStyle(this.canvas), col = (k: string) => new THREE.Color(css.getPropertyValue(k).trim()), u = this.mat.uniforms;
    u.uInk.value = col("--ink"); u.uPaper.value = col("--sheet"); u.uSheet.value = col("--sheet-down"); u.uPink.value = col("--pink"); this.railMat.color = col("--rule-strong");
    const tone = this.geo.getAttribute("tone") as THREE.InstancedBufferAttribute | undefined; if (!tone) return;
    const per = this.n / this.span.classes;
    for (let c = 0; c < this.span.classes; c++) { const k = col(`--s${c + 1}`); for (let i = 0; i < per; i++) tone.setXYZ(c * per + i, k.r, k.g, k.b); }
    tone.needsUpdate = true;
  }
  private aimCamera(dt: number) {
    const k = 1 - Math.exp(-dt * 6); this.eased.x += (this.look.x - this.eased.x) * k; this.eased.y += (this.look.y - this.eased.y) * k;
    const { width, depth } = this.span, t = Math.tan((this.cam.fov * PI) / 360), wide = this.cam.aspect;
    // the front row fills the width near the lower edge; the camera is as high as it takes to bring the last row up under the headline
    const slant = width / 2 / (t * wide) / 0.95, low = Math.atan(0.72 * t), top = Math.atan(0.37 * t), spread = low + top;
    let a = 0.3, b = 1.3; // angle down to the front row
    for (let i = 0; i < 24; i++) { const m = (a + b) / 2, h = slant * Math.sin(m), d = slant * Math.cos(m); if (m - Math.atan(h / (d + depth)) < spread) a = m; else b = m; }
    const down = Math.min(1.15, a + this.eased.y * 0.14), side = this.eased.x * 0.3, h = slant * Math.sin(down), d = slant * Math.cos(down), pitch = down - low;
    this.cam.position.set(Math.sin(side) * d, h, Math.cos(side) * d);
    this.cam.lookAt(-Math.sin(side) * 100 + this.cam.position.x, h - Math.tan(pitch) * 100, this.cam.position.z - Math.cos(side) * 100);
    this.mat.uniforms.uPx.value = (2 * t) / this.h; this.mat.uniforms.uNear.value = slant; this.mat.uniforms.uFar.value = slant + depth;
  }
  /** Move every class's film on by dt and write the angles. */
  private play(dt: number) {
    const s = this.school(); if (!s) return;
    const track = this.task() === "track", a = this.angle.array as Float32Array, b = this.aim.array as Float32Array;
    this.mat.uniforms.uTrack.value = track ? 1 : 0;
    let doing = 0, pace = 0, live = 0;
    s.classes.forEach((c, ci) => {
      const r = this.reels[ci], film = c.film; if (!r || !film.length || !c.horizon) return;
      // time runs as fast as the trainer makes it: the film should last until the next round arrives
      const full = c.horizon / c.rateHz, now = performance.now();
      if (c.samples !== r.fed) { const gap = Math.min(4, (now - r.last) / 1000); if (r.fed && gap > 0.01) { r.every = r.every ? r.every * 0.85 + gap * 0.15 : gap; } r.fed = c.samples; r.last = now; }
      const wish = r.every ? (full / r.every) * (film.length > 2 ? 1.25 : film.length < 2 ? 0.85 : 1) : 1;
      r.rate += (Math.min(6, wish) - r.rate) * 0.04; pace += r.rate; live++;
      r.at += dt * r.rate * c.rateHz;
      while (r.at >= c.horizon - 1 && film.length > 1) { film.shift(); r.at -= c.horizon; if (r.at < 0) r.at = 0; }
      r.at = Math.min(r.at, c.horizon - 1);
      const f = film[0], H = c.horizon, i0 = Math.max(0, Math.min(H - 1, Math.floor(r.at))), i1 = Math.min(H - 1, i0 + 1), m = Math.min(1, Math.max(0, r.at - i0)), E = c.envs, off = ci * E;
      for (let j = 0; j < E; j++) {
        const p = f.angles[i0 * E + j], q = f.angles[i1 * E + j], d = q - p, v = Math.abs(d) > 1 ? p : p + d * m, t = f.targets[i0 * E + j];
        a[off + j] = v; b[off + j] = t;
        if (Math.abs(wrap(v - t)) < (track ? 0.05 : 0.2)) doing++;
      }
    });
    if (live) { this.doing = doing; this.shown = this.n; this.pace = pace / live; this.angle.needsUpdate = true; this.aim.needsUpdate = true; }
  }
  private loop = (now: number) => {
    if (this.dead) return;
    this.raf = requestAnimationFrame(this.loop);
    const dt = Math.min(0.05, (now - this.last) / 1000); this.last = now;
    // before the first round they hang still, in their places
    const c = this.school()?.classes, [classes, envs] = c?.length ? [c.length, c[0].envs] : this.crew();
    if (this.w < 2) return;
    this.lay(classes, envs); this.paint();
    if (c !== this.cast) { this.cast = c; this.clear(); }
    if (!this.hold) this.play(dt);
    this.aimCamera(dt);
    this.renderer.render(this.scene, this.cam);
    for (const f of this.onFrame) f();
  };
  hold = false;
  /** canvas pixels of a joint's hub, and how long its arm is there */
  spot(w: Watched): { x: number; y: number; r: number } | null {
    const i = (w.cls * (this.n / this.span.classes) + w.joint) * 3; if (i + 2 >= this.at.length) return null;
    const v = new THREE.Vector3(this.at[i], 0, this.at[i + 2]), u = v.clone().setY(1); v.project(this.cam); u.project(this.cam);
    return { x: ((v.x + 1) / 2) * this.w, y: ((1 - v.y) / 2) * this.h, r: Math.abs(((u.y - v.y) / 2) * this.h) };
  }
  /** left and right edge of a class in front, for its label */
  block(c: number): { x: number; w: number; y: number } | null {
    if (!this.n) return null;
    const { width, cols, dx, gap } = this.span, x0 = -width / 2 + c * (cols * dx + gap), a = new THREE.Vector3(x0, -1.3, 0).project(this.cam), b = new THREE.Vector3(x0 + cols * dx, -1.3, 0).project(this.cam);
    return { x: ((a.x + 1) / 2) * this.w, w: ((b.x - a.x) / 2) * this.w, y: ((1 - a.y) / 2) * this.h };
  }
  nearest(x: number, y: number): Watched | null {
    const v = new THREE.Vector3(); let best = Infinity, at = -1;
    for (let i = 0; i < this.n; i++) { v.set(this.at[i * 3], this.at[i * 3 + 1], this.at[i * 3 + 2]).project(this.cam); const d = (((v.x + 1) / 2) * this.w - x) ** 2 + (((1 - v.y) / 2) * this.h - y) ** 2; if (d < best) { best = d; at = i; } }
    const per = this.n / this.span.classes; return at < 0 || best > 1600 ? null : { cls: Math.floor(at / per), joint: at % per };
  }
  watch(w: Watched | null) {
    this.watched = w; if (!this.pick) return;
    (this.pick.array as Float32Array).fill(0); if (w) this.pick.setX(w.cls * (this.n / this.span.classes) + w.joint, 1);
    this.pick.needsUpdate = true;
  }
  /** angle and target of one joint in the frame on screen */
  read(w: Watched): [number, number] { const i = w.cls * (this.n / this.span.classes) + w.joint; return [this.angle?.getX(i) ?? 0, this.aim?.getX(i) ?? PI]; }
  dispose() { this.dead = true; cancelAnimationFrame(this.raf); this.geo.dispose(); this.mat.dispose(); this.edge.dispose(); this.rails.geometry.dispose(); this.railMat.dispose(); const r = this.renderer; whenStill(() => { r.dispose(); r.forceContextLoss(); }); }
}
