/** Small pieces both views share. */
import { useEffect, useRef, type ReactNode } from "react";
import { calm, CheckLine, clock, isOver, layersOf, num, Slider, sortChecks, useCommentable, useDesign, useEntity, type LayerId } from "../../kit";

/** Says whether a number is being worked out here and now or came with the build. */
export function Origin({ live, children }: { live?: boolean; children?: ReactNode }) {
  const { manifest } = useDesign();
  return <span className={`mo-origin ${live ? "live" : ""}`}>{live ? "Live in this tab" : `From the build${manifest?.created ? `, ${clock(manifest.created)}` : ""}`}{children && <>. {children}</>}</span>;
}
export function Head({ title, live, children, note }: { title: string; live?: boolean; children?: ReactNode; note?: ReactNode }) {
  return <header><div className="mo-head"><h2 className="k-h2">{title}</h2><Origin live={live}>{note}</Origin></div>{children}</header>;
}
/** What fails on this layer or is past its own limit, before anything else on the page. Neither: nothing shown. */
export function Concerns({ layer }: { layer: LayerId }) {
  const { manifest } = useDesign(), bad = sortChecks((manifest?.checks ?? []).filter((c) => (c.status === "fail" || isOver(c)) && layersOf(c).includes(layer)));
  return bad.length ? <section className="mo-concern" data-tone={bad.some((c) => c.status === "fail") ? "fail" : "warn"} aria-label="Checks of this layer that fail or are over their limit">{bad.map((c) => <CheckLine key={c.id} c={c} />)}</section> : null;
}
export function Seg<T extends string>({ value, of, onPick, label }: { value: T; of: { id: T; name: string; off?: string }[]; onPick: (v: T) => void; label: string }) {
  return <div className="k-seg" role="group" aria-label={label}>{of.map((o) => <button key={o.id} type="button" aria-pressed={value === o.id} disabled={!!o.off} title={o.off} onClick={() => onPick(o.id)}>{o.name}</button>)}</div>;
}
/** A slider for a thing the pipeline knows: its name talks, its value says how far it is from the data sheet. */
export function Knob({ entity, name, value, min, max, step, show, note, onChange, mark }: { entity: string; name: string; value: number; min: number; max: number; step: number; show: string; note?: ReactNode; onChange: (v: number) => void; mark?: number }) {
  const e = useEntity(entity);
  return (
    <div className="mo-knob" data-entity={entity} data-selected={e.selected || undefined}>
      <button type="button" className="fig-name mo-knob-n" data-selected={e.selected || undefined} onClick={() => e.select()} title={`Talk about ${e.title}`}><b>{name}</b></button>
      <output className="k-num">{show}</output>
      <span className="mo-knob-s">{mark != null && <i style={{ left: `calc(6px + (100% - 12px) * ${(mark - min) / (max - min)})` }} />}<Slider value={value} min={min} max={max} step={step} onChange={onChange} label={name} /></span>
      {note && <span className="k-note">{note}</span>}
    </div>
  );
}
/** Text that changes many times a second, written past React. */
export function Fast({ read, every = 70, className, on }: { read: () => string; every?: number; className?: string; on?: (f: () => void) => () => void }) {
  const el = useRef<HTMLSpanElement>(null), get = useRef(read);
  get.current = read;
  useEffect(() => {
    const put = () => { const t = get.current(); if (el.current && el.current.textContent !== t) el.current.textContent = t; };
    put();
    if (on) return on(put);
    const i = setInterval(put, every);
    return () => clearInterval(i);
  }, [every, on]);
  return <span ref={el} className={className} />;
}
/** A table row that can be talked about. */
export function Row({ entity, className = "", children }: { entity: string; className?: string; children: ReactNode }) {
  const { props } = useCommentable(entity);
  return <tr {...props} className={`mo-tr ${className}`}>{children}</tr>;
}
/** Bring a place on the page into view, without a ride for people who do not want one. */
export const bring = (id: string) => document.getElementById(id)?.scrollIntoView({ behavior: calm() ? "auto" : "smooth", block: "start" });

// ------------------------------------------------------------------ canvases take their colours and their letters from the page, like everything else
/** Changes whenever the page looks different: skin, theme or Quiet. */
export const lookStamp = () => { const h = document.documentElement.dataset; return `${h.skin}/${h.theme}/${"quiet" in h}/${matchMedia("(prefers-color-scheme: dark)").matches}`; };
export interface Ink { is(name: string): string; font(weight: number, px: number): string }
const pots = new WeakMap<HTMLElement, { at: string; ink: Ink }>();
/** The page's colours for a canvas: ink("s1"). Read again only when the look changes. The canvas needs `font-family: var(--text)` in its CSS. */
export function inkFor(el: HTMLElement): Ink {
  const at = lookStamp(), old = pots.get(el); if (old?.at === at) return old.ink;
  const css = getComputedStyle(el), known = new Map<string, string>(), family = css.fontFamily;
  const ink: Ink = { is: (n) => { let v = known.get(n); if (v == null) known.set(n, (v = css.getPropertyValue(`--${n}`).trim())); return v; }, font: (w, px) => `${w} ${px}px ${family}` };
  pots.set(el, { at, ink });
  return ink;
}
/** Size a canvas to its box at the screen's sharpness and hand out a clean context in CSS pixels. */
export function sheetOf(cv: HTMLCanvasElement): [CanvasRenderingContext2D, number, number] {
  const w = cv.clientWidth, h = cv.clientHeight, dpr = Math.min(2, devicePixelRatio || 1), g = cv.getContext("2d")!;
  if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); }
  g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, w, h);
  return [g, w, h];
}
/** Angles this small are read in thousandths of a radian: 16 mrad is 3 mm at the end of a 200 mm arm. */
export const mrad = (rad: number, d?: number) => { const v = rad * 1e3; return `${d == null ? num(v) : v.toFixed(d).replace("-", "−")} mrad`; };
