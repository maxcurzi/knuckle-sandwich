/** Lettering: a word pulled into its place, and a name cut letter by letter out of other people's paper. */
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { hash, rng } from "./engine/seed";
import { measure, measured, onto, setWord, type Quad } from "./engine/type";
import { useLook } from "./look";
import type { Face } from "./types";

export interface WordProps {
  text: string; face: Face; w: number; h: number;
  /** four corners inside w x h; without it the word stays straight */
  quad?: Quad;
  /** a second plate printed off register: colour and offset in px */
  ghost?: string; off?: readonly [number, number];
  /** hold the word at the left even if it does not fill the width */
  pull?: number; push?: number; className?: string; style?: CSSProperties;
}
const warned = new Set<string>();
export function Word({ text, face, w, h, quad, ghost, off = [3, 3], pull, push, className = "", style }: WordProps) {
  const T = text.toUpperCase(), [, again] = useState(0), m = measured(face, T);
  useEffect(() => { let on = true; if (!m) void measure(face, T).then(() => on && again((n) => n + 1)).catch((e) => { if (!warned.has(T)) { warned.add(T); console.warn("lettering", T, e); } }); return () => { on = false; }; }, [face, T]);
  if (w < 6 || h < 5) return null;
  if (!m) return <svg className={`word ${className}`} width={w} height={h} style={style} aria-hidden="true" />;
  const s = setWord(m, face, w, h, pull, quad ? 99 : push), base = face.stretch === "fit" ? (h + s.size * m.up * s.sy) / 2 : m.up * s.size;
  const t = `translate(${(-m.left * s.size * s.sx).toFixed(2)} ${base.toFixed(2)}) scale(${s.sx.toFixed(4)} ${s.sy.toFixed(4)})`;
  const font: CSSProperties = { fontFamily: `"${face.family}", "Arial Black", sans-serif`, fontWeight: face.weight ?? 400, fontStyle: face.italic ? "italic" : undefined, fontStretch: `${s.stretch}%`, fontSize: s.size, letterSpacing: face.track ? `${face.track}em` : undefined };
  return (
    <svg className={`word ${className}`} width={w} height={h} viewBox={`0 0 ${w} ${h}`} aria-hidden="true" style={{ ...style, ...(quad ? { transform: onto(w, h, quad), transformOrigin: "0 0" } : null) }}>
      {ghost && <text className="word-ghost" transform={`translate(${off[0]} ${off[1]}) ${t}`} style={{ ...font, fill: ghost }}>{T}</text>}
      <text transform={t} style={font}>{T}</text>
    </svg>
  );
}

const SNIP = ["polygon(4% 6%,97% 0,100% 95%,0 100%)", "polygon(0 0,100% 8%,93% 100%,5% 93%)", "polygon(7% 0,100% 4%,96% 92%,0 100%)", "polygon(0 9%,92% 0,100% 100%,3% 96%)", "polygon(3% 0,100% 0,97% 100%,0 90%)"];
/** The name a person gave the joint. Set in the skin's way, always fitted to the width it gets. The real heading next to it is for reading. */
export function JointName({ name, className = "", max = 150 }: { name: string; className?: string; max?: number }) {
  const look = useLook((s) => s.skin.lettering.name), box = useRef<HTMLSpanElement>(null), [em, setEm] = useState(40);
  const words = useMemo(() => name.trim().split(/\s+/).slice(0, 5), [name]);
  const lines = useMemo(() => { const out: string[] = []; for (const w of words) if (out.length && out[out.length - 1].length + w.length < 5) out[out.length - 1] += ` ${w}`; else out.push(w); return out.slice(0, 4); }, [words]);
  // fit the longest line to the box; a short last line is allowed to shout
  useLayoutEffect(() => {
    const el = box.current; if (!el) return;
    let live = true;
    const fit = () => { if (!live || !el.clientWidth) return; const now = parseFloat(getComputedStyle(el).fontSize), wide = Math.max(...[...el.children].map((c) => (c as HTMLElement).scrollWidth)); if (wide > 4) setEm((v) => { const n = Math.min(max, Math.max(16, (now * el.clientWidth * 0.97) / wide)); return Math.abs(n - v) < 0.6 ? v : n; }); };
    fit(); void document.fonts.ready.then(fit);
    const ro = new ResizeObserver(fit); ro.observe(el);
    return () => { live = false; ro.disconnect(); };
  }, [lines, look, max, em]);
  return (
    <span className={`jname ${look.kind} ${className}`} ref={box} style={{ fontSize: em }} aria-hidden="true">
      {lines.map((l, i) => <span key={i} className="jname-l" style={{ rotate: `${look.tilt * (i % 2 ? 0.55 : 1)}deg`, ...(i && l.length <= 4 && lines[0].length > 4 ? { fontSize: "1.55em" } : null) }}>
        {look.kind === "block" ? <span className="jname-b" data-t={l.toUpperCase()} style={faceCss(look.faces[0].face)}>{l.toUpperCase()}</span> : <Letters text={l.toUpperCase()} seed={hash(name) + i * 31} />}
      </span>)}
    </span>
  );
}
const faceCss = (f: Face): CSSProperties => ({ fontFamily: `"${f.family}", "Arial Black", sans-serif`, fontWeight: f.weight ?? 400, fontStyle: f.italic ? "italic" : undefined, fontStretch: typeof f.stretch === "number" ? `${f.stretch}%` : undefined });
function Letters({ text, seed }: { text: string; seed: number }) {
  const { faces, papers } = useLook((s) => s.skin.lettering.name);
  return useMemo(() => {
    const r = rng(seed); let f0 = -1, p0 = -1;
    const pick = (n: number, not: number) => { let k; do k = (r() * n) | 0; while (k === not && n > 1); return k; };
    return <>{[...text].map((c, i) => {
      if (c === " ") return <span key={i} style={{ width: ".3em" }} />;
      const f = faces[(f0 = pick(faces.length, f0))], p = papers[(p0 = pick(papers.length, p0))], snip = SNIP[(r() * SNIP.length) | 0], rot = (r() - 0.5) * 11, dy = (r() - 0.5) * 0.14;
      return <span key={i} className="chip" style={{ rotate: `${rot.toFixed(1)}deg`, translate: `0 ${dy.toFixed(3)}em`, zIndex: i % 3 }}>
        <i className={p.pattern ?? ""} style={{ background: p.pattern ? undefined : p.fill, ["--chip" as string]: p.fill, color: p.ink, clipPath: snip, fontSize: `${(f.scale * (0.94 + r() * 0.16)).toFixed(2)}em`, ...faceCss(f.face) }}>{c}</i>
      </span>;
    })}</>;
  }, [text, seed, faces, papers]);
}
