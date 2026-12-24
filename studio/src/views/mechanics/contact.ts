/** Where the teeth touch, right now. Involute teeth touch on a straight line, the line of action: it leans by the pressure angle against the line across
 *  the pitch point and is tangent to both base circles. Contacts sit on it one base pitch apart and run along it as the gears turn. The only thing the
 *  tooth numbers do not say is how the teeth are turned at rest, so that is measured on the 3D model itself. Transverse section, no deflection, no play. */
import type { BufferGeometry } from "three";
import type { JointScene, Kinematics } from "../../kit";

const TAU = Math.PI * 2, wrap = (x: number, p: number) => ((x % p) + p) % p;
/** Angles at which the tooth flanks cross the pitch circle in the plane z, folded into one tooth. `up`: flanks whose angle grows with the radius. */
export function flanks(g: BufferGeometry, z: number, r: number, teeth: number): { up: number; down: number } | null {
  const p = g.getAttribute("position").array as Float32Array, sum = [[0, 0, 0], [0, 0, 0]], q: number[] = [];
  for (let i = 0; i < p.length; i += 9) {
    if (Math.min(p[i + 2], p[i + 5], p[i + 8]) > z || Math.max(p[i + 2], p[i + 5], p[i + 8]) < z) continue;
    q.length = 0;
    for (let a = 0; a < 3; a++) { const A = i + a * 3, B = i + ((a + 1) % 3) * 3, d = p[B + 2] - p[A + 2]; if ((p[A + 2] - z) * (p[B + 2] - z) <= 0 && Math.abs(d) > 1e-9) { const f = (z - p[A + 2]) / d; q.push(p[A] + f * (p[B] - p[A]), p[A + 1] + f * (p[B + 1] - p[A + 1])); } }
    if (q.length < 4) continue;
    const r0 = Math.hypot(q[0], q[1]), r1 = Math.hypot(q[2], q[3]);
    if ((r0 - r) * (r1 - r) > 0 || Math.abs(r1 - r0) < 1e-6) continue;
    const a0 = Math.atan2(q[1], q[0]); let da = Math.atan2(q[3], q[2]) - a0; da -= TAU * Math.round(da / TAU);
    const at = (a0 + (da * (r - r0)) / (r1 - r0)) * teeth, s = sum[da / (r1 - r0) > 0 ? 0 : 1];
    s[0] += Math.cos(at); s[1] += Math.sin(at); s[2]++;
  }
  if (!sum[0][2] || !sum[1][2]) return null;
  return { up: Math.atan2(sum[0][1], sum[0][0]) / teeth, down: Math.atan2(sum[1][1], sum[1][0]) / teeth };
}

export interface Side { /** ends of the line of action, then the contacts on it: joint coordinates in the plane z */ ends: [[number, number], [number, number]]; points: [number, number][] }
export interface Contact { z: number; planets: number; at: (motor: number, output: number, dir: number) => { sun: Side; ring: Side; pitch: [number, number] }[] }

/** Reads the tooth position off the model; null when the gears in it do not match the numbers. */
export function contacts(s: JointScene, k: Kinematics, r: Record<string, number>, zTop: number): Contact | null {
  const { zs, zp, zr } = k; if (!zs || !zp || !zr || !r.module || !k.planet_axes_mm) return null;
  // module and pressure angle are transverse values here, as in the pipeline's tooth profiles
  const C = Math.hypot(...k.planet_axes_mm[0]), rs = (C * zs) / (zs + zp), rp = C - rs, rr = C + rp, at = ((r.pa_deg || 20) * Math.PI) / 180, sin = Math.sin(at), cos = Math.cos(at), m = r.module, z = zTop - 0.7;
  const sun = s.nodes.get("part:sun"), ring = [...s.nodes.values()].find((n) => /^part:ring(_|$)/.test(n.id) && /front|rear|ring$/.test(n.id) && n.box.min.z < z && n.box.max.z > z);
  const fs = sun && flanks(sun.mesh.geometry, z, rs, zs), fr = ring && flanks(ring.mesh.geometry, z, rr, zr);
  if (!fs || !fr) return null;
  const b = (x: number) => x * cos, reach = (tip: number, pitch: number) => Math.sqrt(Math.max(0, tip * tip - b(pitch) ** 2)) - pitch * sin;
  // how far a contact travels before and after the pitch point: the tip circles end it
  const S = [-reach(rp + m, rp), reach(rs + m, rs)], R = [reach(rr - m, rr), reach(rp + m, rp)], pb = (TAU / zs) * b(rs);
  const side = (phi: number, pitch: number, dy: number, s0: number, [lo, hi]: number[]): Side => {
    const c = Math.cos(phi), n = Math.sin(phi), P = (t: number): [number, number] => { const x = pitch + t * sin, y = dy * t * cos; return [x * c - y * n, x * n + y * c]; }, points: [number, number][] = [];
    for (let t = lo + wrap(s0 - lo, pb); t <= hi; t += pb) points.push(P(t));
    return { ends: [P(lo), P(hi)], points };
  };
  return {
    z, planets: k.planet_axes_mm.length,
    at: (motor, output, dir) => k.planet_axes_mm!.map(([x, y]) => {
      const phi = Math.atan2(y, x) + output;
      return { pitch: [rs * Math.cos(phi), rs * Math.sin(phi)] as [number, number],
        // the sun pushes with the flank that leads; the planet pushes the ring the other way
        sun: side(phi, rs, dir, dir > 0 ? b(rs) * (fs.down + motor - phi) : -b(rs) * (fs.up + motor - phi), S),
        ring: side(phi, rr, -dir, dir > 0 ? -b(rr) * (fr.up - phi) : b(rr) * (fr.down - phi), R) };
    }),
  };
}
