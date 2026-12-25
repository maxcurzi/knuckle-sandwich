/** The 3D model: a joint, a robot, or anything from 10 mm to 3 m. Plain three.js in millimetres, z up, drawn only when something changed. React never touches a frame; see JointStage.tsx.
 *  Everything goes through the skin's photocopier (materials.ts): dots, two inks, a drawn outline. On top of that the joint can lie on cut paper
 *  (`setCut`) and, on the overview, come apart into crooked slices, one per layer (`setSlices`). All of it is worked out from the model, so any joint gets it. */
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { acceleratedRaycast, MeshBVH } from "three-mesh-bvh";
import { readGlb } from "./glb";
import type { Kinematics, Layout, Part } from "../data/types";
import { bands, isRig, LAYERS, layerOfPart, type LayerId } from "../data/layers";
import { spread } from "./spread";
import type { InkLook } from "../skins/types";
import { hash, rng } from "../skins/engine/seed";
import { whenStill } from "../skins/engine/stillness";
import type { PrepOut } from "./geom.worker";
import { outputAngle, pose } from "./kinematics";
import { ink, inkColor, makeCap, makeInk, makeLine, makeMaterial, makeOutline, makeSheet, makeStencil, setInk, studioLight, stuffOf, tint, type Paint, type PartMaterial, type Stuff, type Tint } from "./materials";

export interface Prepared { id: string; geometry: THREE.BufferGeometry; edges: THREE.BufferGeometry; coloured: boolean; box: THREE.Box3; /** what the design painted it with */ paint: Paint }
export interface PartNode {
  id: string; part: Part; stuff: Stuff; layer: LayerId | null;
  mesh: THREE.Mesh<THREE.BufferGeometry, PartMaterial>; lines: THREE.LineSegments;
  box: THREE.Box3; explode: THREE.Vector3; pose: THREE.Matrix4;
  /** the drawn outline, and the slice this part belongs to */
  outline: THREE.Mesh | null; slice: LayerId; shown: boolean;
  /** a few points on the outside of the part, for cutting the paper around it */
  hull: Float32Array;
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
    const gltf = await readGlb(url);
    gltf.scene.updateMatrixWorld(true);
    // one bucket per id: a part may be split into several meshes
    const groups = new Map<string, THREE.Mesh[]>();
    gltf.scene.traverse((o) => {
      if (!(o as THREE.Mesh).isMesh) return;
      // the loader strips ":" from names; the original survives in userData
      let id = "", n: THREE.Object3D | null = o;
      // copies of one part (part:foot, part:foot.2) are one thing to talk about: they say so themselves
      for (let q: THREE.Object3D | null = o; q && !id; q = q.parent) if (typeof q.userData.part === "string") id = q.userData.part;
      while (n && !id) { const raw = String(n.userData.name ?? n.name ?? ""); if (raw.includes(":")) id = raw; n = n.parent; }
      id ||= String(o.userData.name ?? o.name ?? "part:unnamed");
      groups.set(id, [...(groups.get(id) ?? []), o as THREE.Mesh]);
    });
    const all = new THREE.Box3().setFromObject(gltf.scene), size = all.getSize(new THREE.Vector3());
    // GLB says metres and y up; most of our tools write millimetres and z up. Read what is there instead of guessing from the extension.
    const fix = new THREE.Matrix4();
    const told = gltf.scene.userData as { units?: string; up?: string };
    const scale = told.units === "mm" ? 1 : told.units === "m" || Math.max(size.x, size.y, size.z) < 2 ? 1000 : 1;
    const centred = (lo: number, hi: number) => Math.abs(lo + hi) / Math.max(1e-9, hi - lo);
    const yUp = told.up ? told.up === "y" : centred(all.min.y, all.max.y) > centred(all.min.z, all.max.z) * 1.5 && centred(all.min.z, all.max.z) < 0.25 && all.min.y > -0.1 * size.y;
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
      geometry.setAttribute("smoothed", new THREE.BufferAttribute(r.smooth, 3));
      if (r.color) geometry.setAttribute("color", new THREE.BufferAttribute(r.color, 3));
      geometry.computeBoundingBox(); geometry.computeBoundingSphere();
      const edges = new THREE.BufferGeometry();
      edges.setAttribute("position", new THREE.BufferAttribute(r.edges, 3));
      const first = (Array.isArray(meshes[0].material) ? meshes[0].material[0] : meshes[0].material) as THREE.MeshStandardMaterial;
      return { id, geometry, edges, coloured: coloured || mixed, box: geometry.boundingBox!.clone(), paint: { color: `#${own[0].getHexString()}`, metal: (first.metalness ?? 0) > 0.5 } };
    }));
  })();
  cache.set(url, job);
  job.catch(() => cache.delete(url));
  // keep the last few variants warm, no more: a big assembly is tens of megabytes
  while (cache.size > 6) {
    const [k, old] = cache.entries().next().value!; cache.delete(k);
    // the graphics chip keeps shapes across scenes (see Bench below), so they have to be given back by hand; one still on screen is simply sent again
    void old.then((ps) => ps.forEach((p) => { p.geometry.dispose(); p.edges.dispose(); }), () => {});
  }
  return job;
}

/** Directions in which a part is measured for its paper: rings of sixteen, and the poles. */
const FEEL: [number, number, number][] = [[0, 0, 1], [0, 0, -1], ...[-0.9, -0.3, 0.3, 0.9].flatMap((e) => Array.from({ length: 16 }, (_, i): [number, number, number] => { const a = (i / 16) * 2 * Math.PI, c = Math.cos(e); return [Math.cos(a) * c, Math.sin(a) * c, Math.sin(e)]; }))];
const hulls = new WeakMap<THREE.BufferGeometry, Float32Array>();
function hullOf(g: THREE.BufferGeometry): Float32Array {
  const hit = hulls.get(g); if (hit) return hit;
  const p = g.getAttribute("position").array as Float32Array, best = new Float32Array(FEEL.length).fill(-Infinity), at = new Uint32Array(FEEL.length), step = Math.max(1, Math.floor(p.length / 3 / 9000)) * 3;
  for (let i = 0; i < p.length; i += step) for (let k = 0; k < FEEL.length; k++) { const f = FEEL[k], v = p[i] * f[0] + p[i + 1] * f[1] + p[i + 2] * f[2]; if (v > best[k]) { best[k] = v; at[k] = i; } }
  const out = new Float32Array(FEEL.length * 3);
  at.forEach((i, k) => { out[k * 3] = p[i]; out[k * 3 + 1] = p[i + 1]; out[k * 3 + 2] = p[i + 2]; });
  hulls.set(g, out);
  return out;
}
/** A canvas with everything the graphics chip has learned: context, compiled inks, shapes, the light. Making one or throwing one away stops the page
 *  for up to a third of a second on a busy chip, right in the middle of a page change. So a scene that ends leaves its bench to the next one. */
interface GlBench { canvas: HTMLCanvasElement; renderer: THREE.WebGLRenderer; light: THREE.Texture; /** inks of the scene before: kept until the next one has compiled its own, so nothing is compiled twice */ stale: THREE.Material[] }
const shelf: GlBench[] = [];
function takeBench(): GlBench {
  for (let b = shelf.pop(); b; b = shelf.pop()) if (!b.renderer.getContext().isContextLost()) return b;
  const canvas = document.createElement("canvas"), r = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, stencil: true, powerPreference: "high-performance" });
  // asking the chip whether a program is good makes the page wait for it; the answer only helps somebody who writes shaders
  r.debug.checkShaderErrors = import.meta.env.DEV;
  r.toneMapping = THREE.NeutralToneMapping; r.toneMappingExposure = 1; r.localClippingEnabled = true;
  r.shadowMap.enabled = true; r.shadowMap.type = THREE.PCFShadowMap; r.shadowMap.autoUpdate = false;
  return { canvas, renderer: r, light: studioLight(r), stale: [] };
}
/** At most two wait for work: one for the page and one for the press. Any more are taken apart when nothing moves. */
function putBench(b: GlBench) {
  if (shelf.length < 2 && !b.renderer.getContext().isContextLost()) { shelf.push(b); return; }
  whenStill(() => { b.stale.forEach((m) => m.dispose()); b.light.dispose(); b.renderer.dispose(); b.renderer.forceContextLoss(); });
}

/** The lamp of the photocopier: from the left, so every round thing has a white side and a black one. */
const LAMP = new THREE.Vector3(-300, -210, 390).normalize();
/** One piece of paper with parts on it. Coordinates are canvas pixels. */
export interface Slip { key: string; layer: LayerId; nodes: PartNode[]; loose: THREE.Object3D[]; z: number; poly: [number, number][]; /** what the crooked slice does to the picture: a turn about (cx, cy) and a push */ turn: number; cx: number; cy: number; dx: number; dy: number }
/** `from`: how far apart the model must be before the scissors go through it. Below that it is one piece on one sheet of paper */
export interface Slices { crooked: number; gap: number; from?: number }
export type View = "drawing" | "front" | "side" | "top";

/** Scenes on screen. A canvas only has a picture in the moment it is drawn, so whoever wants to copy one asks first. */
const onScreen = new Set<JointScene>();
export const redrawStages = () => onScreen.forEach((s) => { if (s.canvas.isConnected) s.draw(); });

export class JointScene {
  readonly canvas: HTMLCanvasElement;
  readonly renderer: THREE.WebGLRenderer;
  private bench: GlBench; private listen = new AbortController();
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
  private key = new THREE.DirectionalLight(0xffffff, 3.1);
  private kin: Kinematics | null = null;
  private amount = 0; private target = 0;
  private plane = new THREE.Plane(new THREE.Vector3(1, 0, 0), 0);
  private cut: number | null = null;
  private cutDir = -Math.PI / 3;
  private raf = 0; private last = 0; private dirty = true; private busy = false; private keep = 0;
  private w = 1; private h = 1; private ratio = Math.min(2, devicePixelRatio || 1); private slow = 0;
  private zoom = 1; private need = 600; private base = new THREE.Vector3(); private wheel = false; private centre = new THREE.Vector3(0, 0, 50); private pan = new THREE.Vector3();
  private box0 = new THREE.Box3(); private box1 = new THREE.Box3();
  private dead = false; private held = false; private ghosts = false; private focus: Set<string> | null = null;
  private ink = makeInk(); private lineU = makeLine(); private outlineMat = makeOutline(this.lineU); private look: InkLook | null = null; private quiet = false;
  private paper = false; private slices: Slices | null = null; private slips: Slip[] = [];
  private table = new THREE.Scene(); private flat = new THREE.Camera(); private shadeMat = makeSheet(); private rimMat = makeSheet(); private sheetMat = makeSheet(); private sheets: THREE.Mesh[] = [];
  private speck = new THREE.WebGLRenderTarget(1, 1); private tints: (id: string) => Tint = () => "none";
  /** `pen`: around a result. A result is printed on the sheet, not on paper of its own, so its edges take the colour of the writing */
  private lineMat = { solid: new THREE.LineBasicMaterial({ transparent: true }), pen: new THREE.LineBasicMaterial({ transparent: true }), ghost: new THREE.LineBasicMaterial({ transparent: true, depthWrite: false }), faint: new THREE.LineBasicMaterial({ transparent: true, depthWrite: false }) };
  private load: THREE.Group | null = null;
  /** the chain line every exploded drawing has: where things slide back together */
  private axis = new THREE.LineSegments(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ transparent: true })); private axisAt = -1;
  private lit = "light";
  private fitPad = { top: 0.05, bottom: 0.05 };

  /** The scene brings its own canvas: put `canvas` where it belongs. */
  constructor() {
    const b = (this.bench = takeBench()), r = (this.renderer = b.renderer), canvas = (this.canvas = b.canvas), signal = this.listen.signal;
    r.setPixelRatio(this.ratio); r.autoClear = true; r.setRenderTarget(null); r.clear();
    this.scene.environment = b.light;
    this.scene.environmentIntensity = 0.42;
    this.key.position.copy(LAMP).multiplyScalar(560); this.key.castShadow = true;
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
    canvas.addEventListener("wheel", (e) => { if (!this.wheel && !e.ctrlKey && !e.metaKey) e.stopImmediatePropagation(); }, { capture: true, signal });
    canvas.style.touchAction = "pan-y";
    canvas.addEventListener("webglcontextlost", (e) => { e.preventDefault(); }, { signal });
    canvas.addEventListener("webglcontextrestored", () => { this.scene.environment = b.light = studioLight(r); this.moved(); }, { signal });
    for (const m of [this.shadeMat, this.rimMat, this.sheetMat]) { const q = new THREE.Mesh(new THREE.BufferGeometry(), m); q.frustumCulled = false; q.renderOrder = this.sheets.length; this.sheets.push(q); this.table.add(q); }
    this.measure();
    this.frame();
    onScreen.add(this);
  }

  // ---------------------------------------------------------------- content
  /** Replace the parts that came from one model file. */
  async setModel(url: string, parts: Part[], layout: Layout | undefined, opts: { follow?: string; name?: string; rig?: boolean; /** an open design */ free?: boolean } = {}) {
    const prepared = await loadGlb(url);
    if (this.dead) return;
    const name = opts.name ?? url;
    if (!opts.follow) this.free = !!opts.free;
    for (const [id, n] of this.nodes) if (n.model === name) this.drop(id);
    const byId = new Map(parts.map((p) => [p.files.glb || p.id, p]));
    const L = bands(layout);
    const lead = opts.follow ? parts.find((p) => p.id === opts.follow) : undefined;
    // colours in the assembly are paint; colours in any other file are a result somebody wants to read
    const paint = /^(assembly|a|w)$|wires/.test(name);
    for (const g of prepared) {
      const results = g.coloured && !paint;
      if (!opts.rig && isRig(g.id)) continue;
      const known = byId.get(g.id) ?? parts.find((p) => p.id === g.id);
      const part: Part = known ?? { id: g.id, name: g.id.slice(g.id.indexOf(":") + 1), kind: g.id.startsWith("wire:") ? "wire" : g.id.startsWith("module:") ? "module" : "printed", role: "fixed", index: 0, qty: 1, material: "", mass_g: 0, files: {}, transform: [], explode: lead?.explode ?? [0, 0, 0], print: {}, library_id: "", places: [], group: "", colour: "", motion: null };
      if (this.nodes.has(part.id)) this.drop(part.id);
      const stuff = stuffOf(part), mid = (g.box.min.z + g.box.max.z) / 2;
      const mesh = new THREE.Mesh(g.geometry, makeMaterial(stuff, g.coloured, this.ink, results, this.free && !g.coloured ? g.paint : undefined));
      mesh.raycast = acceleratedRaycast; mesh.matrixAutoUpdate = false; mesh.castShadow = mesh.receiveShadow = true; mesh.frustumCulled = false;
      // a wire is thinner than its own outline: copper alone reads better
      const lines = new THREE.LineSegments(part.kind === "wire" ? new THREE.BufferGeometry().setAttribute("position", new THREE.BufferAttribute(new Float32Array(0), 3)) : g.edges, results ? this.lineMat.pen : this.lineMat.solid);
      lines.matrixAutoUpdate = false; lines.frustumCulled = false; lines.renderOrder = 2;
      const outline = part.kind === "fastener" || results ? null : new THREE.Mesh(g.geometry, this.outlineMat);
      if (outline) { outline.matrixAutoUpdate = false; outline.frustumCulled = false; outline.raycast = () => {}; }
      this.joint.add(mesh, lines, ...(outline ? [outline] : []));
      const layer = this.free ? layerOfPart(part.id) : part.kind === "fastener" ? null : layerOfPart(part.id) ?? L.find((b) => b.mm != null && mid >= b.z0 - 1e-3 && mid < b.z1)?.layer ?? null;
      const near = L.filter((b) => b.mm != null).sort((a, b) => Math.abs((a.z0 + a.z1) / 2 - mid) - Math.abs((b.z0 + b.z1) / 2 - mid))[0]?.layer ?? "motor";
      this.nodes.set(part.id, { id: part.id, part, stuff, layer, mesh, lines, outline, slice: isRig(part.id) ? "load" : layer ?? near, shown: true, hull: hullOf(g.geometry), box: g.box, explode: new THREE.Vector3(...part.explode), pose: new THREE.Matrix4(), ghost: false, model: name });
    }
    // no explode vectors from the pipeline: spread the layers evenly along the axis
    const mine = [...this.nodes.values()].filter((n) => n.model === name);
    if (!opts.follow && mine.length > 1 && mine.every((n) => n.explode.lengthSq() === 0)) {
      if (this.free) { const way = spread(mine.map((n) => ({ id: n.id, box: n.box, group: n.part.group || n.slice }))); for (const n of mine) n.explode.copy(way.get(n.id) ?? n.explode); }
      else {
        const mids = mine.map((n) => (n.box.min.z + n.box.max.z) / 2), lo = Math.min(...mids), hi = Math.max(...mids), c = (lo + hi) / 2;
        mine.forEach((n, k) => n.explode.set(0, 0, (mids[k] - c) * 2.2));
      }
    }
    this.measure();
    if (this.cut != null) this.setSection(this.cut);
    for (const n of mine) { n.shown = this.wanted(n.id); show(n, n.shown); }
    this.applyLook(); this.applyGhosts(); this.place(); this.frame();
    // let the driver compile beside us: the first frame must not freeze the page
    this.held = true;
    await this.renderer.compileAsync(this.scene, this.camera).catch(() => {});
    this.held = false;
    if (this.dead) return;
    this.bench.stale.splice(0).forEach((m) => m.dispose());
    this.moved();
    const later = (globalThis as { requestIdleCallback?: (f: () => void, o: { timeout: number }) => void }).requestIdleCallback, idle = (f: () => void) => (later ? later(f, { timeout: 1500 }) : setTimeout(f, 60));
    for (const n of mine) idle(() => { if (!this.dead && !n.mesh.geometry.boundsTree) n.mesh.geometry.boundsTree = new MeshBVH(n.mesh.geometry); });
  }
  dropModel(name: string) { for (const [id, n] of this.nodes) if (n.model === name) this.drop(id); this.measure(); this.moved(); }
  private drop(id: string) {
    const n = this.nodes.get(id);
    if (!n) return;
    this.joint.remove(n.mesh, n.lines, ...(n.outline ? [n.outline] : []), ...(n.stencil ?? []));
    if (n.cap) { this.scene.remove(n.cap); n.cap.material.dispose(); }
    n.stencil?.forEach((s) => (s.material as THREE.Material).dispose());
    if (this.dead) this.bench.stale.push(n.mesh.material); else n.mesh.material.dispose();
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
    if (this.free) return this.box1.equals(this.box0) ? 0 : 1;
    const h0 = this.box0.max.z - this.box0.min.z, h1 = this.box1.max.z - this.box1.min.z, d = Math.min(this.box0.max.x - this.box0.min.x, this.box0.max.y - this.box0.min.y);
    return h1 - h0 < 1 ? 0 : Math.round(Math.max(0.25, Math.min(1, (3.9 * d - h0) / (h1 - h0))) * 100) / 100;
  }
  private motion: ((id: string) => THREE.Matrix4 | null) | null = null;
  private place() {
    const T = new THREE.Matrix4();
    for (const n of this.nodes.values()) {
      if (this.motion) { const own = this.motion(n.id); if (own) n.pose.copy(own); else n.pose.identity(); }
      else pose(n.pose, n.part.role, n.part.index, this.kin, this.motor, this.output);
      const e = n.explode, a = this.amount;
      n.mesh.matrix.multiplyMatrices(T.makeTranslation(e.x * a, e.y * a, e.z * a), n.pose);
      n.mesh.matrixWorldNeedsUpdate = true;
      n.lines.matrix.copy(n.mesh.matrix); n.lines.matrixWorldNeedsUpdate = true;
      if (n.outline) { n.outline.matrix.copy(n.mesh.matrix); n.outline.matrixWorldNeedsUpdate = true; }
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
    if (this.free) {
      // no common axis here: every part that has left has a line of its own back to its place
      const from = new THREE.Vector3(), way = new THREE.Vector3(), dash = 9 * this.u, gap = 6 * this.u, far = 26 * this.u;
      for (const n of this.nodes.values()) {
        way.copy(n.explode).multiplyScalar(this.amount); const l = way.length(); if (l < far || !n.shown) continue;
        n.box.getCenter(from); way.divideScalar(l);
        for (let t = 0; t < l; t += dash + gap) { const e = Math.min(l, t + dash); p.push(from.x + way.x * t, from.y + way.y * t, from.z + way.z * t, from.x + way.x * e, from.y + way.y * e, from.z + way.z * e); }
      }
    } else for (let z = b.min.z - 16; z < top; z += 15.2) { p.push(0, 0, z, 0, 0, Math.min(top, z + 9)); if (z + 12.7 < top) p.push(0, 0, z + 11.5, 0, 0, z + 12.7); }
    this.axis.geometry.dispose();
    this.axis.geometry = new THREE.BufferGeometry().setAttribute("position", new THREE.Float32BufferAttribute(p, 3));
    this.axis.visible = this.amount > 0.03;
  }
  /** Parts that move in their own way, for instance a robot's (data/robot/motion.ts): `f` gives the movement of a part against the model as drawn, null leaves it.
   *  Call it again, or `moved()`, whenever the movement has changed. */
  setMotion(f: ((id: string) => THREE.Matrix4 | null) | null) { this.motion = f; this.moved(); }
  moved() { this.place(); this.run(0); }

  // ---------------------------------------------------------------- looks
  setTint(f: (id: string) => Tint) { this.tints = f; this.applyTints(); }
  private applyTints() {
    const k = this.look; if (!k) return;
    for (const n of this.nodes.values()) {
      tint(n.mesh.material, this.tints(n.id), k);
      const u = n.mesh.material.userData.ink;
      if (n.cap) { n.cap.material.uniforms.uState.value.copy(u.uState.value); n.cap.material.uniforms.uSay.value = u.uSay.value; }
    }
    this.invalidate();
  }
  /** The skin's ink, for this theme. `quiet` prints smooth tones instead of dots. */
  setLook(k: InkLook, theme: string, quiet = false) { this.look = k; this.lit = theme; this.quiet = quiet; this.applyLook(); }
  private applyLook() {
    const k = this.look; if (!k) return;
    setInk(this.ink, k, this.quiet); this.ink.uPx.value = this.ratio;
    this.lineU.uColor.value.copy(inkColor(k.toner)); this.lineU.uLine.value = k.line * this.ratio;
    this.lineMat.solid.color.set(k.toner); this.lineMat.solid.opacity = this.quiet ? 0.55 : 0.85;
    // a ghost is a drawing on the page, not a cut-out: it takes the colour of the writing around it
    const pen = new THREE.Color(getComputedStyle(this.canvas).getPropertyValue("--ink").trim() || k.toner);
    this.lineMat.pen.color.copy(pen); this.lineMat.pen.opacity = 0.9;
    this.lineMat.ghost.color.copy(this.paper ? new THREE.Color(k.toner) : pen); this.lineMat.ghost.opacity = 0.34;
    this.lineMat.faint.color.copy(this.lineMat.ghost.color); this.lineMat.faint.opacity = 0.07;
    this.axis.material.color.copy(pen); this.axis.material.opacity = 0.7;
    this.shadeMat.uniforms.uColor.value.copy(inkColor(k.edge.shade.slice(0, 7))); this.shadeMat.uniforms.uAlpha.value = k.edge.shade.length > 7 ? parseInt(k.edge.shade.slice(7, 9), 16) / 255 : 1;
    this.rimMat.uniforms.uColor.value.copy(inkColor(k.edge.rim ?? k.paper)); this.sheetMat.uniforms.uColor.value.copy(inkColor(k.paper));
    for (const n of this.nodes.values()) if (n.cap) { n.cap.material.uniforms.uBase.value.copy(inkColor(k.paper)); n.cap.material.uniforms.uInk.value.copy(inkColor(k.toner)); }
    this.applyTints();
  }
  /** Lay the parts on cut paper with a hard shadow. */
  setCut(on: boolean) { this.paper = on; this.applyLook(); }
  /** The arm may leave the picture: the camera looks at the joint alone. */
  cropArm(on: boolean) { this.crop = on; this.measure(); this.frame(); }
  private crop = false;
  /** An open design: any size, any shape, its own colours, parts that leave in any direction. `u` is how big it is against the joint this stage was drawn for. */
  private free = false; private u = 1; private middle = new THREE.Vector3();
  /** half the width of the model across the cut, in mm: how far the cutting plane can travel */
  get reach() { const s = this.box0.getSize(new THREE.Vector3()); return Math.max(1e-3, (Math.abs(Math.cos(this.cutDir)) * s.x + Math.abs(Math.sin(this.cutDir)) * s.y) / 2); }
  /** Where moving parts get to, so that none leaves the picture: a movement for every part at a handful of positions. */
  setSweep(poses: ((id: string) => THREE.Matrix4 | null)[] | null) { this.sweep = poses ?? []; this.measure(); this.frame(); }
  private sweep: ((id: string) => THREE.Matrix4 | null)[] = [];
  /** The slices, while they are in force: a model that has not come apart far enough yet is still in one piece. */
  private get sliced(): Slices | null { return this.slices && this.amount >= (this.slices.from ?? 0) ? this.slices : null; }
  /** 0 when the scissors have just gone through, 1 when the slices lie as crooked as they should. */
  private get loose() { const f = this.slices?.from; return f ? Math.min(1, Math.max(0, (this.amount - f) / 0.12)) : 1; }
  /** Cut the joint into one crooked slice per layer. null puts it back together. */
  setSlices(s: Slices | null) { this.slices = s; if (s) this.paper = true; this.measure(); this.applyLook(); this.moved(); this.frame(); }
  /** X-ray: the printed housing goes to outlines so you can see inside. */
  setXray(on: boolean) { this.ghosts = on; this.applyGhosts(); }
  /** Only these stay solid; everything else becomes an outline. null shows everything. */
  setFocus(ids: Iterable<string> | null) { this.focus = ids ? new Set(ids) : null; this.applyGhosts(); }
  /** Pull one slice out sideways, like a drawer. Only on the sliced joint. */
  pull(layer: LayerId | null) { this.drawer = layer; if (this.slices) this.run(0.4); }
  /** The slices fall into place one after the other, or one slice is thrown out and a new one slams in. */
  land(layers: LayerId[], from: "top" | "side" = "top", gap = 55) { if (!this.slices) return; const t = performance.now(); layers.forEach((l, i) => this.falls.set(l, { t0: t + i * gap, side: from === "side" })); this.run(1.2); }
  /** what the last caller wanted to see: parts of a model that arrives later obey it too */
  private wanted: (id: string) => boolean = () => true;
  private drawer: LayerId | null = null; private pulled = new Map<LayerId, number>(); private falls = new Map<LayerId, { t0: number; side: boolean }>();
  /** Offsets of a slice right now: the drawer glides, a falling slice lands with a small overshoot. */
  private slide(q: Slip): [number, number, number] {
    let x = 26 * (this.pulled.get(q.layer) ?? 0), y = 0, turn = 0;
    const f = this.falls.get(q.layer);
    if (f) {
      const t = (performance.now() - f.t0) / 330;
      if (t >= 1) this.falls.delete(q.layer);
      else { const u = Math.max(0, t), k = Math.pow(1 - u, 3) * (1 - 1.6 * u); if (f.side) { x += k * this.w * 0.9; turn = k * 0.35; } else { y = -k * this.h * 1.1; turn = k * 0.12; } }
      this.dirty = true;
    }
    return [x, y, turn];
  }
  setVisible(f: (id: string) => boolean) { this.wanted = f; for (const n of this.nodes.values()) { n.shown = f(n.id); show(n, n.shown); } this.renderer.shadowMap.needsUpdate = true; this.invalidate(); }
  private applyGhosts() {
    for (const n of this.nodes.values()) {
      const g = (this.ghosts && (this.free ? this.shells.has(n.id) : n.part.kind === "printed" && n.part.role === "fixed" && n.stuff !== "carrier")) || (this.focus != null && !this.focus.has(n.id));
      n.ghost = g;
      const m = n.mesh.material;
      if (m.transparent !== g) { m.transparent = g; m.needsUpdate = true; }
      if (n.outline) n.outline.visible = n.shown && !g && this.cut == null;
      m.opacity = g ? 0.045 : 1; m.depthWrite = !g; m.side = g ? THREE.FrontSide : THREE.DoubleSide; n.mesh.castShadow = !g; n.mesh.renderOrder = g ? 3 : 0;
      // the outer shell keeps its outline, everything busy inside steps further back
      n.lines.material = !g ? (m.userData.measured ? this.lineMat.pen : this.lineMat.solid) : n.stuff === "housing" || n.stuff === "carrier" ? this.lineMat.ghost : this.lineMat.faint;
      if (n.cap) { const on = this.cut != null && !g; n.cap.visible = on; n.stencil!.forEach((s) => (s.visible = on)); }
    }
    this.renderer.shadowMap.needsUpdate = true;
    this.invalidate();
  }
  get theme() { return this.lit; }

  /** Cut the joint with a plane through (or beside) its axis. mm = 0 cuts through the middle, null closes it again. */
  setSection(mm: number | null, direction = this.cutDir) {
    this.cut = mm; this.cutDir = direction;
    const on = mm != null, n = new THREE.Vector3(Math.cos(direction), Math.sin(direction), 0);
    // the joint is cut beside its axis, anything else beside its middle
    const mx = this.free ? this.middle.x : 0, my = this.free ? this.middle.y : 0, mz = this.free ? this.middle.z : 50, S = 400 * this.u, away = (mm ?? 0) + n.x * mx + n.y * my;
    this.plane.set(n.clone().negate(), away);
    const planes = on ? [this.plane] : [];
    this.lineMat.solid.clippingPlanes = this.lineMat.pen.clippingPlanes = this.lineMat.ghost.clippingPlanes = this.lineMat.faint.clippingPlanes = planes;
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
        p.cap = new THREE.Mesh(g, makeCap(p.stuff, this.plane, this.free ? i % 2 === 1 : p.part.index % 2 === 1, i, this.u));
        if (this.look) { p.cap.material.uniforms.uBase.value.copy(inkColor(this.look.paper)); p.cap.material.uniforms.uInk.value.copy(inkColor(this.look.toner)); p.cap.material.uniforms.uState.value.copy(p.mesh.material.userData.ink.uState.value); p.cap.material.uniforms.uSay.value = p.mesh.material.userData.ink.uSay.value; }
        p.cap.renderOrder = order + 0.5; p.cap.frustumCulled = false; p.cap.raycast = () => {};
        this.scene.add(p.cap);
      }
      i++;
      if (p.cap && on) {
        // a quad in the cutting plane, wide enough for anything
        const u = [-Math.sin(direction), Math.cos(direction)], pos = p.cap.geometry.getAttribute("position") as THREE.BufferAttribute, uv = p.cap.geometry.getAttribute("uv") as THREE.BufferAttribute;
        [[-S, -S], [S, -S], [S, S], [-S, S]].forEach(([a, z], k) => { pos.setXYZ(k, mx + n.x * mm + u[0] * a, my + n.y * mm + u[1] * a, z + mz); uv.setXY(k, a, z); });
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
      const g = new THREE.Group(), mat = makeMaterial("output", false, this.ink), steel = makeMaterial("steel", false, this.ink);
      if (this.look) { tint(mat, "none", this.look); tint(steel, "none", this.look); }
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
  setPadding(top: number, bottom: number, right = 0) { this.fitPad = { top, bottom }; this.aside = right; this.frame(); }
  private aside = 0;
  /** from the middle of the box to the middle of the outline as it is seen now (free models) */
  private lean = new THREE.Vector3();
  zoomBy(f: number) { this.zoom = Math.max(0.12, Math.min(3, this.zoom / f)); this.frame(); }
  /** Go close: a ball of this radius (mm) around a point fills the free space, seen from a direction (default: where the camera is now). Dragging, zooming and resizing go on from there. null: the whole joint again. */
  closeUp(at: readonly [number, number, number] | null, radius = 0, from?: readonly [number, number, number]) {
    if (!at) { this.home = null; return this.resetView(); }
    if (from) this.home = () => this.closeUp(at, radius, from);
    if (from) { this.camera.position.copy(this.controls.target).add(new THREE.Vector3(...from).normalize().multiplyScalar(600)); this.frame(); }
    const t = Math.tan((this.camera.fov * Math.PI) / 360), free = 1 - this.fitPad.top - this.fitPad.bottom;
    this.zoom = radius / (t * Math.min(free, this.w / this.h)) / this.need;
    this.pan.set(...at).sub(this.bounds().getCenter(new THREE.Vector3())).sub(this.lean);
    this.frame();
  }
  private home: (() => void) | null = null;
  /** Back to the last close-up somebody asked for, or to the whole joint. */
  resetView() { if (this.home) return this.home(); this.zoom = 1; this.pan.set(0, 0, 0); this.aim("drawing"); this.frame(); }
  /** Let the plain mouse wheel zoom (for a stage that fills its view). Ctrl + wheel and pinch always zoom. */
  enableWheel(on: boolean) { this.wheel = on; this.canvas.style.touchAction = on ? "none" : "pan-y"; }
  private measure() {
    this.box0.makeEmpty(); this.box1.makeEmpty();
    for (const n of this.nodes.values()) {
      if (this.crop && n.slice === "load") continue;
      const r = Math.max(Math.abs(n.box.min.x), n.box.max.x, Math.abs(n.box.min.y), n.box.max.y), b = this.free ? this.swept(n) : n.part.role === "fixed" ? n.box.clone() : new THREE.Box3(new THREE.Vector3(-r, -r, n.box.min.z), new THREE.Vector3(r, r, n.box.max.z));
      this.box0.union(b); this.box1.union(b.clone().translate(n.explode));
    }
    this.axisAt = -1;
    if (this.box0.isEmpty()) { this.box0.set(new THREE.Vector3(-45, -45, 0), new THREE.Vector3(45, 45, 96)); this.box1.copy(this.box0); }
    const s = this.box0.getSize(new THREE.Vector3()), u = this.free ? Math.max(s.x, s.y, s.z, 1e-3) / 125 : 1;
    this.box0.getCenter(this.middle);
    if (this.free) {
      // a shell is a part you make that has something else inside its outline
      const all = [...this.nodes.values()], c = all.map((n) => n.box.getCenter(new THREE.Vector3())), own = (n: PartNode) => ["printed", "cut", "made"].includes(n.part.kind);
      this.shells = new Set(all.filter((n, i) => own(n) && all.some((m, j) => i !== j && n.box.containsPoint(c[j]) && !m.box.containsBox(n.box))).map((n) => n.id));
    }
    if (u === this.u) return;
    this.u = u; this.key.shadow.normalBias = 0.35 * u;
    if (this.controls) { this.controls.minDistance = 40 * u; this.controls.maxDistance = 5000 * u; }
  }
  /** made parts that hide others: these turn to outlines when somebody wants to look through */
  shells = new Set<string>();
  private swept(n: PartNode): THREE.Box3 {
    const b = n.box.clone();
    for (const f of this.sweep) { const m = f(n.id); if (m) b.union(n.box.clone().applyMatrix4(m)); }
    return b;
  }
  /** Bounding box of what is on screen now. */
  bounds(): THREE.Box3 {
    const a = this.amount;
    const b = new THREE.Box3(this.box0.min.clone().lerp(this.box1.min, a), this.box0.max.clone().lerp(this.box1.max, a));
    if (this.load && !this.crop) { const r = this.load.children.reduce((m, c) => Math.max(m, c.position.x + 24), 0); b.expandByPoint(new THREE.Vector3(r, r, b.max.z + 34)).expandByPoint(new THREE.Vector3(-r, -r, 0)); }
    return b;
  }
  /** Fit the camera to the joint, keeping the direction and the zoom the person chose. */
  frame() {
    const b = this.bounds(), c = b.getCenter(new THREE.Vector3());
    const dir = this.camera.position.clone().sub(this.controls?.target ?? this.centre).normalize();
    const right = new THREE.Vector3().crossVectors(dir, this.camera.up).normalize().negate(), up = new THREE.Vector3().crossVectors(dir, right).normalize();
    const t = Math.tan((this.camera.fov * Math.PI) / 360), asp = this.w / this.h, free = 1 - this.fitPad.top - this.fitPad.bottom;
    let need = 0; const p = new THREE.Vector3(), a = this.amount;
    // pushed to one side, the picture has only what is left there: a joint is tall and never needs it, a table does
    const wide = t * asp * 0.95 * (this.free ? 1 - 2 * Math.min(0.4, Math.abs(this.aside)) : 1);
    const take = () => { need = Math.max(need, Math.abs(p.dot(up)) / (t * free) + p.dot(dir), Math.abs(p.dot(right)) / wide + p.dot(dir)); };
    // anything may have any outline: its parts say how much room they need, and its outline goes in the middle. The box is only for what moves out of its place
    if (this.free && this.nodes.size) {
      const at: THREE.Vector3[] = [];
      for (const n of this.nodes.values()) {
        if (!n.shown) continue;
        if (this.sweep.length && this.sweep[0](n.id)) { const q = this.swept(n); for (let i = 0; i < 8; i++) at.push(new THREE.Vector3(i & 1 ? q.max.x : q.min.x, i & 2 ? q.max.y : q.min.y, i & 4 ? q.max.z : q.min.z).addScaledVector(n.explode, a).sub(c)); }
        for (let i = 0; i < n.hull.length; i += 3) at.push(new THREE.Vector3(n.hull[i], n.hull[i + 1], n.hull[i + 2]).addScaledVector(n.explode, a).sub(c));
      }
      const mid = (v: THREE.Vector3) => { let lo = Infinity, hi = -Infinity; for (const q of at) { const x = q.dot(v); lo = Math.min(lo, x); hi = Math.max(hi, x); } return hi > lo ? (lo + hi) / 2 : 0; };
      this.lean.copy(right).multiplyScalar(mid(right)).addScaledVector(up, mid(up)); c.add(this.lean);
      for (const q of at) { p.copy(q).sub(this.lean); take(); }
    } else for (let i = 0; i < 8; i++) {
      p.set(i & 1 ? b.max.x : b.min.x, i & 2 ? b.max.y : b.min.y, i & 4 ? b.max.z : b.min.z).sub(c);
      // corners of a round thing do not exist: pull them in to the circle
      p.x *= 0.78; p.y *= 0.78;
      take();
    }
    const dist = need * this.zoom;
    this.need = need;
    // shift so the joint sits in the middle of the free space
    this.base.copy(c).addScaledVector(up, (this.fitPad.top - this.fitPad.bottom) * dist * t);
    if (this.aside) this.base.addScaledVector(right, -this.aside * 2 * dist * t * asp);
    this.centre.copy(this.base).add(this.pan);
    this.camera.position.copy(this.centre).addScaledVector(dir, dist);
    const u = this.u, deep = this.free ? b.getSize(p).length() * 0.62 : 0;
    // tight around the model, or a big one flickers: depth is shared out between near and far
    this.camera.near = this.free ? Math.max(dist * 0.004, dist - deep - 60 * u) : Math.max(5, dist - 700); this.camera.far = this.free ? dist + deep + 90 * u : dist + 900;
    this.camera.updateProjectionMatrix();
    this.controls?.target.copy(this.centre);
    this.camera.lookAt(this.centre);
    const k = this.key, s = this.free ? deep * 0.86 + 6 * u : Math.max(b.max.z - b.min.z, 120) * 0.62 + 40, lamp = this.free ? deep + 300 * u : 700;
    k.target.position.copy(c); k.position.copy(c).addScaledVector(LAMP, lamp); if (dir.z < -0.05) k.position.z = 2 * c.z - k.position.z; // looking up from below: the lamp comes along
    Object.assign(k.shadow.camera, { left: -s, right: s, top: s, bottom: -s, near: this.free ? 100 * u : 100, far: this.free ? lamp * 2 + 100 * u : 1400 }); k.shadow.camera.updateProjectionMatrix();
    this.renderer.shadowMap.needsUpdate = true;
    this.run(0);
  }
  /** Fixed sharpness, for pictures. On screen the scene picks its own. */
  setRatio(r: number) { this.ratio = r; this.renderer.setPixelRatio(r); this.ink.uPx.value = r; }
  resize(w: number, h: number) {
    if (!w || !h || (w === this.w && h === this.h)) return;
    this.w = w; this.h = h;
    this.renderer.setSize(w, h, false);
    this.lineU.uView.value.set(w * this.ratio, h * this.ratio);
    this.camera.aspect = w / h;
    this.frame();
    this.draw();
  }

  // ---------------------------------------------------------------- pointing
  private ray = new THREE.Raycaster();
  /** What is under this pixel (canvas coordinates)? Ghosts and the cut-away half do not count. */
  pick(x: number, y: number): Pick | null {
    // on the sliced joint the nearest piece of paper is asked first, in its own crooked coordinates
    if (this.sliced) { for (const q of [...this.slips].reverse()) { const p = unturn(q, x, y), hit = this.cast(p[0], p[1], q.nodes); if (hit) return hit; } return null; }
    return this.cast(x, y, [...this.nodes.values()]);
  }
  private cast(x: number, y: number, among: PartNode[]): Pick | null {
    this.ray.setFromCamera(new THREE.Vector2((x / this.w) * 2 - 1, 1 - (y / this.h) * 2), this.camera);
    const list = among.filter((n) => n.shown && !n.ghost).map((n) => n.mesh);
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
    const x = ((v.x + 1) / 2) * this.w, y = ((1 - v.y) / 2) * this.h, q = this.sliced && n ? this.slips.find((k) => k.nodes.includes(n)) : undefined, t = q ? turned(q, x, y) : [x, y];
    return { x: t[0], y: t[1], front: v.z < 1 };
  }
  /** Is a point on a part hidden behind something? */
  hidden(p: readonly [number, number, number], id: string): boolean {
    const n = this.nodes.get(id); if (!n || this.sliced) return false;
    const w = new THREE.Vector3(...p).applyMatrix4(n.mesh.matrix);
    if (this.cut != null && this.plane.distanceToPoint(w) < 0) return true;
    const d = this.camera.position.distanceTo(w);
    this.ray.set(this.camera.position, w.clone().sub(this.camera.position).normalize());
    (this.ray as unknown as { firstHitOnly: boolean }).firstHitOnly = true;
    const hit = this.ray.intersectObjects([...this.nodes.values()].filter((q) => !q.ghost).map((q) => q.mesh), false)[0];
    return !!hit && hit.distance < d - 1.5 * this.u;
  }
  /** Leftmost and rightmost silhouette points of a layer, in canvas pixels, for leader lines. */
  layerEdge(layer: LayerId, side: "left" | "right" = "left"): { x: number; y: number } | null {
    const cutout = this.layerBox(layer);
    if (cutout) return { x: side === "left" ? cutout.x0 : cutout.x1, y: (cutout.y0 + cutout.y1) / 2 };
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
  /** Where a layer's cut-out lies on the canvas, in pixels. Only while the joint lies on paper. */
  layerBox(layer: LayerId): { x0: number; y0: number; x1: number; y1: number } | null {
    const p = this.slips.filter((s) => s.layer === layer).flatMap((s) => s.poly);
    if (!p.length) return null;
    const x = p.map((q) => q[0]), y = p.map((q) => q[1]);
    return { x0: Math.min(...x), y0: Math.min(...y), x1: Math.max(...x), y1: Math.max(...y) };
  }
  /** Ids of the parts in a layer. */
  partsIn(layer: LayerId) { return [...this.nodes.values()].filter((n) => (this.slices ? n.slice : n.layer) === layer).map((n) => n.id); }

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
    let sliding = false;
    if (this.slices) for (const l of LAYERS) { const to = l.id === this.drawer ? 1 : 0, v = this.pulled.get(l.id) ?? 0; if (Math.abs(to - v) > 0.004) { this.pulled.set(l.id, v + (to - v) * (1 - Math.exp(-dt * 22))); this.dirty = sliding = true; } }
    if (this.dirty) { this.dirty = false; this.draw(); this.pace(gap); }
    this.busy = false;
    if (!this.dead && (gliding || sliding || this.falls.size || this.onTick.size || now < this.keep || this.dirty)) this.raf = requestAnimationFrame(this.loop);
  };
  /** Weak graphics chip: give up sharpness before giving up smoothness. */
  private pace(gap: number) {
    if (gap > 5 && gap < 250) this.slow = this.slow * 0.94 + (gap > 21 ? 1 : 0) * 0.06; else return;
    if (this.slow > 0.75 && this.ratio > 1) { this.ratio = Math.max(1, this.ratio - 0.35); this.renderer.setPixelRatio(this.ratio); this.renderer.setSize(this.w, this.h, false); this.ink.uPx.value = this.ratio; this.lineU.uLine.value = (this.look?.line ?? 1.5) * this.ratio; this.lineU.uView.value.set(this.w * this.ratio, this.h * this.ratio); this.slow = 0; this.dirty = true; }
  }
  draw() {
    if (this.held || this.dead) return;
    const r = this.renderer;
    this.adopt();
    this.scene.updateMatrixWorld();
    this.drawGlow();
    if (!this.paper || !this.look) { this.slips = []; r.autoClear = true; r.render(this.scene, this.camera); }
    else {
      this.slips = this.cutPaper();
      r.autoClear = false; r.clear();
      if (!this.sliced) { this.lay(this.slips); r.clearDepth(); r.render(this.scene, this.camera); }
      else {
        // one look at everything for the shadows, then slice by slice from the back
        if (r.shadowMap.needsUpdate) { r.setRenderTarget(this.speck); r.render(this.scene, this.camera); r.setRenderTarget(null); }
        const P = this.camera.projectionMatrix.clone(), all = [...this.nodes.values()], axis = this.axis.visible, load = this.load?.visible, extra = this.extras.visible;
        this.axis.visible = false; this.extras.visible = false;
        for (const q of this.slips) {
          this.lay([q]); r.clearDepth();
          const mine = new Set(q.nodes);
          for (const n of all) show(n, n.shown && mine.has(n));
          if (this.load) this.load.visible = q.loose.includes(this.load);
          this.camera.projectionMatrix.copy(P).premultiply(this.crook(q));
          r.render(this.scene, this.camera);
        }
        this.camera.projectionMatrix.copy(P); this.axis.visible = axis; this.extras.visible = extra; if (this.load) this.load.visible = load!;
        for (const n of all) { show(n, n.shown); if (n.ghost && n.outline) n.outline.visible = false; }
      }
    }
    this.drawPeek();
    for (const f of this.onDraw) f();
  }
  // ---------------------------------------------------------------- parts with a problem shine through everything in front of them
  private glow = new Map<string, number>(); private glowOn: HTMLCanvasElement[] = []; private glowScene = new THREE.Scene(); private glowInk = new Map<string, THREE.Mesh<THREE.BufferGeometry, THREE.MeshBasicMaterial>>();
  /** These parts glow through the assembled model, each with its strength from 0 to 1. The light is copied to `onto`, plain canvases above this one: softening it
   *  and letting it breathe is left to the style sheet, so the model itself is not drawn again for it. It fades as the model comes apart. */
  setGlow(parts: Map<string, number>, onto: HTMLCanvasElement[]) { this.glow = parts; this.glowOn = onto; this.invalidate(); }
  /** Where a part lies on the canvas now, in pixels, whatever stands in front of it. */
  partBox(id: string): { x0: number; y0: number; x1: number; y1: number } | null {
    const n = this.nodes.get(id); if (!n) return null;
    const b = { x0: Infinity, y0: Infinity, x1: -Infinity, y1: -Infinity };
    for (let i = 0; i < n.hull.length; i += 3) { const p = this.project([n.hull[i], n.hull[i + 1], n.hull[i + 2]], id); b.x0 = Math.min(b.x0, p.x); b.x1 = Math.max(b.x1, p.x); b.y0 = Math.min(b.y0, p.y); b.y1 = Math.max(b.y1, p.y); }
    return b;
  }
  private drawGlow() {
    if (!this.glowOn.length) return;
    const fade = this.cut != null ? 0 : Math.max(0, 1 - this.amount / 0.22), k = this.look, r = this.renderer;
    const w = Math.round(this.w / 2), h = Math.round(this.h / 2);
    for (const c of this.glowOn) if (c.width !== w || c.height !== h) { c.width = w; c.height = h; } else c.getContext("2d")!.clearRect(0, 0, w, h);
    if (!fade || !k || !this.glow.size) return;
    for (const m of this.glowInk.values()) m.visible = false;
    for (const [id, strength] of this.glow) {
      const n = this.nodes.get(id); if (!n) continue;
      let m = this.glowInk.get(id);
      if (!m || m.geometry !== n.mesh.geometry) {
        if (m) this.glowScene.remove(m); else m = undefined;
        m = new THREE.Mesh(n.mesh.geometry, new THREE.MeshBasicMaterial({ transparent: true, depthTest: false, depthWrite: false, toneMapped: false, side: THREE.DoubleSide, blending: THREE.CustomBlending, blendEquation: THREE.MaxEquation, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor }));
        m.matrixAutoUpdate = false; m.frustumCulled = false; this.glowInk.set(id, m); this.glowScene.add(m);
      }
      // stronger parts win where two lie over each other; the canvas wants its colour already multiplied by its cover
      const a = strength * fade; m.visible = true; m.matrix.copy(n.mesh.matrix); m.matrixWorldNeedsUpdate = true;
      m.material.color.setStyle(k.fail).multiplyScalar(a); m.material.opacity = a;
    }
    const auto = r.autoClear; r.autoClear = true; r.render(this.glowScene, this.camera); r.autoClear = auto;
    for (const c of this.glowOn) c.getContext("2d")!.drawImage(this.canvas, 0, 0, w, h);
  }
  // ---------------------------------------------------------------- a part nobody can see from outside
  /** Somebody talks about this part. When it sits inside the joint it is pasted on top, cut out, in its place; `peeked` says where that is. */
  setPeek(id: string | null) { if (id === this.peek) return; this.peek = id; this.lookedAt = -1e9; this.deep = false; this.invalidate(); }
  peeked: { x0: number; y0: number; x1: number; y1: number } | null = null;
  private peek: string | null = null; private deep = false; private lookedAt = -1e9;
  /** Hidden means: of a handful of points on its outside almost none can be hit from here. Asked a few times a second at most. */
  private buried(n: PartNode): boolean {
    const now = performance.now();
    if (now - this.lookedAt < 350) return this.deep;
    // without its search tree a ray is too dear for a frame: ask again in a moment
    if ([...this.nodes.values()].some((q) => q.shown && !q.mesh.geometry.boundsTree)) { setTimeout(() => this.invalidate(), 250); return this.deep; }
    this.lookedAt = now;
    let seen = 0, all = 0; const step = 3 * Math.max(1, Math.floor(n.hull.length / 3 / 22));
    for (let i = 0; i < n.hull.length; i += step) { const p = this.project([n.hull[i], n.hull[i + 1], n.hull[i + 2]], n.id); if (p.x < 0 || p.y < 0 || p.x > this.w || p.y > this.h) continue; all++; if (this.pick(p.x, p.y)?.id === n.id) seen++; }
    return (this.deep = all > 3 && seen < all * 0.12);
  }
  private drawPeek() {
    this.peeked = null;
    const n = this.peek ? this.nodes.get(this.peek) : undefined, k = this.look; if (!n || !k || !n.shown || n.ghost || n.part.kind === "wire" || !this.buried(n)) return;
    const r = this.renderer, q = this.slips.find((s) => s.nodes.includes(n)), P = this.camera.projectionMatrix.clone(), all = [...this.nodes.values()], keep = [this.axis.visible, this.extras.visible, this.load?.visible];
    const R = rng(hash(n.id)), N = k.edge.sides, dir = Array.from({ length: N }, (_, i) => { const t = ((i + (R() - 0.5) * 0.55) / N) * 2 * Math.PI; return { x: Math.cos(t), y: Math.sin(t), s: -Infinity }; });
    const e = new THREE.Matrix4().multiplyMatrices(P, this.camera.matrixWorldInverse).multiply(n.mesh.matrixWorld).elements, box = { x0: Infinity, y0: Infinity, x1: -Infinity, y1: -Infinity };
    for (let i = 0; i < n.hull.length; i += 3) {
      const [px, py, pz] = [n.hull[i], n.hull[i + 1], n.hull[i + 2]], w = e[3] * px + e[7] * py + e[11] * pz + e[15], x = (((e[0] * px + e[4] * py + e[8] * pz + e[12]) / w + 1) / 2) * this.w, y = ((1 - (e[1] * px + e[5] * py + e[9] * pz + e[13]) / w) / 2) * this.h;
      for (const d of dir) d.s = Math.max(d.s, x * d.x + y * d.y);
      const [tx, ty] = q && this.sliced ? turned(q, x, y) : [x, y]; box.x0 = Math.min(box.x0, tx); box.x1 = Math.max(box.x1, tx); box.y0 = Math.min(box.y0, ty); box.y1 = Math.max(box.y1, ty);
    }
    const poly = snip(dir.map((d) => ({ ...d, s: d.s + k.edge.pad * 0.9 })));
    r.autoClear = false;
    if (this.paper) this.lay([{ key: "peek", layer: n.slice, nodes: [n], loose: [], z: 0, poly: q && this.sliced ? poly.map(([x, y]) => turned(q, x, y)) : poly, turn: 0, cx: 0, cy: 0, dx: 0, dy: 0 }]);
    r.clearDepth();
    this.axis.visible = this.extras.visible = false; if (this.load) this.load.visible = false;
    for (const m of all) show(m, m === n);
    if (q && this.sliced) this.camera.projectionMatrix.copy(P).premultiply(this.crook(q));
    // its own light: under its housing it would lie in the dark
    r.shadowMap.needsUpdate = true; r.render(this.scene, this.camera); r.shadowMap.needsUpdate = true;
    this.camera.projectionMatrix.copy(P);
    [this.axis.visible, this.extras.visible] = keep as [boolean, boolean]; if (this.load) this.load.visible = keep[2]!;
    for (const m of all) { show(m, m.shown); if (m.ghost && m.outline) m.outline.visible = false; }
    this.peeked = box;
  }
  /** Objects that a view hangs into the scene go through the same copier. */
  private adopt() {
    this.extras.traverse((o) => {
      const m = (o as THREE.Mesh).material as THREE.MeshStandardMaterial | undefined;
      if (!m || !m.isMeshStandardMaterial || m.vertexColors || m.userData.ink || m.userData.plain) return;
      m.userData.stuff ??= "output"; m.userData.base ??= m.color.clone(); m.userData.ink = ink(m, this.ink);
      if (this.look) tint(m as unknown as PartMaterial, "none", this.look);
    });
  }
  /** Screen matrix of a crooked slice: a turn about the middle of the slice and a push, in clip space. */
  private crook(q: Slip): THREE.Matrix4 {
    const c = Math.cos(-q.turn), s = Math.sin(-q.turn), a = this.w / this.h, x = (q.cx / this.w) * 2 - 1, y = 1 - (q.cy / this.h) * 2, dx = (q.dx / this.w) * 2, dy = (-q.dy / this.h) * 2;
    return new THREE.Matrix4().set(c, -s / a, 0, x - c * x + (s / a) * y + dx, s * a, c, 0, y - s * a * x - c * y + dy, 0, 0, 1, 0, 0, 0, 0, 1);
  }
  /** Which parts share a piece of paper, in which order the pieces lie on the table, and how each was cut. */
  private cutPaper(): Slip[] {
    const k = this.look!, by = new Map<LayerId, PartNode[]>(), a = this.amount;
    // a long screw belongs to several slices at once: on the sliced joint it would stick out of all of them
    const cut = this.sliced, loose = this.loose, through = (n: PartNode) => cut != null && a < 0.2 && n.part.kind === "fastener" && n.box.max.z - n.box.min.z > 11;
    for (const n of this.nodes.values()) if (n.shown && !n.ghost && (this.free || n.part.kind !== "wire") && !through(n)) by.set(n.slice, [...(by.get(n.slice) ?? []), n]);
    const wires = this.free ? [] : [...this.nodes.values()].filter((n) => n.shown && n.part.kind === "wire");
    const out: Slip[] = [];
    if (this.free) for (const [layer, nodes] of by) for (const near of this.heaps(nodes)) out.push({ key: `${layer}${out.length}`, layer, nodes: near, loose: [], z: 0, poly: [], turn: 0, cx: 0, cy: 0, dx: 0, dy: 0 });
    else for (const [layer, nodes] of by) {
      // pulled apart, a layer falls into several pucks: wherever there is air between them, the scissors go through
      const span = nodes.map((n) => ({ n, lo: n.box.min.z + n.explode.z * a, hi: n.box.max.z + n.explode.z * a })).sort((p, q) => p.lo - q.lo);
      let top = -Infinity, cur: Slip | null = null;
      for (const p of span) {
        if (!cur || p.lo > top + 1.5) { cur = { key: `${layer}${out.length}`, layer, nodes: [], loose: [], z: p.lo, poly: [], turn: 0, cx: 0, cy: 0, dx: 0, dy: 0 }; out.push(cur); top = p.hi; }
        cur.nodes.push(p.n); top = Math.max(top, p.hi); cur.z = (cur.z + p.hi) / 2;
      }
    }
    for (const w of wires) (out.find((q) => q.layer === w.slice) ?? out[0])?.nodes.push(w);
    if (this.load) { const z = this.load.position.z, own = out.find((q) => q.layer === "load"); if (own) own.loose.push(this.load); else out.push({ key: "load0", layer: "load", nodes: [], loose: [this.load], z, poly: [], turn: 0, cx: 0, cy: 0, dx: 0, dy: 0 }); }
    const up = this.camera.position.z >= this.controls.target.z ? 1 : -1;
    out.sort((p, q) => (p.z - q.z) * up);
    const V = new THREE.Matrix4().multiplyMatrices(this.camera.projectionMatrix, this.camera.matrixWorldInverse), M = new THREE.Matrix4(), order = LAYERS.map((l) => l.id);
    for (const q of out) {
      const r = rng(hash(q.layer)), N = k.edge.sides, dir = Array.from({ length: N }, (_, i) => { const t = ((i + (r() - 0.5) * 0.55) / N) * 2 * Math.PI; return { x: Math.cos(t), y: Math.sin(t), s: -Infinity, pad: k.edge.pad * (1 + (r() - 0.5) * k.edge.rough) }; });
      let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
      const feel = (pts: Float32Array, m: THREE.Matrix4) => {
        const e = M.multiplyMatrices(V, m).elements;
        for (let i = 0; i < pts.length; i += 3) {
          const px = pts[i], py = pts[i + 1], pz = pts[i + 2], w = e[3] * px + e[7] * py + e[11] * pz + e[15];
          const x = (((e[0] * px + e[4] * py + e[8] * pz + e[12]) / w + 1) / 2) * this.w, y = ((1 - (e[1] * px + e[5] * py + e[9] * pz + e[13]) / w) / 2) * this.h;
          if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
          for (const d of dir) { const s = x * d.x + y * d.y; if (s > d.s) d.s = s; }
        }
      };
      for (const n of q.nodes) if (this.free) feel(n.hull, n.mesh.matrixWorld); else if (n.part.kind !== "wire" && (n.part.kind !== "fastener" || q.nodes.length === 1)) feel(n.hull, n.mesh.matrixWorld);
      for (const o of q.loose) o.children.forEach((c) => { const g = (c as THREE.Mesh).geometry; if ((c as THREE.Mesh).isMesh && g) feel(hullOf(g), c.matrixWorld); });
      if (cut && (cut.from || q.layer !== "load")) {
        // assembled: open a little air between the layers. Pulled apart there is plenty.
        const i = order.indexOf(q.layer), mid = 3.5, g = cut.gap * loose * Math.max(0, 1 - a * 2.5), crooked = cut.crooked * loose;
        q.turn = ((r() * 0.7 + 0.3) * (i % 2 ? -1 : 1) * crooked * Math.PI) / 180; q.dx = (i % 2 ? 1 : -1) * (0.4 + r() * 0.6) * crooked * 4; q.dy = (i - mid) * g;
      }
      if (cut) { const [x, y, t] = this.slide(q); q.dx += x; q.dy += y; q.turn += t; }
      q.cx = (x0 + x1) / 2; q.cy = (y0 + y1) / 2;
      q.poly = snip(dir.filter((d) => Number.isFinite(d.s)).map((d) => ({ x: d.x, y: d.y, s: d.s + d.pad })));
      if (cut) q.poly = q.poly.map(([x, y]) => turned(q, x, y));
    }
    return out;
  }
  /** Parts of one group that lie close together share a sheet; where there is air between them, each has its own. */
  private heaps(nodes: PartNode[]): PartNode[][] {
    const air = 5 * this.u, box = nodes.map((n) => n.box.clone().translate(this.v.copy(n.explode).multiplyScalar(this.amount)).expandByScalar(air)), heap = nodes.map((_, i) => i), root = (i: number): number => (heap[i] === i ? i : (heap[i] = root(heap[i])));
    for (let i = 0; i < nodes.length; i++) for (let j = 0; j < i; j++) if (box[i].intersectsBox(box[j])) heap[root(i)] = root(j);
    const by = new Map<number, PartNode[]>(); nodes.forEach((n, i) => by.set(root(i), [...(by.get(root(i)) ?? []), n]));
    return [...by.values()];
  }
  private lay(slips: Slip[]) {
    const k = this.look!, tri = (dx: number, dy: number, grow = 0) => {
      const v: number[] = [], X = (x: number) => ((x + dx) / this.w) * 2 - 1, Y = (y: number) => 1 - ((y + dy) / this.h) * 2;
      for (const q of slips) {
        const n = q.poly.length; if (n < 3) continue;
        const cx = q.poly.reduce((a, p) => a + p[0], 0) / n, cy = q.poly.reduce((a, p) => a + p[1], 0) / n, P = grow ? q.poly.map(([x, y]) => { const l = Math.hypot(x - cx, y - cy) || 1; return [x + ((x - cx) / l) * grow, y + ((y - cy) / l) * grow]; }) : q.poly;
        for (let i = 0; i < n; i++) { const a = P[i], b = P[(i + 1) % n]; v.push(X(cx), Y(cy), 0, X(a[0]), Y(a[1]), 0, X(b[0]), Y(b[1]), 0); }
      }
      return new THREE.BufferGeometry().setAttribute("position", new THREE.Float32BufferAttribute(v, 3));
    };
    const [sx, sy] = k.edge.shadow, rim = !!k.edge.rim;
    for (const [i, g] of [tri(sx, sy, rim ? 1.5 : 0), rim ? tri(0, 0, 1.5) : null, tri(0, 0)].entries()) { this.sheets[i].visible = !!g; if (g) { this.sheets[i].geometry.dispose(); this.sheets[i].geometry = g; } }
    this.renderer.render(this.table, this.flat);
  }
  /** One layer alone, cut out, as a picture. The caller owns a scene that is not on screen. */
  async portrait(layer: LayerId, view: [number, number, number], w: number, h: number): Promise<Blob | null> {
    let own = [...this.nodes.values()].filter((n) => n.slice === layer && (this.free || n.part.kind !== "fastener") && !/^part:bench_stand/.test(n.id));
    // Build is about all of them: every part of an open design, laid out
    if (this.free) { const all = layer === "cap"; if (all) own = [...this.nodes.values()]; this.amount = this.target = all ? 1 : 0; this.place(); }
    const mine = new Set(own.map((n) => n.id));
    if (!mine.size && layer !== "load") return null;
    this.setVisible((id) => mine.has(id));
    if (this.load) this.load.visible = layer === "load";
    const b = new THREE.Box3();
    for (const n of this.nodes.values()) if (mine.has(n.id)) b.union(n.box.clone().applyMatrix4(n.mesh.matrix));
    if (b.isEmpty() && this.load) b.setFromObject(this.load);
    this.bounds = () => b.clone();
    this.w = 0; this.controls.target.copy(b.getCenter(new THREE.Vector3())); this.camera.position.copy(this.controls.target).add(new THREE.Vector3(...view).normalize().multiplyScalar(600));
    this.resize(w, h); this.held = false; this.draw();
    return new Promise((ok) => this.canvas.toBlob(ok, "image/webp", 0.92));
  }
  /** Numbers for a performance readout. */
  get info() { const i = this.renderer.info.render; return { calls: i.calls, triangles: i.triangles, ratio: this.ratio }; }

  dispose() {
    this.dead = true; onScreen.delete(this);
    cancelAnimationFrame(this.raf);
    this.controls.dispose(); this.listen.abort();
    for (const id of [...this.nodes.keys()]) this.drop(id);
    this.extras.traverse((o) => { const m = o as THREE.Mesh; m.geometry?.dispose(); for (const x of m.material ? [m.material].flat() : []) x.dispose(); });
    this.bench.stale.push(this.outlineMat, ...Object.values(this.lineMat)); this.speck.dispose(); this.axis.geometry.dispose(); this.axis.material.dispose(); this.key.dispose();
    this.load?.traverse((o) => { (o as THREE.Mesh).geometry?.dispose(); });
    for (const m of this.glowInk.values()) this.bench.stale.push(m.material);
    for (const m of this.sheets) { m.geometry.dispose(); this.bench.stale.push(m.material as THREE.Material); }
    this.scene.environment = null; this.canvas.remove(); this.canvas.style.cssText = "";
    putBench(this.bench);
  }
}

const show = (n: PartNode, on: boolean) => { n.mesh.visible = n.lines.visible = on; if (n.outline) n.outline.visible = on && !n.ghost && !n.cap?.visible; n.stencil?.forEach((m) => { m.visible = on && !!n.cap?.visible; }); };
function turned(q: Slip, x: number, y: number): [number, number] { const c = Math.cos(q.turn), s = Math.sin(q.turn), a = x - q.cx, b = y - q.cy; return [q.cx + a * c - b * s + q.dx, q.cy + a * s + b * c + q.dy]; }
function unturn(q: Slip, x: number, y: number): [number, number] { const c = Math.cos(-q.turn), s = Math.sin(-q.turn), a = x - q.dx - q.cx, b = y - q.dy - q.cy; return [q.cx + a * c - b * s, q.cy + a * s + b * c]; }
/** Straight snips all the way round: the corners where neighbouring cuts meet. Cuts that miss the paper are dropped. */
function snip(lines: { x: number; y: number; s: number }[]): [number, number][] {
  const L = [...lines];
  const meet = (a: (typeof L)[0], b: (typeof L)[0]): [number, number] => { const d = a.x * b.y - a.y * b.x || 1e-9; return [(a.s * b.y - b.s * a.y) / d, (a.x * b.s - b.x * a.s) / d]; };
  for (let i = 0, safe = 0; i < L.length && L.length > 4 && safe < 200; safe++) {
    const a = L[(i + L.length - 1) % L.length], b = L[i], c = L[(i + 1) % L.length], p = meet(a, b), q = meet(b, c);
    if ((q[0] - p[0]) * -b.y + (q[1] - p[1]) * b.x < 0) { L.splice(i, 1); i = Math.max(0, i - 1); } else i++;
  }
  return L.map((b, i) => meet(b, L[(i + 1) % L.length]));
}
