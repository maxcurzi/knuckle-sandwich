/** Small numeric helpers for the gearbox view. Everything here is textbook gear geometry, worked out in the browser and labelled so on screen. */
import type { DesignPoint } from "../../kit";

/** Google's polynomial fit of the "turbo" colour map, which is what the stress stage paints its meshes with. t in 0..1. */
export function turbo(t: number): [number, number, number] {
  t = Math.max(0, Math.min(1, t));
  const r = 0.13572138 + t * (4.6153926 + t * (-42.66032258 + t * (132.13108234 + t * (-152.94239396 + t * 59.28637943))));
  const g = 0.09140261 + t * (2.19418839 + t * (4.84296658 + t * (-14.18503333 + t * (4.27729857 + t * 2.82956604))));
  const b = 0.1066733 + t * (12.64194608 + t * (-60.58204836 + t * (110.36276771 + t * (-89.90310912 + t * 27.34824973))));
  const c = (v: number) => Math.round(Math.max(0, Math.min(1, v)) * 255);
  return [c(r), c(g), c(b)];
}
export const turboCss = (stops = 12) => `linear-gradient(90deg, ${Array.from({ length: stops }, (_, i) => { const [r, g, b] = turbo(i / (stops - 1)); return `rgb(${r} ${g} ${b}) ${Math.round((i / (stops - 1)) * 100)}%`; }).join(", ")})`;

export interface Mesh { name: string; epsilon: number; epsilonBeta: number; note: string }
/** Transverse contact ratio of an external pair (sun and planet) and an internal pair (planet and ring), standard addendum 1.0 m, no profile shift.
 *  Herringbone teeth add axial overlap on top, so the load is carried by more than the transverse ratio says. */
export function planetaryMeshes(r: Record<string, number>): Mesh[] {
  const { zs, zp, zr, module: m, pa_deg: pa, helix_deg: hx = 0, face_mm: b } = r as Record<string, number>;
  if (!zs || !zp || !zr || !m) return [];
  const beta = ((hx || 0) * Math.PI) / 180, an = (pa * Math.PI) / 180, at = Math.atan(Math.tan(an) / Math.cos(beta)), mt = m / Math.cos(beta);
  const R = (z: number) => (z * mt) / 2, Rb = (z: number) => R(z) * Math.cos(at), Ra = (z: number) => R(z) + m;
  const pb = Math.PI * mt * Math.cos(at), eb = b && beta ? (b * Math.sin(beta)) / (Math.PI * m) : 0;
  const a1 = R(zs) + R(zp);
  const ext = (Math.sqrt(Ra(zs) ** 2 - Rb(zs) ** 2) + Math.sqrt(Ra(zp) ** 2 - Rb(zp) ** 2) - a1 * Math.sin(at)) / pb;
  const a2 = R(zr) - R(zp), rar = R(zr) - m;
  const int = (Math.sqrt(Ra(zp) ** 2 - Rb(zp) ** 2) - Math.sqrt(Math.max(0, rar ** 2 - Rb(zr) ** 2)) + a2 * Math.sin(at)) / pb;
  return [
    { name: "Sun and planet", epsilon: ext, epsilonBeta: eb, note: "outside mesh" },
    { name: "Planet and ring", epsilon: int, epsilonBeta: eb, note: "inside mesh" },
  ];
}
export const pairsText = (e: number) => { const hi = Math.ceil(e - 1e-9), lo = hi - 1, share = e - lo; return lo < 1 ? `${hi} pair` : `${hi} pairs ${Math.round(share * 100)} % of the time, ${lo} pair${lo > 1 ? "s" : ""} the rest`; };

/** Planet axes after the carrier has turned by `a`. */
export const rot = (p: [number, number], a: number): [number, number] => [p[0] * Math.cos(a) - p[1] * Math.sin(a), p[0] * Math.sin(a) + p[1] * Math.cos(a)];

export function samePoint(c: { motor: string; family: string; ratio: number; material_gears: string; reducer: Record<string, number> }, s: DesignPoint | undefined) {
  if (!s) return false;
  return c.motor === s.motor && c.family === s.reducer_type && Math.abs(c.ratio - s.ratio) < 1e-6 && c.material_gears === s.material_gears && Object.entries(s.reducer).every(([k, v]) => typeof v !== "number" || c.reducer[k] == null || Math.abs((c.reducer[k] as number) - v) < 1e-9);
}
