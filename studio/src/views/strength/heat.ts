/** The stress stage paints its meshes with the "turbo" rainbow. In this studio red means failing and green means passing, so a rainbow would lie.
 *  Here the colours are turned back into the numbers they stand for and drawn as eight even bands of one colour, light to dark, with a line between them. */
import { BufferAttribute, Color, SRGBColorSpace, type BufferGeometry } from "three";
import type { PartNode } from "../../kit";

/** Google's polynomial fit of turbo, t in 0..1 */
function turbo(t: number): [number, number, number] {
  const p = (a: number[]) => Math.max(0, Math.min(1, a.reduceRight((s, c) => s * t + c, 0)));
  return [p([0.13572138, 4.6153926, -42.66032258, 132.13108234, -152.94239396, 59.28637943]), p([0.09140261, 2.19418839, 4.84296658, -14.18503333, 4.27729857, 2.82956604]), p([0.1066733, 12.64194608, -60.58204836, 110.36276771, -89.90310912, 27.34824973])];
}
const N = 256, LUT = Array.from({ length: N }, (_, i) => turbo(i / (N - 1))), lin = (v: number) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4), LIN = LUT.map((c) => c.map(lin) as [number, number, number]);
const near = (lut: [number, number, number][], r: number, g: number, b: number) => { let k = 0, best = 9; for (let i = 0; i < N; i++) { const d = (lut[i][0] - r) ** 2 + (lut[i][1] - g) ** 2 + (lut[i][2] - b) ** 2; if (d < best) { best = d; k = i; } } return [k / (N - 1), best] as const; };

/** One number per point, 0..1 of the legend. Worked out once per mesh. */
function scalar(g: BufferGeometry) {
  if (g.getAttribute("ks_t")) return true;
  const c = g.getAttribute("color"); if (!c) return false;
  // does the file hold display values or linear ones? Whichever lies closer to the colour map
  let a = 0, b = 0; const step = Math.max(1, Math.floor(c.count / 300));
  for (let i = 0; i < c.count; i += step) { a += near(LUT, c.getX(i), c.getY(i), c.getZ(i))[1]; b += near(LIN, c.getX(i), c.getY(i), c.getZ(i))[1]; }
  const lut = a < b ? LUT : LIN, out = new Float32Array(c.count), seen = new Map<number, number>();
  for (let i = 0; i < c.count; i++) {
    const r = c.getX(i), q = c.getY(i), l = c.getZ(i), key = (Math.round(r * 255) << 16) | (Math.round(q * 255) << 8) | Math.round(l * 255);
    let t = seen.get(key); if (t === undefined) seen.set(key, (t = near(lut, r, q, l)[0])); out[i] = t;
  }
  g.setAttribute("ks_t", new BufferAttribute(out, 1));
  return true;
}

export type Rgb = [number, number, number];
export const BANDS = 8;
/** Draw a result in the given eight colours (display values) and a line colour. Call it again with others when the look changes. */
export function paint(n: PartNode, colors: Rgb[], line: Rgb): boolean {
  if (!scalar(n.mesh.geometry)) return false;
  const m = n.mesh.material as typeof n.mesh.material & { userData: { bands?: { value: Color[] }; bandLine?: { value: Color } } };
  const raw = (c: Rgb) => new Color().setRGB(...c, SRGBColorSpace);
  if (m.userData.bands) { m.userData.bands.value = colors.map(raw); m.userData.bandLine!.value = raw(line); return true; }
  const bands = { value: colors.map(raw) }, bandLine = { value: raw(line) };
  Object.assign(m.userData, { bands, bandLine });
  m.onBeforeCompile = (s) => {
    Object.assign(s.uniforms, { uBand: bands, uBandLine: bandLine });
    s.vertexShader = s.vertexShader.replace("#include <common>", "#include <common>\nattribute float ks_t; varying float vT;").replace("#include <begin_vertex>", "#include <begin_vertex>\nvT = ks_t;");
    s.fragmentShader = s.fragmentShader.replace("#include <common>", `#include <common>\nvarying float vT; uniform vec3 uBand[${BANDS}]; uniform vec3 uBandLine;`)
      .replace("#include <color_fragment>", `float bk = clamp(vT, 0.0, 0.9999) * ${BANDS}.0; vec3 band = uBand[int(floor(bk))];
        float edge = abs(fract(bk + 0.5) - 0.5) / max(fwidth(bk), 1e-4); band = mix(uBandLine, band, 0.55 + 0.45 * smoothstep(0.3, 1.3, edge)); diffuseColor.rgb = band;`)
      // mostly flat, so a colour on the part is the colour in the legend; a little light keeps the shape
      .replace("#include <opaque_fragment>", "#include <opaque_fragment>\ngl_FragColor.rgb = mix(gl_FragColor.rgb, band, 0.72);");
  };
  m.customProgramCacheKey = () => "ks-bands"; m.needsUpdate = true;
  return true;
}
