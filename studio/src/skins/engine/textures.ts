/** Screens and dirt, drawn once in the browser and used as CSS masks, so they take their colour from the tokens and follow the theme. */
import type { Skin } from "../types";
import { rng } from "./seed";

const canvas = (w: number, h: number) => { const c = document.createElement("canvas"); c.width = w; c.height = h; return c; };
const url = (c: HTMLCanvasElement) => new Promise<string>((ok) => c.toBlob((b) => ok(b ? `url(${URL.createObjectURL(b)})` : "none")));

/** Dots that grow towards the bottom: a photocopier running out of light. */
function ramp(pitch: number, rows: number) {
  const s = 2, p = pitch * s, c = canvas(p * 4, (rows * p) / 2), g = c.getContext("2d")!;
  for (let y = -1; y <= rows; y++) for (let x = -1; x <= 4; x++) {
    const r = Math.max(0, Math.pow(Math.max(0, y) / rows, 1.15) * 0.78 - 0.02) * p * 0.68;
    if (r < 0.6) continue;
    g.beginPath(); g.arc(x * p + (y % 2 ? p / 2 : 0), (y * p) / 2, r, 0, 7); g.fill();
  }
  return c;
}
/** Specks where the toner did not stick. */
function specks(size: number, n: number, big: number) {
  const c = canvas(size, size), g = c.getContext("2d")!, r = rng(11);
  for (let i = 0; i < n; i++) { g.beginPath(); g.arc(r() * size, r() * size, r() * r() * big, 0, 7); g.fill(); }
  return c;
}
/** Fibres and flecks of cheap paper, faint. */
function pulp(size: number) {
  const c = canvas(size, size), g = c.getContext("2d")!, r = rng(5);
  for (let i = 0; i < 900; i++) { g.globalAlpha = 0.05 + r() * 0.16; g.fillRect(r() * size, r() * size, 0.7 + r() * 1.3, 0.7 + r() * 1.3); }
  g.lineWidth = 0.8;
  for (let i = 0; i < 34; i++) { g.globalAlpha = 0.06 + r() * 0.1; const x = r() * size, y = r() * size, a = r() * 6.28, l = 5 + r() * 12; g.beginPath(); g.moveTo(x, y); g.quadraticCurveTo(x + Math.cos(a) * l * 0.5 + 2, y + Math.sin(a) * l * 0.5, x + Math.cos(a) * l, y + Math.sin(a) * l); g.stroke(); }
  return c;
}
/** Concrete with old glue on it. */
function wall(size: number) {
  const c = canvas(size, size), g = c.getContext("2d")!, r = rng(23);
  for (let i = 0; i < 70; i++) {
    const x = r() * size, y = r() * size, R = 20 + r() * 90, q = g.createRadialGradient(x, y, 0, x, y, R), a = 0.03 + r() * 0.05;
    q.addColorStop(0, `rgba(0,0,0,${a})`); q.addColorStop(1, "rgba(0,0,0,0)"); g.fillStyle = q;
    for (const dx of [-size, 0, size]) for (const dy of [-size, 0, size]) { g.setTransform(1, 0, 0, 1, dx, dy); g.fillRect(x - R, y - R, 2 * R, 2 * R); }
  }
  g.setTransform(1, 0, 0, 1, 0, 0); g.fillStyle = "#000";
  for (let i = 0; i < 1500; i++) { g.globalAlpha = 0.05 + r() * 0.2; const s = r() * r() * 2.6; g.fillRect(r() * size, r() * size, s, s); }
  return c;
}
let done: Promise<void> | null = null;
export function makeTextures(_: Skin) {
  done ??= (async () => {
    const h = document.documentElement.style;
    await Promise.all(([["--ramp", ramp(10, 74)], ["--specks", specks(180, 300, 3.4)], ["--pulp", pulp(260)], ["--wall-tex", wall(420)]] as const).map(async ([k, c]) => h.setProperty(k, await url(c))));
    h.setProperty("--ramp-size", "40px 370px");
  })();
  return done;
}
