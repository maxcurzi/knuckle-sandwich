/** Small numeric helpers for the gearbox view. Everything here is textbook gear geometry, worked out in the browser and labelled so on screen. */
import type { DesignPoint } from "../../kit";

export interface Mesh { name: string; epsilon: number; epsilonBeta: number; note: string }
/** Transverse contact ratio of an external pair (sun and planet) and an internal pair (planet and ring), standard addendum 1.0 m, no profile shift.
 *  Slanted teeth add axial overlap on top, so the load is carried by more than the transverse ratio says. */
export function planetaryMeshes(r: Record<string, number>): Mesh[] {
  const { zs, zp, zr, module: m, pa_deg: pa, helix_deg: hx = 0, face_mm: b } = r as Record<string, number>;
  if (!zs || !zp || !zr || !m) return [];
  // module and pressure angle are transverse values, as in the pipeline's tooth profiles; each half of a herringbone overlaps for itself
  const beta = ((hx || 0) * Math.PI) / 180, at = (pa * Math.PI) / 180, mt = m, wide = r.herringbone ? b / 2 : b;
  const R = (z: number) => (z * mt) / 2, Rb = (z: number) => R(z) * Math.cos(at), Ra = (z: number) => R(z) + m;
  const pb = Math.PI * mt * Math.cos(at), eb = wide && beta ? (wide * Math.tan(beta)) / (Math.PI * m) : 0;
  const a1 = R(zs) + R(zp);
  const ext = (Math.sqrt(Ra(zs) ** 2 - Rb(zs) ** 2) + Math.sqrt(Ra(zp) ** 2 - Rb(zp) ** 2) - a1 * Math.sin(at)) / pb;
  const a2 = R(zr) - R(zp), rar = R(zr) - m;
  const int = (Math.sqrt(Ra(zp) ** 2 - Rb(zp) ** 2) - Math.sqrt(Math.max(0, rar ** 2 - Rb(zr) ** 2)) + a2 * Math.sin(at)) / pb;
  return [
    { name: "Sun and planet", epsilon: ext, epsilonBeta: eb, note: "outside mesh" },
    { name: "Planet and ring", epsilon: int, epsilonBeta: eb, note: "inside mesh" },
  ];
}
export const pairsText = (e: number) => { const hi = Math.ceil(e - 1e-9), lo = hi - 1, share = e - lo; return lo < 1 ? "One pair of teeth" : `${hi} pairs of teeth for ${Math.round(share * 100)}% of the time, ${lo} for the rest`; };

export function samePoint(c: { motor: string; family: string; ratio: number; material_gears: string; reducer: Record<string, number> }, s: DesignPoint | undefined) {
  if (!s) return false;
  return c.motor === s.motor && c.family === s.reducer_type && Math.abs(c.ratio - s.ratio) < 1e-6 && c.material_gears === s.material_gears && Object.entries(s.reducer).every(([k, v]) => typeof v !== "number" || c.reducer[k] == null || Math.abs((c.reducer[k] as number) - v) < 1e-9);
}
