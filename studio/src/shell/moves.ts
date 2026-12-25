/** Opening a layer is a finishing move. One engine: cover (or copy) the old page, swap the real one underneath, get out of the way.
 *  It plays inside the page area only, so the verdict and the stack stay readable; any press or key ends it at once; and it is the skin's data that
 *  says which kind, how long and at what angle. The first visit to a layer gets the full version, later ones only the cut. */
import { flushSync } from "react-dom";
import type { Fact } from "../data/facts";
import type { Layer, LayerId } from "../data/layers";
import { poly, ripLine, type Pt } from "../skins/engine/paper";
import { hash } from "../skins/engine/seed";
import { measure, measured, onto, setWord } from "../skins/engine/type";
import { useLook } from "../skins/look";
import { shout, type Face, type Skin } from "../skins/types";
import { beginMove, endMove } from "../skins/engine/stillness";
import { redrawStages } from "../stage/JointScene";
import type { Art } from "../stage/press";

const seen = new Set<string>();
let playing: { skip: () => void } | null = null;
export const skipMove = () => playing?.skip();
export const moving = () => !!playing;

const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);
function wordSvg(text: string, f: Face, W: number, H: number, fill: string, quad?: Parameters<typeof onto>[2], ghost?: string, off = 10): string {
  const T = text.toUpperCase(), m = measured(f, T); if (!m) return "";
  const s = setWord(m, f, W, H, 2.2, quad ? 99 : 1.75), base = f.stretch === "fit" ? (H + s.size * m.up * s.sy) / 2 : m.up * s.size;
  const t = `translate(${(-m.left * s.size * s.sx).toFixed(1)} ${base.toFixed(1)}) scale(${s.sx.toFixed(3)} ${s.sy.toFixed(3)})`, css = `font:${f.italic ? "italic " : ""}${f.weight ?? 400} ${s.size.toFixed(1)}px '${f.family}';font-stretch:${s.stretch.toFixed(0)}%;letter-spacing:${f.track ?? 0}em`;
  return `<svg width="${W}" height="${H}" style="position:absolute;left:0;top:0;overflow:visible;${quad ? `transform-origin:0 0;transform:${onto(W, H, quad)}` : ""}">${ghost ? `<text transform="translate(${off} ${off * 0.8}) ${t}" style="${css};fill:${ghost}">${T}</text>` : ""}<text transform="${t}" style="${css};fill:${fill}">${T}</text></svg>`;
}
/** Two halves of a w x h sheet, cut along a line; each a clip path in px that reaches past the edges. */
function halves(w: number, h: number, line: Pt[], down: boolean) {
  // down: the cut runs from top to bottom (left and right half), otherwise from left to right (upper and lower half)
  const far = 2 * Math.max(w, h), a = line[0], b = line[line.length - 1];
  return down ? { a: [[-far, -far], [a[0], -far], ...line, [b[0], far], [-far, far]] as Pt[], b: [[far, -far], [a[0], -far], ...line, [b[0], far], [far, far]] as Pt[] }
    : { a: [[-far, -far], [-far, a[1]], ...line, [far, b[1]], [far, -far]] as Pt[], b: [[-far, far], [-far, a[1]], ...line, [far, b[1]], [far, far]] as Pt[] };
}
/** The page as it is now, as a still: a copy of the DOM with the pixels of its canvases. Too big a page is replaced by plain paper. */
function still(view: HTMLElement): HTMLElement | null {
  if (view.getElementsByTagName("*").length > 2600) return null;
  // how far everything was scrolled, read while the page is still at rest
  const a = [view, ...view.querySelectorAll<HTMLElement>(".k-scrollbar, .ov-text")], tops = a.map((e) => e.scrollTop);
  redrawStages();
  const copy = view.cloneNode(true) as HTMLElement, from = view.querySelectorAll("canvas"), to = copy.querySelectorAll("canvas");
  from.forEach((c, i) => { try { to[i].width = c.width; to[i].height = c.height; to[i].getContext("2d")?.drawImage(c, 0, 0); } catch { /* a lost context has no picture */ } });
  copy.querySelectorAll("[id]").forEach((e) => e.removeAttribute("id"));
  const b = [copy, ...copy.querySelectorAll<HTMLElement>(".k-scrollbar, .ov-text")];
  if (tops.some(Boolean)) requestAnimationFrame(() => tops.forEach((t, i) => { if (t && b[i]) b[i].scrollTop = t; }));
  return copy;
}

export interface Move { layer: Layer | null; from: Layer | null; art?: Art; facts: Fact[]; box: HTMLElement; view: HTMLElement | null; swap: () => void }
const OUT = "cubic-bezier(.55,0,.85,.35)", IN = "cubic-bezier(.1,.9,.2,1)", SNAP = "cubic-bezier(.16,1.1,.3,1)";
const frame = () => new Promise<void>((ok) => { const t = setTimeout(ok, 80); requestAnimationFrame(() => { clearTimeout(t); ok(); }); });

/** A show that stutters is worse than none. Two moves in a row below 16 pictures a second (another program has the graphics chip) and the page simply
 *  changes behind one stroke of the blade; after a few of those the full move gets another try. */
let strikes = 0;
function watch(): () => void {
  let n = 0, on = true; const t0 = performance.now(), f = () => { if (on) { n++; requestAnimationFrame(f); } }; requestAnimationFrame(f);
  return () => { on = false; const ms = performance.now() - t0; if (ms > 240) strikes = ms / Math.max(1, n) > 62 ? Math.min(2, strikes + 1) : 0; };
}
async function stroke(o: Move, ang: number) {
  const w = o.box.clientWidth, h = o.box.clientHeight, at = document.createElement("div"); at.className = "move"; at.setAttribute("aria-hidden", "true"); at.inert = true;
  flushSync(o.swap); strikes -= 0.34;
  at.innerHTML = `<i class="mv-blade" style="width:${Math.hypot(w, h) * 1.1}px"></i>`; o.box.append(at);
  const T = `translate(-50%,-50%) rotate(${-ang}rad)`; await (at.firstChild as HTMLElement).animate([{ transform: `${T} scaleX(0)` }, { transform: `${T} scaleX(1)`, offset: 0.4 }, { transform: `${T} scaleX(1) scaleY(0)` }], { duration: 220, easing: "ease-out" }).finished.catch(() => {});
  at.remove();
}

export async function play(o: Move): Promise<void> {
  playing?.skip();
  if (strikes >= 1.5) return stroke(o, (Math.min(useLook.getState().skin.move.angle, 30) * Math.PI) / 180);
  const seenEnough = watch();
  const skin = useLook.getState().skin, M = skin.move, key = `${skin.id}/${o.layer?.id ?? "home"}`, first = !!o.layer && !!o.art && !seen.has(key), w = o.box.clientWidth, h = o.box.clientHeight;
  seen.add(key);
  const at = document.createElement("div"); at.className = `move move-${M.kind}`; at.setAttribute("aria-hidden", "true"); at.inert = true;
  let over = false, swapped = false;
  const live: Animation[] = [], swap = () => { if (!swapped) { swapped = true; o.swap(); } };
  const end = () => { if (over) return; over = true; seenEnough(); swap(); live.forEach((a) => a.cancel()); at.remove(); if (playing === me) { playing = null; endMove(); } removeEventListener("pointerdown", end, true); removeEventListener("keydown", end, true); };
  const me = { skip: end }; playing = me; beginMove();
  addEventListener("pointerdown", end, true); addEventListener("keydown", end, true);
  const go = (el: Element | null, k: Keyframe[], ms: number, easing = "linear", delay = 0) => { if (!el || over) return Promise.resolve(); const a = el.animate(k, { duration: ms, easing, delay, fill: "both" }); live.push(a); return a.finished.then(() => {}, () => {}); };
  try {
    const s = o.layer ? skin.rail.slab[o.layer.id] : null, ang = (Math.min(M.angle, 30) * Math.PI) / 180;
    if (!first) {
      // the short version: the old page itself is cut or ripped, and the new one is already there
      const ghost = o.view && still(o.view), down = M.kind === "poster", seed = hash(key);
      const line: Pt[] = down ? ripLine(w, h, w * 0.66, w * 0.34, seed) : slope(w, h, ang, M.kind === "slash" ? null : seed), H = halves(w, h, line, down), parts: HTMLElement[] = [];
      for (const k of ["b", "a"] as const) {
        const p = document.createElement("div"); p.className = "mv-half"; p.style.clipPath = poly(H[k]);
        p.append(k === "a" && ghost ? ghost : ghost ? (ghost.cloneNode(true) as HTMLElement) : Object.assign(document.createElement("div"), { className: "mv-blank" }));
        if (k === "b" && ghost) copyPixels(ghost, p);
        if (M.kind !== "slash") p.insertAdjacentHTML("beforeend", `<svg class="mv-lip" width="${w}" height="${h}"><polyline points="${line.map((q) => q.map((v) => v.toFixed(1)).join()).join(" ")}"/></svg>`);
        at.append(p); parts.push(p);
      }
      if (M.kind === "slash") at.insertAdjacentHTML("beforeend", `<i class="mv-blade" style="width:${Math.hypot(w, h) * 1.1}px;transform:translate(-50%,-50%) rotate(${-ang}rad)"></i>`);
      o.box.append(at);
      await frame(); if (over) return;
      flushSync(swap); await frame(); if (over) return;
      const ms = M.again * 0.72, c = Math.cos(ang), n = Math.sin(ang), blade = at.querySelector(".mv-blade");
      if (blade) { const T = (blade as HTMLElement).style.transform; await go(blade, [{ transform: `${T} scaleX(0)` }, { transform: `${T} scaleX(1)` }], M.again * 0.18, "ease-in"); void go(blade, [{ opacity: 1 }, { opacity: 0 }], M.again * 0.3); }
      const [b, a] = parts;
      await Promise.all(down ? [go(a, [{ transform: "none" }, { transform: `translate(${-w * 0.8}px,${h * 0.16}px) rotate(-7deg)` }], ms, OUT), go(b, [{ transform: "none" }, { transform: `translate(${w * 0.8}px,${h * 0.22}px) rotate(8deg)` }], ms, OUT)]
        : [go(a, [{ transform: "none" }, { transform: `translate(${-n * h * 0.5 - c * w * 0.12}px,${-c * h}px) rotate(-2deg)` }], ms, OUT), go(b, [{ transform: "none" }, { transform: `translate(${n * h * 0.5 + c * w * 0.12}px,${c * h}px) rotate(2deg)` }], ms, OUT)]);
      return end();
    }
    const L = o.layer!, words = shout(skin.words)[L.id], face = skin.lettering.poster?.[L.id] ?? skin.lettering.layer[L.id], art = o.art!, narrow = w < 640;
    await measure(face, L.word.toUpperCase());
    if (over) return;
    await (M.kind === "slash" ? slash : M.kind === "poster" ? poster : rip)({ at, o, w, h, ang, skin, L, face, art, words, s: s!, narrow, go, first: M.first, dead: () => over, swap: async () => { flushSync(swap); await frame(); } });
  } finally { end(); }
}
/** The line of the knife (or of a rip) across the page, left to right, uphill. */
function slope(w: number, h: number, ang: number, seed: number | null): Pt[] {
  const y0 = h / 2 + (Math.tan(ang) * w) / 2, y1 = h / 2 - (Math.tan(ang) * w) / 2;
  if (seed == null) return [[0, y0], [w, y1]];
  return ripLine(h, w, y0, y1, seed).map(([y, x]) => [x, y]);
}
/** From the copy, not from the page: reading a picture off the graphics chip a second time would stop everything again. */
const copyPixels = (from: HTMLElement, to: HTMLElement) => { const a = from.querySelectorAll("canvas"), b = to.querySelectorAll("canvas"); a.forEach((c, i) => { try { b[i].getContext("2d")?.drawImage(c, 0, 0); } catch { /* no picture */ } }); };

interface Show { at: HTMLElement; o: Move; w: number; h: number; ang: number; skin: Skin; L: Layer & { id: LayerId }; face: Face; art: Art; words: string; s: Skin["rail"]["slab"][LayerId]; narrow: boolean; first: number; go: (el: Element | null, k: Keyframe[], ms: number, easing?: string, delay?: number) => Promise<void>; dead: () => boolean; swap: () => Promise<void> }

/** SLASH: two slabs slam shut along the knife line, the word lands across the cut, the layer's part is thrown in, a blade goes through, both halves slip and fly. */
async function slash({ at, o, w, h, ang, L, face, art, words, narrow, first: T, go, dead, swap }: Show) {
  const line = slope(w, h, ang, null), H = halves(w, h, line, false), ln = Math.hypot(w, Math.tan(ang) * w), ww = ln * (narrow ? 0.92 : 0.74), wh = Math.min(h * (narrow ? 0.2 : 0.42), ww * 0.42), aw = narrow ? w * 0.72 : Math.min(w * 0.46, h * 0.86), deg = (-ang * 180) / Math.PI;
  const inside = (fill: string) => `<i class="mv-dots"></i><div class="mv-word" style="left:${narrow ? w * 0.04 : w * 0.05}px;top:${h / 2}px;width:${ww}px;height:${wh}px;transform-origin:${w / 2 - (narrow ? w * 0.04 : w * 0.05)}px 0;transform:rotate(${deg}deg) translateY(-50%)"><div class="mv-w">${wordSvg(L.word, face, ww, wh, fill)}</div></div><img class="mv-art" src="${art.url}" style="width:${aw}px;left:${narrow ? w * 0.2 : w - aw * 0.98}px;top:${narrow ? h * 0.06 : h * 0.5 - (aw * art.h) / art.w / 2 + h * 0.08}px"><span class="mv-hand" style="left:${w * 0.07}px;top:${h * (narrow ? 0.8 : 0.12)}px;rotate:${deg / 1.6}deg">${esc(words)}</span>`;
  at.innerHTML = `<div class="mv-half lo" style="clip-path:${poly(H.b)}">${inside("var(--mv-lo-ink)")}</div><div class="mv-half hi" style="clip-path:${poly(H.a)}">${inside("var(--mv-hi-ink)")}</div><i class="mv-blade" style="width:${ln * 1.2}px;transform:translate(-50%,-50%) rotate(${-ang}rad)"></i>`;
  o.box.append(at);
  const [lo, hi] = at.querySelectorAll(".mv-half"), c = Math.cos(ang) * ln * 1.3, s = -Math.sin(ang) * ln * 1.3, blade = at.querySelector(".mv-blade"), B = (blade as HTMLElement).style.transform;
  void go(blade, [{ transform: `${B} scaleX(0)` }, { transform: `${B} scaleX(0)` }], 1);
  at.querySelectorAll(".mv-w").forEach((e) => void go(e, [{ transform: "translateX(-16%) scale(1.5)", opacity: 0 }, { transform: "none", opacity: 1 }], T * 0.2, IN, T * 0.1));
  at.querySelectorAll(".mv-art").forEach((e) => void go(e, [{ transform: "translate(80%,-70%) rotate(38deg) scale(1.8)" }, { transform: "rotate(-9deg)" }], T * 0.24, IN, T * 0.16));
  at.querySelectorAll(".mv-hand").forEach((e) => void go(e, [{ opacity: 0 }, { opacity: 1 }], 1, "linear", T * 0.3));
  await Promise.all([go(hi, [{ transform: `translate(${-c}px,${-s}px)` }, { transform: "none" }], T * 0.17, IN), go(lo, [{ transform: `translate(${c}px,${s}px)` }, { transform: "none" }], T * 0.17, IN)]);
  if (dead()) return;
  await swap(); await go(at, [{ opacity: 1 }, { opacity: 1 }], T * 0.3);
  if (dead()) return;
  await go(blade, [{ transform: `${B} scaleX(0)` }, { transform: `${B} scaleX(1)` }], T * 0.07, "ease-in");
  const k = 0.02, n = Math.sin(ang) * h, m = Math.cos(ang) * h * 1.15;
  void go(blade, [{ transform: `${B} scaleX(1)` }, { transform: `${B} scaleX(1) scaleY(0)` }], T * 0.12);
  await Promise.all([go(hi, [{ transform: `translate(${c * k}px,${s * k}px)`, easing: OUT }, { transform: `translate(${c * 0.2 - n}px,${s * 0.2 - m}px) rotate(-3deg)` }], T * 0.32), go(lo, [{ transform: `translate(${-c * k}px,${-s * k}px)`, easing: OUT }, { transform: `translate(${-c * 0.2 + n}px,${-s * 0.2 + m}px) rotate(3deg)` }], T * 0.32)]);
}
/** POSTER: the layer's own bill slams onto the wall, hangs for a beat, and is ripped off to show the instruments under it. */
async function poster({ at, o, w, h, L, face, art, words, s, narrow, first: T, go, dead, swap }: Show) {
  const line = ripLine(w, h, w * 0.68, w * 0.36, hash(L.id)), H = halves(w, h, line, true), up = hash(L.id) % 2, top = narrow ? h * 0.16 : 0, wh = narrow ? h * 0.36 : h * 0.8, q = up ? ([[w * 0.01, wh * 0.26], [w * 0.99, wh * 0.02], [w * 0.995, wh * 0.86], [w * 0.01, wh * 0.98]] as const) : ([[w * 0.01, wh * 0.03], [w * 0.99, wh * 0.22], [w * 0.995, wh * 0.98], [w * 0.01, wh * 0.88]] as const), aw = narrow ? w * 0.74 : Math.min(w * 0.42, h * 0.72);
  const inside = `<i class="mv-dots"></i><div class="mv-word" style="left:0;top:${top}px;width:${w}px;height:${wh}px">${wordSvg(L.word, face, w, wh, s.ink, q, s.ghost, narrow ? 6 : 13)}</div><img class="mv-art" src="${art.url}" style="width:${aw}px;left:${narrow ? w * 0.18 : w * 0.56}px;top:${narrow ? h * 0.42 : h * 0.34}px"><span class="mv-hand" style="left:${w * 0.05}px;top:${h * (narrow ? 0.06 : 0.07)}px">${esc(words)}</span><ul class="mv-facts">${o.facts.map((f) => `<li><b>${esc(f.v)} <span>${esc(f.unit)}</span></b>${esc(f.label)}</li>`).join("")}</ul>`;
  at.style.setProperty("--stock", s.fill); at.style.setProperty("--on-stock", s.ink);
  at.innerHTML = ["b", "a"].map((k) => `<div class="mv-half bill" style="clip-path:${poly(H[k as "a" | "b"])}">${inside}<svg class="mv-lip" width="${w}" height="${h}"><polyline points="${line.map((p) => p.map((v) => v.toFixed(1)).join()).join(" ")}"/></svg></div>`).join("");
  o.box.append(at);
  const [b, a] = at.querySelectorAll(".mv-half"); at.classList.add("whole");
  await go(at, [{ transform: "translateY(-104%) rotate(-3deg)" }, { transform: "translateY(1.5%) rotate(.6deg)", offset: 0.75 }, { transform: "none" }], T * 0.26, "cubic-bezier(.3,.6,.3,1)");
  if (dead()) return;
  await swap(); await go(a, [{ opacity: 1 }, { opacity: 1 }], T * 0.3);
  if (dead()) return;
  at.classList.remove("whole");
  await Promise.all([go(a, [{ transform: "none" }, { transform: "translate(-1.2%,0) rotate(-.6deg)", offset: 0.22, easing: OUT }, { transform: `translate(${-w * 0.85}px,${h * 0.2}px) rotate(-9deg)` }], T * 0.42), go(b, [{ transform: "none" }, { transform: "translate(1.2%,0) rotate(.6deg)", offset: 0.22, easing: OUT }, { transform: `translate(${w * 0.85}px,${h * 0.28}px) rotate(10deg)` }], T * 0.42)]);
}
/** ZINE: the old page is torn in two along a ragged diagonal and a band with the word and the part slams through the gap. */
async function rip({ at, o, w, h, ang, L, face, art, words, narrow, first: T, go, dead, swap }: Show) {
  const ghost = o.view && still(o.view), line = slope(w, h, ang, hash(L.id)), H = halves(w, h, line, false), deg = (-ang * 180) / Math.PI, bh = Math.min(h * 0.34, narrow ? 170 : 330), bw = Math.hypot(w, h) * 1.15, ww = narrow ? w * 0.72 : w * 0.56, wh = bh * 0.62, aw = narrow ? w * 0.5 : Math.min(w * 0.36, h * 0.56), parts: HTMLElement[] = [];
  for (const k of ["b", "a"] as const) {
    const p = document.createElement("div"); p.className = "mv-half"; p.style.clipPath = poly(H[k]);
    p.append(ghost ? (k === "a" ? ghost : (ghost.cloneNode(true) as HTMLElement)) : Object.assign(document.createElement("div"), { className: "mv-blank" }));
    if (k === "b" && ghost) copyPixels(ghost, p);
    p.insertAdjacentHTML("beforeend", `<svg class="mv-lip" width="${w}" height="${h}"><polyline points="${line.map((q) => q.map((v) => v.toFixed(1)).join()).join(" ")}"/></svg>`);
    at.append(p); parts.push(p);
  }
  at.insertAdjacentHTML("beforeend", `<div class="mv-band" style="left:${w / 2 - bw / 2}px;top:${h / 2 - bh / 2}px;width:${bw}px;height:${bh}px;rotate:${deg}deg"><i></i><div class="mv-word" style="left:${bw / 2 - w * (narrow ? 0.46 : 0.45)}px;top:${bh * 0.19}px;width:${ww}px;height:${wh}px">${wordSvg(L.word, face, ww, wh, "var(--on-shard)")}</div><span class="mv-hand" style="left:${bw / 2 - w * 0.44}px;top:${-bh * 0.2}px">${esc(words)}</span><img class="mv-art" src="${art.url}" style="width:${aw}px;left:${bw / 2 + w * (narrow ? 0.12 : 0.13)}px;top:${bh / 2 - (aw * art.h) / art.w / 2}px"></div>`);
  o.box.append(at);
  const band = at.querySelector(".mv-band"), [b, a] = parts, c = Math.cos(ang), n = Math.sin(ang);
  void go(band, [{ transform: "translateX(-110%)" }, { transform: "translateX(-110%)" }], 1);
  await frame(); if (dead()) return;
  await swap(); if (dead()) return;
  void go(a, [{ transform: "none" }, { transform: `translate(${-n * 26}px,${-c * bh * 0.46}px) rotate(-1.6deg)`, offset: 0.45 }, { transform: `translate(${-n * 40}px,${-c * bh * 0.5}px) rotate(-2deg)`, offset: 0.62, easing: OUT }, { transform: `translate(${-n * h}px,${-c * h * 1.1}px) rotate(-7deg)` }], T * 0.95, SNAP);
  void go(b, [{ transform: "none" }, { transform: `translate(${n * 26}px,${c * bh * 0.46}px) rotate(1.4deg)`, offset: 0.45 }, { transform: `translate(${n * 40}px,${c * bh * 0.5}px) rotate(2deg)`, offset: 0.62, easing: OUT }, { transform: `translate(${n * h}px,${c * h * 1.1}px) rotate(6deg)` }], T * 0.95, SNAP);
  void go(at.querySelector(".mv-art"), [{ transform: "translate(-160%,20%) rotate(-30deg)" }, { transform: "rotate(6deg)" }], T * 0.3, IN, T * 0.12);
  await go(band, [{ transform: "translateX(-110%)", easing: IN }, { transform: "none", offset: 0.34 }, { transform: "translateX(1.2%)", offset: 0.66, easing: OUT }, { transform: "translateX(112%)" }], T);
}
