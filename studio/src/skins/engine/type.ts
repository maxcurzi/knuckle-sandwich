/** Big type, set to fill a shape. Each word is measured once per face; after that it is arithmetic. */
import type { Face } from "../types";

export interface Measured { /** ink widths per em at 50, 100 and 150 % (all the same for a face without a width axis) */ w: [number, number, number]; /** ink box per em, relative to the start of the baseline */ left: number; up: number; down: number }
const known = new Map<string, Measured>(), asked = new Map<string, Promise<Measured>>();
const css = (f: Face, px: number) => `${f.italic ? "italic " : ""}${f.weight ?? 400} ${px}px "${f.family}"`;
const key = (f: Face, t: string) => `${css(f, 1)}|${f.stretch ?? ""}|${f.track ?? 0}|${t}`;
export const measured = (f: Face, t: string) => known.get(key(f, t));

export function measure(f: Face, text: string): Promise<Measured> {
  const k = key(f, text), hit = asked.get(k);
  if (hit) return hit;
  const job = (async () => {
    await document.fonts.load(css(f, 100), text).catch(() => []);
    const x = document.createElement("canvas").getContext("2d")!, S = 200;
    x.font = `${css(f, S)}, "Arial Black", sans-serif`;
    x.letterSpacing = `${(f.track ?? 0) * S}px`;
    const m = x.measureText(text), box = document.createElement("span");
    // the canvas cannot set a width axis to any percentage, the page can
    box.style.cssText = `position:absolute;left:0;top:0;visibility:hidden;white-space:nowrap;font:${css(f, S)},"Arial Black",sans-serif;letter-spacing:${f.track ?? 0}em`;
    box.textContent = text; document.body.append(box);
    const at = (s: number) => { box.style.fontStretch = `${s}%`; return box.getBoundingClientRect().width / S; };
    const fit = f.stretch === "fit", one = typeof f.stretch === "number" ? at(f.stretch) : (m.actualBoundingBoxLeft + m.actualBoundingBoxRight) / S;
    const out: Measured = { w: fit ? [at(50), at(100), at(150)] : [one, one, one], left: fit || typeof f.stretch === "number" ? 0 : -m.actualBoundingBoxLeft / S, up: m.actualBoundingBoxAscent / S, down: m.actualBoundingBoxDescent / S };
    box.remove();
    known.set(k, out);
    return out;
  })();
  asked.set(k, job);
  return job;
}

export interface Set { size: number; stretch: number; sx: number; sy: number; /** width really used */ width: number }
/** Size, width axis and, where that runs out, a plain pull: the word fills W x H. */
export function setWord(m: Measured, f: Face, W: number, H: number, pull = 2.4, push = 1.75): Set {
  const cap = m.up + (f.stretch === "fit" ? 0 : m.down), [a, b, c] = m.w;
  let size = H / cap;
  if (f.stretch !== "fit") {
    const s = typeof f.stretch === "number" ? f.stretch : 100;
    const sx = W / (b * size), k = sx > push ? push : sx;                  // too short for its place: do not turn it into a bar code
    return { size, stretch: s, sx: k, sy: 1, width: b * size * k };
  }
  if (a * size > W) size = W / a;
  const t = W / size, s = Math.max(50, Math.min(150, t <= b ? 50 + (50 * (t - a)) / Math.max(1e-6, b - a) : 100 + (50 * (t - b)) / Math.max(1e-6, c - b)));
  const w = (s <= 100 ? a + ((b - a) * (s - 50)) / 50 : b + ((c - b) * (s - 100)) / 50) * size, sx = Math.min(push, W / w);
  return { size, stretch: s, sx, sy: Math.min(pull, Math.max(1, H / (size * cap))), width: w * sx };
}

export type Quad = readonly [readonly [number, number], readonly [number, number], readonly [number, number], readonly [number, number]];
/** CSS matrix that lays a w x h box onto four corners (top left, top right, bottom right, bottom left). */
export function onto(w: number, h: number, q: Quad): string {
  const [[x0, y0], [x1, y1], [x2, y2], [x3, y3]] = q, dx1 = x1 - x2, dx2 = x3 - x2, dx3 = x0 - x1 + x2 - x3, dy1 = y1 - y2, dy2 = y3 - y2, dy3 = y0 - y1 + y2 - y3;
  const det = dx1 * dy2 - dx2 * dy1 || 1e-9, g = (dx3 * dy2 - dx2 * dy3) / det, k = (dx1 * dy3 - dx3 * dy1) / det;
  const a = (x1 - x0 + g * x1) / w, b = (x3 - x0 + k * x3) / h, d = (y1 - y0 + g * y1) / w, e = (y3 - y0 + k * y3) / h, n = (v: number) => Number(v.toPrecision(7));
  return `matrix3d(${n(a)},${n(d)},0,${n(g / w)},${n(b)},${n(e)},0,${n(k / h)},0,0,1,0,${n(x0)},${n(y0)},0,1)`;
}
