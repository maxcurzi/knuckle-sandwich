/** What things are made of: printed plastic with its layer lines, steel, copper, magnets, circuit board. Plus the light they sit in. */
import * as THREE from "three";
import type { Part } from "../data/types";

export type Stuff = "housing" | "gear" | "output" | "carrier" | "steel" | "darksteel" | "copper" | "magnet" | "board" | "other";
interface Look { color: string; rough: number; metal: number; plastic?: boolean; /** hatch on the section face: angle in degrees and spacing in mm */ hatch: [number, number] }
/** The joint is painted like the machine around it: green enamel housing, ivory gears, graphite where it carries load. */
export const LOOK: Record<Stuff, Look> = {
  housing: { color: "#8fa37d", rough: 0.62, metal: 0, plastic: true, hatch: [45, 2.6] },
  gear: { color: "#e6dcc0", rough: 0.55, metal: 0, plastic: true, hatch: [-45, 1.8] },
  output: { color: "#3a4039", rough: 0.58, metal: 0, plastic: true, hatch: [45, 1.8] },
  carrier: { color: "#c9cfbf", rough: 0.6, metal: 0, plastic: true, hatch: [-45, 1.2] },
  steel: { color: "#c3c8c6", rough: 0.28, metal: 1, hatch: [45, 1.1] },
  darksteel: { color: "#747c7f", rough: 0.36, metal: 1, hatch: [-45, 1.1] },
  copper: { color: "#cf7a45", rough: 0.32, metal: 1, hatch: [45, 0.8] },
  magnet: { color: "#a4a8ae", rough: 0.22, metal: 1, hatch: [-45, 0.8] },
  board: { color: "#1f4a52", rough: 0.5, metal: 0, hatch: [90, 0.9] },
  other: { color: "#9aa094", rough: 0.6, metal: 0, hatch: [45, 2] },
};
export function stuffOf(p: Pick<Part, "id" | "kind" | "role" | "material">): Stuff {
  const s = `${p.id} ${p.material}`.toLowerCase();
  if (p.kind === "wire" || /copper|winding|wire:/.test(s)) return "copper";
  if (/magnet|neodym|ndfeb/.test(s)) return "magnet";
  if (p.kind === "module" || /fr4|pcb/.test(s)) return "board";
  if (p.kind === "fastener" || /steel_dark|bell|rotor/.test(s)) return "darksteel";
  if (/bearing|steel|dowel|pin_/.test(s) && p.kind !== "printed") return "steel";
  if (p.kind === "bought") return "steel";
  if (/carrier/.test(p.id) && p.role === "fixed") return "carrier";
  if (p.role === "planet" || p.role === "disc" || p.role === "encoder_gear" || /:(sun|ring|sensor_gear|eccentric)/.test(p.id)) return "gear";
  if (p.role === "output") return "output";
  return p.kind === "printed" ? "housing" : "other";
}

const PINK = new THREE.Color("#ff8fb3");
export interface PartMaterial extends THREE.MeshStandardMaterial { userData: { base: THREE.Color; stuff: Stuff } }
export function makeMaterial(stuff: Stuff, vertexColors: boolean): PartMaterial {
  const k = LOOK[stuff], base = new THREE.Color(vertexColors ? "#ffffff" : k.color);
  const m = new THREE.MeshStandardMaterial({ color: base, roughness: vertexColors ? 0.75 : k.rough, metalness: vertexColors ? 0 : k.metal, vertexColors, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1, envMapIntensity: k.metal ? 1.15 : 0.9 }) as unknown as PartMaterial;
  m.userData = { base, stuff };
  if (k.plastic && !vertexColors) {
    // 0.2 mm layer lines: only where a pixel is small enough to show them, so nothing shimmers from afar
    m.onBeforeCompile = (s) => {
      s.vertexShader = s.vertexShader.replace("#include <common>", "#include <common>\nvarying float vLayer; varying float vWall;").replace("#include <begin_vertex>", "#include <begin_vertex>\nvLayer = position.z; vWall = 1.0 - abs(normal.z);");
      s.fragmentShader = s.fragmentShader.replace("#include <common>", "#include <common>\nvarying float vLayer; varying float vWall;").replace("#include <normal_fragment_maps>", `#include <normal_fragment_maps>
        { float px = fwidth(vLayer) / 0.2; float a = 0.09 * vWall * (1.0 - smoothstep(0.12, 0.45, px));
          normal = normalize(normal + a * sin(vLayer * 31.4159) * (viewMatrix * vec4(0.0, 0.0, 1.0, 0.0)).xyz); }`);
    };
    m.customProgramCacheKey = () => "ks-plastic";
  }
  return m;
}
export type Tint = "none" | "hover" | "selected" | "affected";
export function tint(m: PartMaterial, t: Tint) {
  m.color.copy(m.userData.base);
  if (t === "none") { m.emissive.setRGB(0, 0, 0); return; }
  const k = t === "selected" ? 0.94 : t === "affected" ? 0.55 : 0.42;
  m.color.lerp(PINK, k);
  m.emissive.copy(PINK).multiplyScalar(t === "selected" ? 0.16 : 0.05);
}

/** The cut face, drawn the way a draughtsman would: the part's colour with ink hatching at the angle its material gets. */
export function makeCap(stuff: Stuff, plane: THREE.Plane, flip: boolean, order: number): THREE.ShaderMaterial {
  const k = LOOK[stuff], a = ((flip ? -k.hatch[0] : k.hatch[0]) * Math.PI) / 180;
  return new THREE.ShaderMaterial({
    uniforms: { uBase: { value: new THREE.Color(k.color) }, uInk: { value: new THREE.Color("#141a15") }, uDir: { value: new THREE.Vector2(Math.cos(a), Math.sin(a)) }, uStep: { value: k.hatch[1] }, uPink: { value: 0 } },
    vertexShader: "varying vec2 vP; void main() { vP = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }",
    fragmentShader: `uniform vec3 uBase, uInk; uniform vec2 uDir; uniform float uStep, uPink; varying vec2 vP;
      void main() {
        float d = dot(vP, uDir) / uStep, w = fwidth(d), f = abs(fract(d) - 0.5);
        float line = 1.0 - smoothstep(0.10 - w, 0.10 + w, f);
        line = mix(line, 0.2, smoothstep(0.35, 0.9, w));
        vec3 c = mix(mix(uBase, vec3(1.0), 0.25), vec3(1.0, 0.45, 0.62), uPink);
        gl_FragColor = vec4(mix(c, uInk, line * 0.85), 1.0);
        #include <colorspace_fragment>
      }`,
    side: THREE.DoubleSide, stencilWrite: true, stencilRef: 0, stencilFunc: THREE.NotEqualStencilFunc,
    stencilFail: THREE.ZeroStencilOp, stencilZFail: THREE.ZeroStencilOp, stencilZPass: THREE.ZeroStencilOp,
    // all caps lie in the same plane: later parts win by a hair, so overlaps show instead of flickering
    polygonOffset: true, polygonOffsetFactor: 0, polygonOffsetUnits: -order, clippingPlanes: [], userData: { plane },
  });
}
export function makeStencil(side: THREE.Side, planes: THREE.Plane[]): THREE.MeshBasicMaterial {
  const op = side === THREE.BackSide ? THREE.IncrementWrapStencilOp : THREE.DecrementWrapStencilOp;
  return new THREE.MeshBasicMaterial({ side, clippingPlanes: planes, colorWrite: false, depthWrite: false, depthTest: false, stencilWrite: true, stencilFunc: THREE.AlwaysStencilFunc, stencilFail: op, stencilZFail: op, stencilZPass: op });
}

/** A photographer's table: one big soft window above, two strips at the sides, a dim floor. Baked once into a small environment map. */
export function studioLight(renderer: THREE.WebGLRenderer): THREE.Texture {
  const s = new THREE.Scene();
  s.background = new THREE.Color(0.17, 0.19, 0.18);
  const panel = (w: number, h: number, x: number, y: number, z: number, power: number, tone = "#ffffff") => {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ color: new THREE.Color(tone).multiplyScalar(power), side: THREE.DoubleSide }));
    m.position.set(x, y, z); m.lookAt(0, 0, 0); s.add(m);
  };
  panel(9, 9, 2, -3, 9, 5.5);
  panel(3, 10, -9, -5, 2, 6.5, "#fff4e4");
  panel(1.6, 10, 9, 2, 1, 6, "#e6f0ff");
  panel(5, 1.8, 3, -10, 3.5, 2.6);
  // behind the joint: flat tops of steel parts mirror this one, without it they go black
  panel(12, 7, -1, 10, 6, 2.6);
  panel(16, 16, 0, 0, -9, 0.16);
  const gen = new THREE.PMREMGenerator(renderer);
  const t = gen.fromScene(s, 0.035).texture;
  gen.dispose();
  s.traverse((o) => { if (o instanceof THREE.Mesh) { o.geometry.dispose(); (o.material as THREE.Material).dispose(); } });
  return t;
}
