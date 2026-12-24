/** Paper: outlines cut with scissors, torn by hand or sliced with a knife, for any size. Pure arithmetic; <Plate> draws it. */
import type { Cut } from "../types";
import { rng } from "./seed";

export type Pt = [x: number, y: number];
export interface Sheet { face: Pt[]; /** the white fibre that shows where paper is torn */ core: Pt[] | null }

type Raw = [x: number, y: number, lip: number, nx: number, ny: number];
function edge(a: Pt, b: Pt, kind: string, r: () => number): Raw[] {
  const [ax, ay] = a, [bx, by] = b, len = Math.hypot(bx - ax, by - ay) || 1, nx = (by - ay) / len, ny = -(bx - ax) / len, out: Raw[] = [];
  if (kind === "k") return [[ax, ay, 0, 0, 0]];
  if (kind === "c") {
    // scissors: long straight snips that do not quite line up
    const k = Math.max(1, Math.round(len / 240));
    for (let i = 0; i < k; i++) { const t = i / k, d = i ? (r() - 0.5) * 2.4 : 0; out.push([ax + (bx - ax) * t + nx * d, ay + (by - ay) * t + ny * d, 0, 0, 0]); }
    return out;
  }
  // a tear: slow wander, quick flutter, and a lip of bare fibre that comes and goes. Long edges get coarser steps.
  const step = Math.max(5, len / 260), k = Math.max(3, Math.round(len / step)), p = [r() * 6.28, r() * 6.28, r() * 6.28];
  for (let i = 0; i < k; i++) {
    const s = (i / k) * len, d = Math.sin(s * 0.07 + p[0]) * 2.4 + Math.sin(s * 0.27 + p[1]) * 1.3 + (r() - 0.5) * 2.4;
    out.push([ax + (bx - ax) * (i / k) + nx * d, ay + (by - ay) * (i / k) + ny * d, Math.max(0.6, 3.4 + Math.sin(s * 0.05 + p[2]) * 2.4 + (r() - 0.5) * 2.2), nx, ny]);
  }
  return out;
}
export function cutSheet(w: number, h: number, cut: Cut, seed: number): Sheet {
  const l = cut.lean ?? [0, 0, 0, 0, 0, 0, 0, 0], [sl, sr, max] = cut.slant ?? [0, 0, 0], r = rng(seed || 1);
  // on a phone the paper runs almost to the edge of the glass: the same cut, but shallower
  const small = w < 480 && innerWidth <= 860 ? 0.3 : 1;
  const L = small * Math.sign(sl) * Math.min(max, Math.abs(sl) * h), R = small * Math.sign(sr) * Math.min(max, Math.abs(sr) * h);
  const q: Pt[] = [[l[0] * small + Math.max(0, L), l[1]], [w + l[2] + Math.min(0, R), l[3]], [w + l[4] - Math.max(0, R), h + l[5]], [l[6] - Math.min(0, L), h + l[7]]];
  return tear(q, cut.edges, r);
}
/** Any polygon with one kind of edge per side. */
export function tear(q: Pt[], edges: string, r: () => number): Sheet {
  const raw = q.flatMap((p, i) => edge(p, q[(i + 1) % q.length], edges[i % edges.length] ?? "c", r)), torn = edges.includes("t");
  return { face: raw.map(([x, y]) => [x, y]), core: torn ? raw.map(([x, y, lip, nx, ny]) => [x + nx * lip, y + ny * lip]) : null };
}
export const d = (p: Pt[]) => `M${p.map(([x, y]) => `${x.toFixed(1)} ${y.toFixed(1)}`).join("L")}Z`;
export const poly = (p: Pt[]) => `polygon(${p.map(([x, y]) => `${x.toFixed(1)}px ${y.toFixed(1)}px`).join()})`;

/** One loose loop of marker around an ellipse. */
export function scribble(cx: number, cy: number, rx: number, ry: number, seed: number, loops = 2.1): string {
  const r = rng(seed), n = Math.round(loops * 26), p: Pt[] = [];
  for (let i = 0; i <= n; i++) { const a = -2.3 + (i / 26) * 6.283, k = 1 + (r() - 0.5) * 0.045 + (i / n - 0.5) * 0.09; p.push([cx + Math.cos(a) * rx * k, cy + Math.sin(a) * ry * (k + (r() - 0.5) * 0.06)]); }
  let s = `M${p[0][0].toFixed(1)} ${p[0][1].toFixed(1)}`;
  for (let i = 1; i < p.length - 1; i++) s += `Q${p[i][0].toFixed(1)} ${p[i][1].toFixed(1)} ${((p[i][0] + p[i + 1][0]) / 2).toFixed(1)} ${((p[i][1] + p[i + 1][1]) / 2).toFixed(1)}`;
  return s;
}
/** A long diagonal rip from the top edge to the bottom edge of a w x h box. */
export function ripLine(w: number, h: number, x0: number, x1: number, seed: number, kind: "t" | "k" = "t"): Pt[] {
  if (kind === "k") return [[x0, 0], [x1, h]];
  const r = rng(seed), n = Math.max(18, Math.round(h / 13)), p = r() * 6.28, out: Pt[] = [];
  for (let i = 0; i <= n; i++) { const t = i / n, j = i % n ? Math.sin(t * 19 + p) * 9 + Math.sin(t * 47 + p * 2) * 6 + (r() - 0.5) * 22 : 0; out.push([x0 + (x1 - x0) * t + j, h * t]); }
  return out.map(([x, y]) => [Math.max(-w, Math.min(2 * w, x)), y]);
}
