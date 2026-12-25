/** What things are made of: printed plastic with its layer lines, steel, copper, magnets, circuit board. Plus the light they sit in. */
import * as THREE from "three";
import { KIND } from "../data/layers";
import type { Part } from "../data/types";
import type { InkLook } from "../skins/types";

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
  const own = KIND.stuff?.find(([r]) => r.test(p.id)); if (own) return own[1];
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

/** The photocopier. One set of uniforms per scene, shared by all its materials, so a new skin or theme is a handful of numbers and no recompiling. */
export interface InkUniforms { uInk: { value: number }; uDots: { value: number }; uPx: { value: number }; uPitch: { value: number }; uDir: { value: THREE.Vector2 }; uTone: { value: THREE.Vector2 }; uGrain: { value: number }; uPaper: { value: THREE.Color }; uToner: { value: THREE.Color } }
const raw = (c: string) => new THREE.Color().setStyle(c, THREE.LinearSRGBColorSpace); // display values: the ink is mixed after tone mapping
export const makeInk = (): InkUniforms => ({ uInk: { value: 1 }, uDots: { value: 1 }, uPx: { value: 1 }, uPitch: { value: 4 }, uDir: { value: new THREE.Vector2(1, 0) }, uTone: { value: new THREE.Vector2(0.15, 0.8) }, uGrain: { value: 0 }, uPaper: { value: raw("#fff") }, uToner: { value: raw("#000") } });
export function setInk(u: InkUniforms, k: InkLook, quiet: boolean) {
  const a = (k.angle * Math.PI) / 180;
  u.uDots.value = quiet ? 0 : 1; u.uPitch.value = k.pitch; u.uDir.value.set(Math.cos(a), Math.sin(a)); u.uTone.value.set(k.black, k.white); u.uGrain.value = quiet ? 0 : k.grain;
  u.uPaper.value.copy(raw(k.paper)); u.uToner.value.copy(raw(k.toner));
}
export type Tint = "none" | "hover" | "selected" | "affected" | "fail" | "warn" | "pass";
/** The colour a design gave a part. It is printed as the skin's second ink, so the part still looks as if it came out of the same copier. */
export interface Paint { color: string; metal: boolean }
interface PartInkUniforms { uSpot: { value: THREE.Color }; uCover: { value: THREE.Vector2 }; uState: { value: THREE.Color }; uSay: { value: number } }
export interface PartMaterial extends THREE.MeshStandardMaterial { userData: { base: THREE.Color; stuff: Stuff; ink: PartInkUniforms; tint: Tint; measured?: boolean; paint?: Paint } }

const VERT_HEAD = "#include <common>\nvarying float vLayer; varying float vWall;", VERT_BODY = "#include <begin_vertex>\nvLayer = position.z; vWall = 1.0 - abs(normal.z);";
const FRAG_HEAD = `#include <common>
varying float vLayer; varying float vWall;
uniform float uInk, uDots, uPx, uPitch, uGrain, uSay; uniform vec2 uDir, uTone, uCover; uniform vec3 uPaper, uToner, uSpot, uState;
float ksDot(vec2 p, vec2 d) { p = vec2(p.x * d.x + p.y * d.y, p.y * d.x - p.x * d.y) * 6.2831853 / (uPitch * uPx); float c = 0.5 + 0.25 * (cos(p.x) + cos(p.y)); return 0.5 + 0.5 * sign(c - 0.5) * pow(abs(2.0 * c - 1.0), 1.35); }
float ksHash(vec2 p) { p = fract(p * vec2(123.34, 456.21)); p += dot(p, p + 45.32); return fract(p.x * p.y); }`;
const FRAG_INK = `#include <colorspace_fragment>
{
  // what a photocopier sees: one tone, pushed hard, then broken into dots
  float t = clamp((dot(gl_FragColor.rgb, vec3(0.30, 0.59, 0.11)) - uTone.x) / (uTone.y - uTone.x), 0.0, 1.0);
  float ink = 1.0 - t, soft = 3.2 / (uPitch * uPx);
  ink += (ksHash(floor(gl_FragCoord.xy / (uPx * 1.6))) - 0.5) * uGrain * step(0.02, ink) ;
  float k = mix(ink, smoothstep(-soft, soft, ink - ksDot(gl_FragCoord.xy, uDir)) , uDots);
  k = ink < 0.03 ? 0.0 : ink > 0.985 ? 1.0 : k;
  float cover = mix(uCover.x, uCover.y, ink), s = cover >= 0.99 ? 1.0 : cover <= 0.01 ? 0.0 : mix(cover, smoothstep(-soft, soft, cover - ksDot(gl_FragCoord.xy + 1.7 * uPx, vec2(uDir.x * 0.866 - uDir.y * 0.5, uDir.y * 0.866 + uDir.x * 0.5))), uDots);
  vec3 c = mix(mix(uPaper, uSpot, s), uState, uSay);
  gl_FragColor.rgb = mix(gl_FragColor.rgb, mix(c, uToner, k), uInk);
}`;
/** Send a standard material through the copier. Also used for objects that views add to `scene.extras`. */
export function ink(m: THREE.MeshStandardMaterial, shared: InkUniforms, plastic = false): PartInkUniforms {
  const own: PartInkUniforms = { uSpot: { value: raw("#fff") }, uCover: { value: new THREE.Vector2(0, 0) }, uState: { value: raw("#fff") }, uSay: { value: 0 } };
  m.onBeforeCompile = (s) => {
    Object.assign(s.uniforms, shared, own);
    s.vertexShader = s.vertexShader.replace("#include <common>", VERT_HEAD).replace("#include <begin_vertex>", VERT_BODY);
    s.fragmentShader = s.fragmentShader.replace("#include <common>", FRAG_HEAD).replace("#include <colorspace_fragment>", FRAG_INK);
    // 0.2 mm layer lines: only where a pixel is small enough to show them, so nothing shimmers from afar
    if (plastic) s.fragmentShader = s.fragmentShader.replace("#include <normal_fragment_maps>", `#include <normal_fragment_maps>
      { float px = fwidth(vLayer) / 0.2; float a = 0.09 * vWall * (1.0 - smoothstep(0.12, 0.45, px));
        normal = normalize(normal + a * sin(vLayer * 31.4159) * (viewMatrix * vec4(0.0, 0.0, 1.0, 0.0)).xyz); }`);
  };
  m.customProgramCacheKey = () => (plastic ? "ks-ink-p" : "ks-ink");
  m.needsUpdate = true;
  return own;
}
/** `measured`: the vertex colours are a result (stress, heat). They are shown as they are, never through the screen. */
export function makeMaterial(stuff: Stuff, vertexColors: boolean, shared: InkUniforms, measured = false, paint?: Paint): PartMaterial {
  const k = paint ? { ...LOOK.other, rough: paint.metal ? 0.34 : 0.6, metal: paint.metal ? 1 : 0, plastic: !paint.metal } : LOOK[stuff], base = new THREE.Color(vertexColors ? "#ffffff" : paint ? shadeOf(paint) : k.color);
  const m = new THREE.MeshStandardMaterial({ color: base, roughness: vertexColors ? 0.75 : k.rough, metalness: vertexColors ? 0 : k.metal, vertexColors, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1, envMapIntensity: k.metal ? 1.15 : 0.9 }) as unknown as PartMaterial;
  m.userData = { base, stuff, tint: "none", ink: measured ? { uSpot: { value: new THREE.Color() }, uCover: { value: new THREE.Vector2() }, uState: { value: new THREE.Color() }, uSay: { value: 0 } } : ink(m, shared, !!k.plastic && !vertexColors), measured, paint };
  return m;
}
/** How dark a painted part prints: its own lightness, but never so dark that light and shade are lost, nor so light that only the outline is left. */
function shadeOf(p: Paint): THREE.Color { const c = raw(p.color), l = 0.3 * c.r + 0.59 * c.g + 0.11 * c.b, g = 0.42 + 0.42 * l; return new THREE.Color().setRGB(g, g, g, THREE.SRGBColorSpace); }
/** What the skin prints on this part, and what the part has to say. */
export function tint(m: PartMaterial, t: Tint, k: InkLook) {
  const u = m.userData.ink, own = m.userData.paint, p = own ? { ink: own.color, ...(k.paint ?? { light: 0.55, shade: 1 }) } : k.parts?.[m.userData.stuff];
  m.userData.tint = t;
  u.uSpot.value.copy(raw(p?.ink ?? k.paper)); u.uCover.value.set(p?.light ?? 0, p?.shade ?? 0);
  const say = t === "none" ? null : t === "fail" ? k.fail : t === "warn" ? k.warn : t === "pass" ? k.pass : k.hot;
  if (say) u.uState.value.copy(raw(say));
  u.uSay.value = !say ? 0 : t === "affected" ? 0.45 : t === "hover" ? 0.8 : 1;
  if (m.userData.measured) { m.emissive.set(say ?? "#000"); m.emissiveIntensity = say ? 0.25 : 0; }
}

/** A drawn outline: the part again, a little fatter, seen from behind. */
export interface LineUniforms { uLine: { value: number }; uView: { value: THREE.Vector2 }; uColor: { value: THREE.Color } }
export const makeLine = (): LineUniforms => ({ uLine: { value: 1.6 }, uView: { value: new THREE.Vector2(1, 1) }, uColor: { value: raw("#000") } });
export function makeOutline(u: LineUniforms): THREE.ShaderMaterial {
  return new THREE.ShaderMaterial({
    uniforms: u as unknown as Record<string, THREE.IUniform>, side: THREE.BackSide, clipping: true,
    vertexShader: `attribute vec3 smoothed; uniform float uLine; uniform vec2 uView;
      #include <clipping_planes_pars_vertex>
      void main() {
        vec4 mvPosition = modelViewMatrix * vec4(position, 1.0);
        gl_Position = projectionMatrix * mvPosition;
        vec4 e = projectionMatrix * vec4(mvPosition.xyz + normalMatrix * smoothed, 1.0);
        vec2 n = (e.xy / e.w - gl_Position.xy / gl_Position.w) * uView; float l = length(n);
        if (l > 1e-5) gl_Position.xy += n / l * uLine * 2.0 / uView * gl_Position.w;
        #include <clipping_planes_vertex>
      }`,
    fragmentShader: "uniform vec3 uColor;\n#include <clipping_planes_pars_fragment>\nvoid main() {\n#include <clipping_planes_fragment>\ngl_FragColor = vec4(uColor, 1.0); }",
  });
}
/** Flat paper under a cut-out, given in canvas pixels. */
export const makeSheet = () => new THREE.ShaderMaterial({ uniforms: { uColor: { value: new THREE.Color() }, uAlpha: { value: 1 } }, transparent: true, depthTest: false, depthWrite: false, side: THREE.DoubleSide,
  vertexShader: "void main() { gl_Position = vec4(position.xy, 0.0, 1.0); }", fragmentShader: "uniform vec3 uColor; uniform float uAlpha; void main() { gl_FragColor = vec4(uColor, uAlpha); }" });
export { raw as inkColor };

/** The cut face, drawn the way a draughtsman would: the part's colour with ink hatching at the angle its material gets. */
export function makeCap(stuff: Stuff, plane: THREE.Plane, flip: boolean, order: number, size = 1): THREE.ShaderMaterial {
  const k = LOOK[stuff], a = ((flip ? -k.hatch[0] : k.hatch[0]) * Math.PI) / 180;
  return new THREE.ShaderMaterial({
    uniforms: { uBase: { value: new THREE.Color("#fff") }, uInk: { value: new THREE.Color("#000") }, uDir: { value: new THREE.Vector2(Math.cos(a), Math.sin(a)) }, uStep: { value: k.hatch[1] * size }, uState: { value: new THREE.Color() }, uSay: { value: 0 } },
    vertexShader: "varying vec2 vP; void main() { vP = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }",
    fragmentShader: `uniform vec3 uBase, uInk, uState; uniform vec2 uDir; uniform float uStep, uSay; varying vec2 vP;
      void main() {
        float d = dot(vP, uDir) / uStep, w = fwidth(d), f = abs(fract(d) - 0.5);
        float line = 1.0 - smoothstep(0.10 - w, 0.10 + w, f);
        line = mix(line, 0.2, smoothstep(0.35, 0.9, w));
        gl_FragColor = vec4(mix(mix(uBase, uState, uSay), uInk, line * 0.9), 1.0);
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
