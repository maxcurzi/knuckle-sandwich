/** The 3D joint. Plain three.js in millimetres, z up, drawn only when something changed. React never touches a frame; see JointStage.tsx. */
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { acceleratedRaycast, MeshBVH } from "three-mesh-bvh";
import type { Kinematics, Layout, Part } from "../data/types";
import { bands, isRig, layerOfPart, type LayerId } from "../data/layers";
import type { PrepOut } from "./geom.worker";
import { outputAngle, pose } from "./kinematics";
import { LOOK, makeCap, makeMaterial, makeStencil, studioLight, stuffOf, tint, type PartMaterial, type Stuff, type Tint } from "./materials";

export interface Prepared { id: string; geometry: THREE.BufferGeometry; edges: THREE.BufferGeometry; coloured: boolean; box: THREE.Box3 }
export interface PartNode {
  id: string; part: Part; stuff: Stuff; layer: LayerId | null;
  mesh: THREE.Mesh<THREE.BufferGeometry, PartMaterial>; lines: THREE.LineSegments;
  box: THREE.Box3; explode: THREE.Vector3; pose: THREE.Matrix4;
  stencil?: THREE.Mesh[]; cap?: THREE.Mesh<THREE.BufferGeometry, THREE.ShaderMaterial>;
  ghost: boolean; model: string;
}
export interface Pick { id: string; /** joint coordinates of the point on the part at rest, mm */ point: [number, number, number] }

// ------------------------------------------------------------------ loading: parse, prepare in workers, cache by URL
const pool: Worker[] = [];
let ticket = 0, turn = 0;
const waiting = new Map<number, (r: PrepOut) => void>();
function prepare(position: Float32Array, index: Uint32Array | null, color: Float32Array | null): Promise<PrepOut> {
  if (!pool.length) for (let i = 0; i < 2; i++) {
    const w = new Worker(new URL("./geom.worker.ts", import.meta.url), { type: "module" });
    w.onmessage = (e: MessageEvent<PrepOut>) => { waiting.get(e.data.id)?.(e.data); waiting.delete(e.data.id); };
    pool.push(w);
  }
  const id = ++ticket;
  return new Promise((ok) => {
    waiting.set(id, ok);
    pool[turn++ % pool.length].postMessage({ id, position, index, color }, [position.buffer, ...(index ? [index.buffer] : []), ...(color ? [color.buffer] : [])] as Transferable[]);
  });
}
const cache = new Map<string, Promise<Prepared[]>>();
/** Load a GLB: one entry per named node, geometry already in joint coordinates (mm, z up). */
export function loadGlb(url: string): Promise<Prepared[]> {
  const hit = cache.get(url);
  if (hit) { cache.delete(url); cache.set(url, hit); return hit; }
  const job = (async () => {
    const gltf = await new GLTFLoader().loadAsync(url);
    gltf.scene.updateMatrixWorld(true);
    // one bucket per id: a part may be split into several meshes
    const groups = new Map<string, THREE.Mesh[]>();
    gltf.scene.traverse((o) => {
      if (!(o as THREE.Mesh).isMesh) return;
      // the loader strips ":" from names; the original survives in userData
      let id = "", n: THREE.Object3D | null = o;
      while (n && !id) { const raw = String(n.userData.name ?? n.name ?? ""); if (raw.includes(":")) id = raw; n = n.parent; }
      id ||= String(o.userData.name ?? o.name ?? "part:unnamed");
      groups.set(id, [...(groups.get(id) ?? []), o as THREE.Mesh]);
    });
    const all = new THREE.Box3().setFromObject(gltf.scene), size = all.getSize(new THREE.Vector3());
    // GLB says metres and y up; most of our tools write millimetres and z up. Read what is there instead of guessing from the extension.
    const fix = new THREE.Matrix4();
    const scale = Math.max(size.x, size.y, size.z) < 2 ? 1000 : 1;
    const centred = (lo: number, hi: number) => Math.abs(lo + hi) / Math.max(1e-9, hi - lo);
    const yUp = centred(all.min.y, all.max.y) > centred(all.min.z, all.max.z) * 1.5 && centred(all.min.z, all.max.z) < 0.25 && all.min.y > -0.1 * size.y;
    if (yUp) fix.makeRotationX(Math.PI / 2);
    fix.premultiply(new THREE.Matrix4().makeScale(scale, scale, scale));
    return Promise.all([...groups].map(async ([id, meshes]) => {
      const idx: number[] = [], col: number[] = [];
      const own = meshes.map((m) => ((Array.isArray(m.material) ? m.material[0] : m.material) as THREE.MeshStandardMaterial).color ?? new THREE.Color(1, 1, 1));
      const mixed = new Set(own.map((c) => c.getHexString())).size > 1;
      let base = 0, coloured = false;
      const v = new THREE.Vector3(), chunks: Float32Array[] = [];
      for (const [k, m] of meshes.entries()) {
        const p = m.geometry.getAttribute("position"), mat = new THREE.Matrix4().multiplyMatrices(fix, m.matrixWorld), out = new Float32Array(p.count * 3);
        for (let i = 0; i < p.count; i++) { v.fromBufferAttribute(p, i).applyMatrix4(mat); out[i * 3] = v.x; out[i * 3 + 1] = v.y; out[i * 3 + 2] = v.z; }
        chunks.push(out);
        const ix = m.geometry.index;
        if (ix) for (let i = 0; i < ix.count; i++) idx.push(ix.getX(i) + base); else for (let i = 0; i < p.count; i++) idx.push(i + base);
        const c = m.geometry.getAttribute("color");
        if (c) { coloured = true; for (let i = 0; i < p.count; i++) col.push(c.getX(i), c.getY(i), c.getZ(i)); } else for (let i = 0; i < p.count; i++) col.push(own[k].r, own[k].g, own[k].b);
        base += p.count;
        m.geometry.dispose();
      }
      const position = new Float32Array(base * 3); let at = 0;
      for (const c of chunks) { position.set(c, at); at += c.length; }
      const r = await prepare(position, new Uint32Array(idx), coloured || mixed ? new Float32Array(col) : null);
      const geometry = new THREE.BufferGeometry();
      geometry.setAttribute("position", new THREE.BufferAttribute(r.position, 3));
      geometry.setAttribute("normal", new THREE.BufferAttribute(r.normal, 3));
      if (r.color) geometry.setAttribute("color", new THREE.BufferAttribute(r.color, 3));
      geometry.computeBoundingBox(); geometry.computeBoundingSphere();
      const edges = new THREE.BufferGeometry();
      edges.setAttribute("position", new THREE.BufferAttribute(r.edges, 3));
      return { id, geometry, edges, coloured: coloured || mixed, box: geometry.boundingBox!.clone() };
    }));
  })();
  cache.set(url, job);
  job.catch(() => cache.delete(url));
  // keep the last few variants warm, no more: a big assembly is tens of megabytes
  while (cache.size > 6) cache.delete(cache.keys().next().value!);
  return job;
}

const EDGE = { light: { color: 0x141a15, opacity: 0.54 }, dark: { color: 0xe4eddc, opacity: 0.3 } };
/** On the dark sheet graphite and dark steel would sink into the ground: lift them a little. */
const LIFT: Partial<Record<Stuff, string>> = { output: "#6d776b", darksteel: "#8b9396", board: "#2b6672" };
export type View = "drawing" | "front" | "side" | "top";

export class JointScene {
  readonly renderer: THREE.WebGLRenderer;
  readonly scene = new THREE.Scene();
  readonly camera = new THREE.PerspectiveCamera(22, 1, 10, 8000);
  readonly controls: OrbitControls;
  /** add your own objects here (joint coordinates, mm, z up), then call invalidate() */
  readonly extras = new THREE.Group();
  readonly nodes = new Map<string, PartNode>();
  motor = 0; output = 0;
  /** called after every drawn frame: move overlays here, never through React state */
  onDraw = new Set<() => void>();
  /** called before every frame while running(): advance your simulation here */
  onTick = new Set<(dt: number) => void>();

  private joint = new THREE.Group();
  private key = new THREE.DirectionalLight(0xffffff, 2.1);
  private kin: Kinematics | null = null;
  private amount = 0; private target = 0;
  private plane = new THREE.Plane(new THREE.Vector3(1, 0, 0), 0);
  private cut: number | null = null;
  private cutDir = -Math.PI / 3;
  private raf = 0; private last = 0; private dirty = true; private busy = false; private keep = 0;
  private w = 1; private h = 1; private ratio = Math.min(2, devicePixelRatio || 1); private slow = 0;
  private zoom = 1; private need = 600; private base = new THREE.Vector3(); private wheel = false; private centre = new THREE.Vector3(0, 0, 50); private pan = new THREE.Vector3();
  private box0 = new THREE.Box3(); private box1 = new THREE.Box3();
  private dead = false; private ghosts = false; private focus: Set<string> | null = null;
  private lineMat = { solid: new THREE.LineBasicMaterial({ transparent: true }), ghost: new THREE.LineBasicMaterial({ transparent: true, depthWrite: false }), faint: new THREE.LineBasicMaterial({ transparent: true, depthWrite: false }) };
  private load: THREE.Group | null = null;
  /** the chain line every exploded drawing has: where things slide back together */
  private axis = new THREE.LineSegments(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ transparent: true })); private axisAt = -1;
  private lit = "";
  private fitPad = { top: 0.05, bottom: 0.05 };

  constructor(readonly canvas: HTMLCanvasElement) {
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, stencil: true, powerPreference: "high-performance" });
    const r = this.renderer;
    r.toneMapping = THREE.NeutralToneMapping; r.toneMappingExposure = 1;
    r.localClippingEnabled = true;
    r.shadowMap.enabled = true; r.shadowMap.type = THREE.PCFShadowMap; r.shadowMap.autoUpdate = false;
    r.setPixelRatio(this.ratio);
    this.scene.environment = studioLight(r);
    this.scene.environmentIntensity = 0.62;
    this.key.position.set(170, -330, 420); this.key.castShadow = true;
    this.key.shadow.mapSize.set(1536, 1536); this.key.shadow.bias = -0.0008; this.key.shadow.normalBias = 0.35; this.key.shadow.radius = 3;
    this.axis.frustumCulled = false; this.axis.raycast = () => {};
    this.scene.add(this.joint, this.axis, this.extras, this.key, this.key.target);
    this.camera.up.set(0, 0, 1);
    this.aim("drawing");
    this.controls = new OrbitControls(this.camera, canvas);
    this.controls.enableDamping = true; this.controls.dampingFactor = 0.12; this.controls.rotateSpeed = 0.8; this.controls.minDistance = 40; this.controls.maxDistance = 5000;
    this.controls.target.copy(this.centre);
    this.controls.addEventListener("start", () => this.run(2));
    this.controls.addEventListener("change", () => { this.dirty = true; });
    this.controls.addEventListener("end", () => {
      this.zoom = this.camera.position.distanceTo(this.controls.target) / this.need;
      this.pan.copy(this.controls.target).sub(this.base);
      this.run(2);
    });
    // a page with a joint in it must still scroll: the plain wheel belongs to the page unless the stage asks for it
    canvas.addEventListener("wheel", (e) => { if (!this.wheel && !e.ctrlKey && !e.metaKey) e.stopImmediatePropagation(); }, { capture: true });
    canvas.style.touchAction = "pan-y";
    canvas.addEventListener("webglcontextlost", (e) => { e.preventDefault(); });
    canvas.addEventListener("webglcontextrestored", () => { this.scene.environment = studioLight(r); this.moved(); });
    this.setTheme();
    this.measure();
    this.frame();
  }

  // ---------------------------------------------------------------- content
  /** Replace the parts that came from one model file. */
  async setModel(url: string, parts: Part[], layout: Layout | undefined, opts: { follow?: string; name?: string; rig?: boolean } = {}) {
    const prepared = await loadGlb(url);
    if (this.dead) return;
    const name = opts.name ?? url;
    for (const [id, n] of this.nodes) if (n.model === name) this.drop(id);
    const byId = new Map(parts.map((p) => [p.files.glb || p.id, p]));
    const L = bands(layout);
    const lead = opts.follow ? parts.find((p) => p.id === opts.follow) : undefined;
    for (const g of prepared) {
      if (!opts.rig && isRig(g.id)) continue;
      const known = byId.get(g.id) ?? parts.find((p) => p.id === g.id);
      const part: Part = known ?? { id: g.id, name: g.id.slice(g.id.indexOf(":") + 1), kind: g.id.startsWith("wire:") ? "wire" : g.id.startsWith("module:") ? "module" : "printed", role: "fixed", index: 0, qty: 1, material: "", mass_g: 0, files: {}, transform: [], explode: lead?.explode ?? [0, 0, 0], print: {}, library_id: "" };
      if (this.nodes.has(part.id)) this.drop(part.id);
      const stuff = stuffOf(part), mid = (g.box.min.z + g.box.max.z) / 2;
      const mesh = new THREE.Mesh(g.geometry, makeMaterial(stuff, g.coloured));
      mesh.raycast = acceleratedRaycast; mesh.matrixAutoUpdate = false; mesh.castShadow = mesh.receiveShadow = true; mesh.frustumCulled = false;
      // a wire is thinner than its own outline: copper alone reads better
      const lines = new THREE.LineSegments(part.kind === "wire" ? new THREE.BufferGeometry().setAttribute("position", new THREE.BufferAttribute(new Float32Array(0), 3)) : g.edges, this.lineMat.solid);
      lines.matrixAutoUpdate = false; lines.frustumCulled = false; lines.renderOrder = 2;
      this.joint.add(mesh, lines);
      const layer = part.kind === "fastener" ? null : layerOfPart(part.id) ?? L.find((b) => b.mm != null && mid >= b.z0 - 1e-3 && mid < b.z1)?.layer ?? null;
      this.nodes.set(part.id, { id: part.id, part, stuff, layer, mesh, lines, box: g.box, explode: new THREE.Vector3(...part.explode), pose: new THREE.Matrix4(), ghost: false, model: name });
    }
    // no explode vectors from the pipeline: spread the layers evenly along the axis
    const mine = [...this.nodes.values()].filter((n) => n.model === name);
    if (!opts.follow && mine.length > 1 && mine.every((n) => n.explode.lengthSq() === 0)) {
      const mids = mine.map((n) => (n.box.min.z + n.box.max.z) / 2), lo = Math.min(...mids), hi = Math.max(...mids), c = (lo + hi) / 2;
      mine.forEach((n, k) => n.explode.set(0, 0, (mids[k] - c) * 2.2));
    }
    this.measure();
    if (this.cut != null) this.setSection(this.cut);
    this.setTheme(); this.applyGhosts(); this.place(); this.frame();
    const idle = (globalThis as { requestIdleCallback?: (f: () => void) => void }).requestIdleCallback ?? ((f: () => void) => setTimeout(f, 60));
    for (const n of mine) idle(() => { if (!this.dead && !n.mesh.geometry.boundsTree) n.mesh.geometry.boundsTree = new MeshBVH(n.mesh.geometry); });
  }
  dropModel(name: string) { for (const [id, n] of this.nodes) if (n.model === name) this.drop(id); this.measure(); this.moved(); }
  private drop(id: string) {
    const n = this.nodes.get(id);
    if (!n) return;
    this.joint.remove(n.mesh, n.lines, ...(n.stencil ?? []));
    if (n.cap) { this.scene.remove(n.cap); n.cap.material.dispose(); }
    n.stencil?.forEach((s) => (s.material as THREE.Material).dispose());
    n.mesh.material.dispose();
    this.nodes.delete(id);
  }
  setKinematics(k: Kinematics | null) { this.kin = k; this.moved(); }

  // ---------------------------------------------------------------- pose
  /** Motor and output angle in rad. Give both when your simulation has play or twist; one alone moves the gears exactly. */
  setAngles(motor: number, output?: number) {
    this.motor = motor;
    this.output = output ?? (this.kin ? outputAngle(this.kin, motor) : motor);
    this.moved();
  }
  /** 0 = assembled, 1 = fully apart. Glides there unless told to jump. */
  setExplode(v: number, jump = false) { this.target = v; if (jump) { this.amount = v; this.moved(); this.frame(); } else this.run(1.2); }
  get explode() { return this.amount; }
  /** How far to pull apart so the drawing stands about four diameters tall, whatever the parts ask for. */
  autoExplode() {
    const h0 = this.box0.max.z - this.box0.min.z, h1 = this.box1.max.z - this.box1.min.z, d = Math.min(this.box0.max.x - this.box0.min.x, this.box0.max.y - this.box0.min.y);
    return h1 - h0 < 1 ? 0 : Math.round(Math.max(0.25, Math.min(1, (3.9 * d - h0) / (h1 - h0))) * 100) / 100;
  }
  private place() {
    const T = new THREE.Matrix4();
    for (const n of this.nodes.values()) {
      pose(n.pose, n.part.role, n.part.index, this.kin, this.motor, this.output);
      const e = n.explode, a = this.amount;
      n.mesh.matrix.multiplyMatrices(T.makeTranslation(e.x * a, e.y * a, e.z * a), n.pose);
      n.mesh.matrixWorldNeedsUpdate = true;
      n.lines.matrix.copy(n.mesh.matrix); n.lines.matrixWorldNeedsUpdate = true;
      n.stencil?.forEach((s) => { s.matrix.copy(n.mesh.matrix); s.matrixWorldNeedsUpdate = true; });
    }
    if (this.load) { const top = this.nodes.get("part:output"); this.load.position.z = this.box0.max.z + 8 + (top ? top.explode.z * this.amount : 0); this.load.rotation.z = this.output - Math.PI / 2; }
    if (this.axisAt !== this.amount) this.drawAxis();
    this.renderer.shadowMap.needsUpdate = true;
    this.dirty = true;
  }
  private drawAxis() {
    this.axisAt = this.amount;
    const b = this.bounds(), p: number[] = [], top = b.max.z + 16;
    for (let z = b.min.z - 16; z < top; z += 15.2) { p.push(0, 0, z, 0, 0, Math.min(top, z + 9)); if (z + 12.7 < top) p.push(0, 0, z + 11.5, 0, 0, z + 12.7); }
    this.axis.geometry.dispose();
    this.axis.geometry = new THREE.BufferGeometry().setAttribute("position", new THREE.Float32BufferAttribute(p, 3));
    this.axis.visible = this.amount > 0.03;
  }
  private moved() { this.place(); this.run(0); }

  // ---------------------------------------------------------------- looks
  setTint(f: (id: string) => Tint) {
    for (const n of this.nodes.values()) { const t = f(n.id); tint(n.mesh.material, t); if (n.cap) n.cap.material.uniforms.uPink.value = t === "none" ? 0 : t === "selected" ? 1 : 0.45; }
    this.invalidate();
  }
  /** X-ray: the printed housing goes to outlines so you can see inside. */
  setXray(on: boolean) { this.ghosts = on; this.applyGhosts(); }
  /** Only these stay solid; everything else becomes an outline. null shows everything. */
  setFocus(ids: Iterable<string> | null) { this.focus = ids ? new Set(ids) : null; this.applyGhosts(); }
  setVisible(f: (id: string) => boolean) { for (const n of this.nodes.values()) { n.mesh.visible = n.lines.visible = f(n.id); } this.invalidate(); }
  private applyGhosts() {
    for (const n of this.nodes.values()) {
      const g = (this.ghosts && n.part.kind === "printed" && n.part.role === "fixed" && n.stuff !== "carrier") || (this.focus != null && !this.focus.has(n.id));
      n.ghost = g;
      const m = n.mesh.material;
      if (m.transparent !== g) { m.transparent = g; m.needsUpdate = true; }
      m.opacity = g ? 0.045 : 1; m.depthWrite = !g; m.side = g ? THREE.FrontSide : THREE.DoubleSide; n.mesh.castShadow = !g; n.mesh.renderOrder = g ? 3 : 0;
      // the outer shell keeps its outline, everything busy inside steps further back
      n.lines.material = !g ? this.lineMat.solid : n.stuff === "housing" || n.stuff === "carrier" ? this.lineMat.ghost : this.lineMat.faint;
      if (n.cap) { const on = this.cut != null && !g; n.cap.visible = on; n.stencil!.forEach((s) => (s.visible = on)); }
    }
    this.renderer.shadowMap.needsUpdate = true;
    this.invalidate();
  }
  setTheme() {
    const t = getComputedStyle(this.canvas).colorScheme.includes("dark") || getComputedStyle(document.documentElement).colorScheme === "dark" ? "dark" : "light";
    const e = EDGE[t];
    this.lineMat.solid.color.set(e.color); this.lineMat.solid.opacity = e.opacity;
    this.axis.material.color.set(t === "dark" ? 0xe4eddc : 0x141a15); this.axis.material.opacity = 0.7;
    this.lineMat.ghost.color.set(t === "dark" ? 0xa9b8a2 : 0x3b463a); this.lineMat.ghost.opacity = 0.3;
    this.lineMat.faint.color.copy(this.lineMat.ghost.color); this.lineMat.faint.opacity = 0.055;
    this.scene.environmentIntensity = t === "dark" ? 0.62 : 0.74;
    this.key.intensity = t === "dark" ? 2 : 2.4;
    this.lit = t;
    for (const n of this.nodes.values()) {
      const lift = LIFT[n.stuff], m = n.mesh.material;
      if (!lift || m.vertexColors) continue;
      const was = m.color.equals(m.userData.base);
      m.userData.base.set(t === "dark" ? lift : LOOK[n.stuff].color);
      if (was) m.color.copy(m.userData.base);
      if (n.cap) (n.cap.material.uniforms.uBase.value as THREE.Color).set(t === "dark" ? lift : LOOK[n.stuff].color);
    }
    this.invalidate();
  }
  get theme() { return this.lit; }

  /** Cut the joint with a plane through (or beside) its axis. mm = 0 cuts through the middle, null closes it again. */
  setSection(mm: number | null, direction = this.cutDir) {
    this.cut = mm; this.cutDir = direction;
    const on = mm != null, n = new THREE.Vector3(Math.cos(direction), Math.sin(direction), 0);
    this.plane.set(n.clone().negate(), mm ?? 0);
    const planes = on ? [this.plane] : [];
    this.lineMat.solid.clippingPlanes = this.lineMat.ghost.clippingPlanes = this.lineMat.faint.clippingPlanes = planes;
    let i = 0;
    for (const p of this.nodes.values()) {
      const m = p.mesh.material;
      if ((m.clippingPlanes?.length ?? 0) !== planes.length) m.needsUpdate = true;
      m.clippingPlanes = planes; m.clipShadows = true;
      if (on && !p.cap) {
        const order = 10 + i;
        p.stencil = [THREE.BackSide, THREE.FrontSide].map((side) => {
          const s = new THREE.Mesh(p.mesh.geometry, makeStencil(side as THREE.Side, [this.plane]));
          s.matrixAutoUpdate = false; s.renderOrder = order; s.frustumCulled = false; s.raycast = () => {};
          this.joint.add(s);
          return s;
        });
        const g = new THREE.BufferGeometry();
        g.setAttribute("position", new THREE.BufferAttribute(new Float32Array(12), 3)); g.setAttribute("uv", new THREE.BufferAttribute(new Float32Array(8), 2)); g.setIndex([0, 1, 2, 0, 2, 3]);
        p.cap = new THREE.Mesh(g, makeCap(p.stuff, this.plane, p.part.index % 2 === 1, i));
        p.cap.renderOrder = order + 0.5; p.cap.frustumCulled = false; p.cap.raycast = () => {};
        this.scene.add(p.cap);
      }
      i++;
      if (p.cap && on) {
        // a quad in the cutting plane, wide enough for anything
        const u = [-Math.sin(direction), Math.cos(direction)], S = 400, pos = p.cap.geometry.getAttribute("position") as THREE.BufferAttribute, uv = p.cap.geometry.getAttribute("uv") as THREE.BufferAttribute;
        [[-S, -S], [S, -S], [S, S], [-S, S]].forEach(([a, z], k) => { pos.setXYZ(k, n.x * mm + u[0] * a, n.y * mm + u[1] * a, z + 50); uv.setXY(k, a, z); });
        pos.needsUpdate = uv.needsUpdate = true;
      }
    }
    this.place();
    this.applyGhosts();
  }
  /** The arm and payload from the requirements, drawn plainly. At 0 rad it points to -y, as in mechanics.json. */
  setLoad(arm: { length_mm: number; payload_kg: number } | null) {
    if (this.load) { this.joint.remove(this.load); this.load.traverse((o) => { if (o instanceof THREE.Mesh || o instanceof THREE.LineSegments) o.geometry.dispose(); }); this.load = null; }
    if (arm) {
      const g = new THREE.Group(), mat = makeMaterial("output", false), steel = makeMaterial("steel", false);
      const bar = new THREE.Mesh(new THREE.BoxGeometry(arm.length_mm + 24, 22, 8), mat); bar.position.x = arm.length_mm / 2;
      const r = Math.max(9, 14 * Math.cbrt(arm.payload_kg / 0.3)), w = new THREE.Mesh(new THREE.CylinderGeometry(r, r, r * 1.6, 48).rotateX(Math.PI / 2), steel); w.position.set(arm.length_mm, 0, 4 + r * 0.8);
      for (const m of [bar, w]) { m.castShadow = m.receiveShadow = true; m.raycast = () => {}; const e = new THREE.LineSegments(new THREE.EdgesGeometry(m.geometry, 30), this.lineMat.solid); e.position.copy(m.position); g.add(m, e); }
      this.load = g; this.joint.add(g);
    }
    this.measure(); this.moved(); this.frame();
  }

  // ---------------------------------------------------------------- camera
  aim(v: View) {
    const d = { drawing: [0.62, -1, 0.42], front: [0, -1, 0.0001], side: [1, 0, 0.0001], top: [0, -0.0001, 1] }[v];
    this.camera.position.copy(this.centre).add(new THREE.Vector3(...d).normalize().multiplyScalar(this.camera.position.distanceTo(this.centre) || 600));
    if (this.controls) { this.controls.update(); this.run(0); }
  }
  /** Leave free space at the edges, as a share of the height (a caption, a control strip). */
  setPadding(top: number, bottom: number) { this.fitPad = { top, bottom }; this.frame(); }
  zoomBy(f: number) { this.zoom = Math.max(0.12, Math.min(3, this.zoom / f)); this.frame(); }
  resetView() { this.zoom = 1; this.pan.set(0, 0, 0); this.aim("drawing"); this.frame(); }
  /** Let the plain mouse wheel zoom (for a stage that fills its view). Ctrl + wheel and pinch always zoom. */
  enableWheel(on: boolean) { this.wheel = on; this.canvas.style.touchAction = on ? "none" : "pan-y"; }
  private measure() {
    this.box0.makeEmpty(); this.box1.makeEmpty();
    for (const n of this.nodes.values()) {
      const r = Math.max(Math.abs(n.box.min.x), n.box.max.x, Math.abs(n.box.min.y), n.box.max.y), b = n.part.role === "fixed" ? n.box.clone() : new THREE.Box3(new THREE.Vector3(-r, -r, n.box.min.z), new THREE.Vector3(r, r, n.box.max.z));
      this.box0.union(b); this.box1.union(b.clone().translate(n.explode));
    }
    this.axisAt = -1;
    if (this.box0.isEmpty()) { this.box0.set(new THREE.Vector3(-45, -45, 0), new THREE.Vector3(45, 45, 96)); this.box1.copy(this.box0); }
  }
  /** Bounding box of what is on screen now. */
  bounds(): THREE.Box3 {
    const a = this.amount;
    const b = new THREE.Box3(this.box0.min.clone().lerp(this.box1.min, a), this.box0.max.clone().lerp(this.box1.max, a));
    if (this.load) { const r = this.load.children.reduce((m, c) => Math.max(m, c.position.x + 24), 0); b.expandByPoint(new THREE.Vector3(r, r, b.max.z + 34)).expandByPoint(new THREE.Vector3(-r, -r, 0)); }
    return b;
  }
  /** Fit the camera to the joint, keeping the direction and the zoom the person chose. */
  frame() {
    const b = this.bounds(), c = b.getCenter(new THREE.Vector3());
    const dir = this.camera.position.clone().sub(this.controls?.target ?? this.centre).normalize();
    const right = new THREE.Vector3().crossVectors(dir, this.camera.up).normalize().negate(), up = new THREE.Vector3().crossVectors(dir, right).normalize();
    const t = Math.tan((this.camera.fov * Math.PI) / 360), asp = this.w / this.h, free = 1 - this.fitPad.top - this.fitPad.bottom;
    let need = 0; const p = new THREE.Vector3();
    for (let i = 0; i < 8; i++) {
      p.set(i & 1 ? b.max.x : b.min.x, i & 2 ? b.max.y : b.min.y, i & 4 ? b.max.z : b.min.z).sub(c);
      // corners of a round thing do not exist: pull them in to the circle
      p.x *= 0.78; p.y *= 0.78;
      need = Math.max(need, Math.abs(p.dot(up)) / (t * free) + p.dot(dir), Math.abs(p.dot(right)) / (t * asp * 0.95) + p.dot(dir));
    }
    const dist = need * this.zoom;
    this.need = need;
    // shift so the joint sits in the middle of the free space
    this.base.copy(c).addScaledVector(up, (this.fitPad.top - this.fitPad.bottom) * dist * t);
    this.centre.copy(this.base).add(this.pan);
    this.camera.position.copy(this.centre).addScaledVector(dir, dist);
    this.camera.near = Math.max(5, dist - 700); this.camera.far = dist + 900;
    this.camera.updateProjectionMatrix();
    this.controls?.target.copy(this.centre);
    this.camera.lookAt(this.centre);
    const k = this.key, s = Math.max(b.max.z - b.min.z, 120) * 0.62 + 40;
    k.target.position.copy(c); k.position.copy(c).add(new THREE.Vector3(170, -330, 420).normalize().multiplyScalar(700));
    Object.assign(k.shadow.camera, { left: -s, right: s, top: s, bottom: -s, near: 100, far: 1400 }); k.shadow.camera.updateProjectionMatrix();
    this.renderer.shadowMap.needsUpdate = true;
    this.run(0);
  }
  resize(w: number, h: number) {
    if (!w || !h || (w === this.w && h === this.h)) return;
    this.w = w; this.h = h;
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.frame();
    this.draw();
  }

  // ---------------------------------------------------------------- pointing
  private ray = new THREE.Raycaster();
  /** What is under this pixel (canvas coordinates)? Ghosts and the cut-away half do not count. */
  pick(x: number, y: number): Pick | null {
    this.ray.setFromCamera(new THREE.Vector2((x / this.w) * 2 - 1, 1 - (y / this.h) * 2), this.camera);
    const list = [...this.nodes.values()].filter((n) => n.mesh.visible && !n.ghost).map((n) => n.mesh);
    const planeSide = (p: THREE.Vector3) => this.cut == null || this.plane.distanceToPoint(p) >= -0.01;
    let best: THREE.Intersection | undefined;
    if (this.cut == null) { (this.ray as unknown as { firstHitOnly: boolean }).firstHitOnly = true; best = this.ray.intersectObjects(list, false)[0]; }
    else {
      (this.ray as unknown as { firstHitOnly: boolean }).firstHitOnly = false;
      best = this.ray.intersectObjects(list, false).find((h) => planeSide(h.point));
    }
    if (!best) return null;
    const n = [...this.nodes.values()].find((q) => q.mesh === best!.object)!;
    const p = best.point.clone().applyMatrix4(n.mesh.matrix.clone().invert());
    const r = (v: number) => Math.round(v * 100) / 100;
    return { id: n.id, point: [r(p.x), r(p.y), r(p.z)] };
  }
  private v = new THREE.Vector3();
  /** Joint coordinates to canvas pixels. With an id, the point rides on that part as it moves and explodes. */
  project(p: readonly [number, number, number] | THREE.Vector3, id?: string): { x: number; y: number; front: boolean } {
    const v = p instanceof THREE.Vector3 ? this.v.copy(p) : this.v.set(p[0], p[1], p[2]);
    const n = id ? this.nodes.get(id) : undefined;
    if (n) v.applyMatrix4(n.mesh.matrix);
    v.project(this.camera);
    return { x: ((v.x + 1) / 2) * this.w, y: ((1 - v.y) / 2) * this.h, front: v.z < 1 };
  }
  /** Is a point on a part hidden behind something? */
  hidden(p: readonly [number, number, number], id: string): boolean {
    const n = this.nodes.get(id); if (!n) return false;
    const w = new THREE.Vector3(...p).applyMatrix4(n.mesh.matrix);
    if (this.cut != null && this.plane.distanceToPoint(w) < 0) return true;
    const d = this.camera.position.distanceTo(w);
    this.ray.set(this.camera.position, w.clone().sub(this.camera.position).normalize());
    (this.ray as unknown as { firstHitOnly: boolean }).firstHitOnly = true;
    const hit = this.ray.intersectObjects([...this.nodes.values()].filter((q) => !q.ghost).map((q) => q.mesh), false)[0];
    return !!hit && hit.distance < d - 1.5;
  }
  /** Leftmost and rightmost silhouette points of a layer, in canvas pixels, for leader lines. */
  layerEdge(layer: LayerId, side: "left" | "right" = "left"): { x: number; y: number } | null {
    // the arm has no part here: point at the axis it turns about
    if (layer === "load") return this.nodes.size ? this.project(new THREE.Vector3(0, 0, this.bounds().max.z + 12)) : null;
    // the widest part speaks for its layer, so the line always ends on something solid
    let best: THREE.Box3 | null = null, r = 0;
    for (const n of this.nodes.values()) if (n.layer === layer && n.part.kind !== "wire") {
      const w = Math.min(n.box.max.x - n.box.min.x, n.box.max.y - n.box.min.y) / 2;
      if (w > r + 0.5) { r = w; best = n.box.clone().translate(this.v.copy(n.explode).multiplyScalar(this.amount)); }
    }
    if (!best) return null;
    const right = new THREE.Vector3().setFromMatrixColumn(this.camera.matrixWorld, 0), p = best.getCenter(new THREE.Vector3());
    if (best.min.x < 0 && best.max.x > 0 && best.min.y < 0 && best.max.y > 0) p.setX(0).setY(0);
    return this.project(p.addScaledVector(right, side === "left" ? -r : r));
  }
  /** Ids of the parts in a layer. */
  partsIn(layer: LayerId) { return [...this.nodes.values()].filter((n) => n.layer === layer).map((n) => n.id); }

  // ---------------------------------------------------------------- frames
  invalidate() { this.dirty = true; this.run(0); }
  /** Keep drawing for this many seconds (0 = one frame). While onTick has a callback it runs without pause. */
  run(seconds: number) {
    this.keep = Math.max(this.keep, performance.now() + seconds * 1000);
    // inside the loop nothing is scheduled: the loop decides at its end, or it would start a second one beside itself
    if (!this.raf && !this.busy && !this.dead) { this.last = performance.now(); this.raf = requestAnimationFrame(this.loop); }
  }
  private loop = (now: number) => {
    this.raf = 0;
    if (this.dead) return;
    this.busy = true;
    const gap = now - this.last, dt = Math.min(0.05, Math.max(0, gap / 1000)); this.last = now;
    for (const f of this.onTick) f(dt);
    const gliding = Math.abs(this.target - this.amount) > 1e-4;
    if (gliding) {
      this.amount += (this.target - this.amount) * (1 - Math.exp(-dt * 7));
      if (Math.abs(this.target - this.amount) < 5e-4) this.amount = this.target;
      this.place(); this.frame();
    }
    if (this.controls.update()) this.dirty = true;
    if (this.dirty) { this.dirty = false; this.draw(); this.pace(gap); }
    this.busy = false;
    if (!this.dead && (gliding || this.onTick.size || now < this.keep || this.dirty)) this.raf = requestAnimationFrame(this.loop);
  };
  /** Weak graphics chip: give up sharpness before giving up smoothness. */
  private pace(gap: number) {
    if (gap > 5 && gap < 250) this.slow = this.slow * 0.94 + (gap > 21 ? 1 : 0) * 0.06; else return;
    if (this.slow > 0.75 && this.ratio > 1) { this.ratio = Math.max(1, this.ratio - 0.35); this.renderer.setPixelRatio(this.ratio); this.renderer.setSize(this.w, this.h, false); this.slow = 0; this.dirty = true; }
  }
  draw() {
    this.scene.updateMatrixWorld();
    this.renderer.render(this.scene, this.camera);
    for (const f of this.onDraw) f();
  }
  /** Numbers for a performance readout. */
  get info() { const i = this.renderer.info.render; return { calls: i.calls, triangles: i.triangles, ratio: this.ratio }; }

  dispose() {
    this.dead = true;
    cancelAnimationFrame(this.raf);
    this.controls.dispose();
    for (const id of [...this.nodes.keys()]) this.drop(id);
    this.scene.environment?.dispose();
    this.renderer.dispose();
    this.renderer.forceContextLoss();
  }
}
