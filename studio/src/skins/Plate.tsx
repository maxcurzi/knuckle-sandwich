/** A piece of paper in the skin's own cut. Roles say what it is for; what it looks like is the skin's business. Text on it is always level. */
import { createElement, useLayoutEffect, useRef, type CSSProperties, type HTMLAttributes, type ReactNode } from "react";
import { cutSheet, d } from "./engine/paper";
import { hash } from "./engine/seed";
import { useLook } from "./look";
import type { Cut, PlateRole, Tone } from "./types";

const NS = "http://www.w3.org/2000/svg";
interface Paper { cut: Cut; seed: number; w: number; h: number; svg: SVGSVGElement }
const papers = new WeakMap<Element, Paper>();
const watch = new ResizeObserver((es) => { for (const e of es) draw(e.target as HTMLElement); });
function draw(el: HTMLElement, force = false) {
  const p = papers.get(el);
  if (!p) return;
  const w = el.offsetWidth, h = el.offsetHeight;
  if (!w || !h || (!force && w === p.w && h === p.h)) return;
  p.w = w; p.h = h;
  const s = cutSheet(w, h, p.cut, p.seed), face = d(s.face), core = s.core ? d(s.core) : face, [x, y] = p.cut.shadow ?? [0, 0];
  p.svg.innerHTML = `${x || y ? `<path class="pp-sh" d="${core}" transform="translate(${x} ${y})"/>` : ""}${s.core ? `<path class="pp-co" d="${core}"/>` : ""}<path class="pp-fa" d="${face}"/>`;
}
/** Paper behind any element. Returns a ref; the element needs the class "pp". */
export function usePaper<T extends HTMLElement>(role: PlateRole, seed = 1, over?: Partial<Cut>) {
  const ref = useRef<T | null>(null), base = useLook((s) => s.skin.plates[role]), quiet = useLook((s) => s.quiet), key = JSON.stringify(over ?? 0);
  useLayoutEffect(() => {
    const el = ref.current; if (!el) return;
    const full: Cut = { ...base, ...over };
    // quiet: the same paper, trimmed straight
    const cut: Cut = quiet ? { ...full, edges: full.edges.replace(/t/g, "c"), lean: full.lean?.map((v) => v * 0.35) as unknown as Cut["lean"], slant: full.slant && [full.slant[0] * 0.35, full.slant[1] * 0.35, full.slant[2] * 0.35], shadow: undefined } : full;
    let p = papers.get(el);
    if (!p || p.svg.parentNode !== el) { const svg = document.createElementNS(NS, "svg"); svg.setAttribute("class", "pp-bg"); svg.setAttribute("aria-hidden", "true"); el.prepend(svg); p = { cut, seed, w: 0, h: 0, svg }; papers.set(el, p); }
    p.cut = cut; p.seed = seed;
    draw(el, true); watch.observe(el);
  }, [base, quiet, seed, key]);
  useLayoutEffect(() => { const el = ref.current; return () => { if (el) { watch.unobserve(el); papers.get(el)?.svg.remove(); papers.delete(el); } }; }, []);
  return ref;
}

export interface PlateProps extends Omit<HTMLAttributes<HTMLElement>, "role"> {
  /** sheet: anything to read or measure from. note: words somebody wrote. shout: one result, with a tone. talk: conversation. card: a proposal or a boxed detail.
   *  dark: the loud opposite of the page. tag: a small label. */
  role?: Exclude<PlateRole, "side" | "head" | "blade">;
  /** only for role "shout": which kind of result it is */
  tone?: Tone | "unknown";
  as?: "div" | "section" | "article" | "aside" | "header" | "li" | "button" | "span" | "form";
  /** aria role, since `role` is taken */
  aria?: string;
  seed?: number | string; cut?: Partial<Cut>; hold?: boolean;
  children?: ReactNode; className?: string; style?: CSSProperties; type?: "button"; disabled?: boolean;
}
export function Plate({ role = "sheet", tone, as = "div", aria, seed = 1, cut, hold = true, className = "", children, ...rest }: PlateProps) {
  const ref = usePaper<HTMLElement>(role, typeof seed === "string" ? hash(seed) : seed, cut), look = useLook((s) => s.skin.plates[role]);
  const t = tone === "unknown" ? "warn" : tone;
  return createElement(as, { ...rest, ref, role: aria, type: as === "button" ? "button" : undefined, className: `pp pp-${role} ${t ? `tone-${t}` : ""} ${className}` }, hold && look.hold && look.hold !== "none" ? <i key="_hold" className={`pp-${look.hold}`} aria-hidden="true" /> : null, children);
}
