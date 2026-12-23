/** Where every moving part is for a given motor and output angle. Exact gear kinematics, no eased animation. */
import { Matrix4 } from "three";
import type { DesignPoint, Kinematics, Layout, Role } from "../data/types";

/** Prefer mechanics.json; fall back to the sizing result, which holds the same tooth counts. */
export function readKinematics(mech: { kinematics?: Kinematics } | undefined, size: DesignPoint | undefined, layout: Layout | undefined): Kinematics | null {
  if (mech?.kinematics?.ratio) return mech.kinematics;
  if (!size) return null;
  const r = size.reducer, enc = layout?.output_encoder;
  const base = { ratio: size.ratio, encoder_axis_mm: enc?.x != null ? ([enc.x, enc.y ?? 0] as [number, number]) : undefined, encoder_ratio: enc?.ratio };
  if (size.reducer_type === "planetary") {
    const n = r.n_planets || 3, C = ((r.zs + r.zp) / 2) * r.module;
    return { ...base, type: "planetary", zs: r.zs, zp: r.zp, zr: r.zr, planet_axes_mm: Array.from({ length: n }, (_, k) => [C * Math.cos((2 * Math.PI * k) / n), C * Math.sin((2 * Math.PI * k) / n)]) };
  }
  return { ...base, type: "cycloidal", e_mm: r.E_mm, disc_phase_rad: Array.from({ length: r.n_discs || 2 }, (_, k) => k * Math.PI) };
}

/** Output angle for a motor angle with no play and no twist. A cycloidal output turns backwards. */
export const outputAngle = (k: Kinematics, motor: number) => ((k.direction ?? (k.type === "planetary" ? 1 : -1)) * motor) / k.ratio;

const A = new Matrix4(), B = new Matrix4();
const spinAbout = (out: Matrix4, x: number, y: number, a: number) => { const c = Math.cos(a), s = Math.sin(a); return out.set(c, -s, 0, x - c * x + s * y, s, c, 0, y - s * x - c * y, 0, 0, 1, 0, 0, 0, 0, 1); };

/** Pose of a part relative to its rest position, in joint coordinates (mm, z up). */
export function pose(out: Matrix4, role: Role, index: number, k: Kinematics | null, motor: number, output: number): Matrix4 {
  if (role === "motor") return out.makeRotationZ(motor);
  if (role === "output") return out.makeRotationZ(output);
  if (!k) return out.identity();
  if (role === "planet" && k.zr && k.zp) {
    // ring fixed: relative to its carrier a planet turns by -zr/zp for every turn of the carrier
    const [x, y] = k.planet_axes_mm?.[index] ?? [0, 0];
    return out.multiplyMatrices(A.makeRotationZ(output), spinAbout(B, x, y, (-output * k.zr) / k.zp));
  }
  if (role === "disc") {
    // the disc centre runs around the axis with the motor, while the disc itself turns with the output
    const e = k.e_mm ?? 0, p = k.disc_phase_rad?.[index] ?? index * Math.PI, c = Math.cos(output), s = Math.sin(output);
    const x0 = e * Math.cos(p), y0 = e * Math.sin(p), x1 = e * Math.cos(p + motor), y1 = e * Math.sin(p + motor);
    return out.set(c, -s, 0, x1 - c * x0 + s * y0, s, c, 0, y1 - s * x0 - c * y0, 0, 0, 1, 0, 0, 0, 0, 1);
  }
  if (role === "encoder_gear" && k.encoder_axis_mm) return spinAbout(out, k.encoder_axis_mm[0], k.encoder_axis_mm[1], -output * (k.encoder_ratio ?? 1));
  return out.identity();
}
