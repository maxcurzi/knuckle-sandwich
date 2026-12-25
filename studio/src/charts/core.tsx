/** Shared chart machinery: size, scales, ticks, frame with legend and table twin, tooltip, comment pins. */
import { useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode, type RefObject } from "react";
import { num, unitText } from "../data/format";
import { useThreads } from "../data/store";
import { select, useEntity } from "../pair/entity";
import { TalkMark } from "../pair/Commentable";
import "./charts.css";

/** Fixed order. A series keeps its colour when others are switched off, so pass `slot` when the set can change. */
export const SERIES = ["var(--s1)", "var(--s2)", "var(--s3)", "var(--s4)", "var(--s5)", "var(--s6)"] as const;
export const seriesColor = (slot: number) => SERIES[slot] ?? "var(--quiet)";

export function useSize<T extends HTMLElement>(): [RefObject<T | null>, number, number] {
  const ref = useRef<T | null>(null);
  const [size, setSize] = useState<[number, number]>([0, 0]);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setSize((s) => (s[0] === el.clientWidth && s[1] === el.clientHeight ? s : [el.clientWidth, el.clientHeight])));
    ro.observe(el);
    setSize([el.clientWidth, el.clientHeight]);
    return () => ro.disconnect();
  }, []);
  return [ref, size[0], size[1]];
}

// ------------------------------------------------------------------ scales
export interface Scale { (v: number): number; invert(p: number): number; ticks: number[]; domain: [number, number]; log: boolean }
export function niceStep(span: number, n: number) {
  const raw = span / Math.max(1, n), p = 10 ** Math.floor(Math.log10(raw)), f = raw / p;
  return (f < 1.5 ? 1 : f < 3.5 ? 2 : f < 7.5 ? 5 : 10) * p;
}
export function linear(d0: number, d1: number, r0: number, r1: number, n = 5, nice = true): Scale {
  if (d0 === d1) { d0 -= Math.abs(d0) * 0.1 || 1; d1 += Math.abs(d1) * 0.1 || 1; }
  const step = niceStep(d1 - d0, n);
  if (nice) { d0 = Math.floor(d0 / step + 1e-9) * step; d1 = Math.ceil(d1 / step - 1e-9) * step; }
  const ticks: number[] = [];
  for (let k = Math.ceil(d0 / step - 1e-9); k * step <= d1 + step * 1e-6; k++) ticks.push(Math.abs(k * step) < step * 1e-9 ? 0 : Number((k * step).toPrecision(12)));
  const f = ((v: number) => r0 + ((v - d0) / (d1 - d0)) * (r1 - r0)) as Scale;
  f.invert = (p) => d0 + ((p - r0) / (r1 - r0)) * (d1 - d0);
  f.ticks = ticks; f.domain = [d0, d1]; f.log = false;
  return f;
}
export function logScale(d0: number, d1: number, r0: number, r1: number): Scale {
  const a = Math.log10(Math.max(d0, 1e-12)), b = Math.log10(Math.max(d1, d0 * 1.0001));
  const f = ((v: number) => r0 + ((Math.log10(Math.max(v, 1e-12)) - a) / (b - a)) * (r1 - r0)) as Scale;
  f.invert = (p) => 10 ** (a + ((p - r0) / (r1 - r0)) * (b - a));
  f.ticks = [];
  for (let e = Math.ceil(a - 1e-9); e <= b + 1e-9; e++) f.ticks.push(10 ** e);
  if (f.ticks.length < 2) for (const m of [2, 5]) for (let e = Math.floor(a); e <= b; e++) { const t = m * 10 ** e; if (t >= d0 && t <= d1) f.ticks.push(t); }
  f.ticks.sort((x, y) => x - y);
  f.domain = [d0, d1]; f.log = true;
  return f;
}
/** Ticks for an axis that has to be readable at any moment, so never fewer than two labels: the step gets finer until there are two. */
export function twoTicks(d0: number, d1: number, r0: number, r1: number, n: number): Scale {
  let s = linear(d0, d1, r0, r1, n, false);
  for (let k = 0; k < 4 && s.ticks.length < 2; k++) s = linear(d0, d1, r0, r1, (n *= 1.7), false);
  return s;
}
export function extent(...arrays: ArrayLike<number>[]): [number, number] {
  let a = Infinity, b = -Infinity;
  for (const xs of arrays) for (let i = 0; i < xs.length; i++) { const v = xs[i]; if (v < a) a = v; if (v > b) b = v; }
  return a > b ? [0, 1] : [a, b];
}
/** Index of the nearest value in a sorted array. */
export function nearest(xs: ArrayLike<number>, v: number) {
  let lo = 0, hi = xs.length - 1;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (xs[m] < v) lo = m; else hi = m; }
  return Math.abs(xs[lo] - v) <= Math.abs((xs[hi] ?? Infinity) - v) ? lo : hi;
}
/** SVG path, thinned to the lowest and highest value per pixel column so long runs stay fast and keep their spikes. */
export function linePath(xs: ArrayLike<number>, ys: ArrayLike<number>, sx: Scale, sy: Scale): string {
  const n = Math.min(xs.length, ys.length), out: string[] = [];
  let pen = false;
  const put = (x: number, y: number) => { out.push(`${pen ? "L" : "M"}${x.toFixed(1)} ${y.toFixed(1)}`); pen = true; };
  if (n < 1500) {
    for (let i = 0; i < n; i++) { if (!Number.isFinite(ys[i])) { pen = false; continue; } put(sx(xs[i]), sy(ys[i])); }
    return out.join("");
  }
  let col = NaN, lo = 0, hi = 0, loI = 0, hiI = 0;
  const flush = () => { if (Number.isNaN(col)) return; const a = loI < hiI ? lo : hi, b = loI < hiI ? hi : lo; put(col, sy(a)); if (a !== b) put(col, sy(b)); };
  for (let i = 0; i < n; i++) {
    const y = ys[i]; if (!Number.isFinite(y)) continue;
    const c = Math.round(sx(xs[i]));
    if (c !== col) { flush(); col = c; lo = hi = y; loI = hiI = i; }
    else { if (y < lo) { lo = y; loI = i; } if (y > hi) { hi = y; hiI = i; } }
  }
  flush();
  return out.join("");
}

// ------------------------------------------------------------------ frame
export interface TableData { head: { label: string; unit?: string }[]; rows: (string | number | null)[][] }
interface FigureProps {
  /** entity id of the plot, e.g. "plot:bode.velocity": makes title and points commentable */
  entity?: string;
  title: ReactNode; sub?: ReactNode;
  /** two or more entries always show; a single series needs none */
  legend?: { name: string; color: string; mark?: "line" | "dot" | "bar" }[];
  /** the same data as a table: every value must be reachable without hovering */
  table?: () => TableData;
  tools?: ReactNode; children: ReactNode; className?: string; style?: CSSProperties;
}
export function Figure({ entity, title, sub, legend, table, tools, children, className = "", style }: FigureProps) {
  const [asTable, setAsTable] = useState(false);
  return (
    <figure className={`fig ${className}`} style={style} data-entity={entity}>
      <figcaption>
        <div className="fig-t">{entity ? <FigTitle entity={entity}>{title}</FigTitle> : <b>{title}</b>}{sub && <span className="k-note">{sub}</span>}</div>
        <div className="fig-tools">{tools}{table && <button className="fig-btn" aria-pressed={asTable} onClick={() => setAsTable(!asTable)}>{asTable ? "Plot" : "Table"}</button>}</div>
      </figcaption>
      {legend && legend.length > 1 && !asTable && (
        <ul className="fig-legend">{legend.map((l) => <li key={l.name}><i className={l.mark ?? "line"} style={{ background: l.color }} />{l.name}</li>)}</ul>
      )}
      {asTable && table ? <DataTable data={table()} /> : children}
    </figure>
  );
}
function FigTitle({ entity, children }: { entity: string; children: ReactNode }) {
  const e = useEntity(entity);
  return <button className="fig-name" data-selected={e.selected || undefined} onClick={() => e.select()} title="Talk about this plot"><b>{children}</b>{e.open > 0 && <TalkMark count={e.open} />}</button>;
}
export function DataTable({ data, max = 200 }: { data: TableData; max?: number }) {
  const [copied, setCopied] = useState("");
  const n = data.rows.length, step = Math.max(1, Math.ceil(n / max));
  const rows = useMemo(() => data.rows.filter((_, i) => i % step === 0 || i === n - 1), [data, step, n]);
  const csv = () => [data.head.map((h) => `"${h.label}${h.unit ? ` (${unitText(h.unit)})` : ""}"`).join(","), ...data.rows.map((r) => r.map((v) => (typeof v === "string" ? `"${v.replace(/"/g, '""')}"` : v ?? "")).join(","))].join("\n");
  return (
    <div className="fig-table">
      <div className="k-scroll k-scrollbar"><table className="k-table">
        <thead><tr>{data.head.map((h, i) => <th key={i} className={typeof data.rows[0]?.[i] === "number" ? "n" : undefined}>{h.label}{h.unit && <span className="k-note"> {unitText(h.unit)}</span>}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => <tr key={i}>{r.map((v, j) => <td key={j} className={typeof v === "number" ? "n" : undefined}>{typeof v === "number" ? num(v) : v ?? "–"}</td>)}</tr>)}</tbody>
      </table></div>
      <p className="k-note">{step > 1 ? `Every ${step}th row of ${n} shown. ` : ""}<button className="k-link" onClick={() => navigator.clipboard.writeText(csv()).then(() => setCopied("Copied"), () => setCopied("The browser did not allow copying"))}>Copy all as CSV</button> {copied}</p>
    </div>
  );
}

// ------------------------------------------------------------------ tooltip and pins
export interface TipRow { name: string; text: string; color?: string }
export function Tip({ x, y, w, title, rows, action }: { x: number; y: number; w: number; title?: ReactNode; rows: TipRow[]; action?: ReactNode }) {
  const right = x > w * 0.58;
  return (
    <div className="tip" style={{ left: right ? undefined : x + 14, right: right ? w - x + 14 : undefined, top: Math.max(0, y - 10), pointerEvents: action ? "auto" : "none" }}>
      {title && <div className="tip-t">{title}</div>}
      {rows.map((r) => <div className="tip-r" key={r.name}>{r.color && <i style={{ background: r.color }} />}<b>{r.text}</b><span>{r.name}</span></div>)}
      {action}
    </div>
  );
}
/** Threads that are pinned to a spot on this plot. */
export function usePlotPins(entity?: string) {
  const threads = useThreads();
  return useMemo(() => (entity ? threads.filter((t) => t.entity === entity && t.anchor.plot && t.status !== "resolved").map((t) => ({ id: t.id, x: t.anchor.plot![0], y: t.anchor.plot![1], n: t.messages.length })) : []), [threads, entity]);
}
export function Pin({ x, y, n, live, onClick, label }: { x: number; y: number; n?: number; live?: boolean; onClick?: () => void; label: string }) {
  return <button data-own-click className={`pin ${live ? "live" : ""}`} style={{ left: x, top: y }} onClick={(e) => { e.stopPropagation(); onClick?.(); }} aria-label={label}>{n ?? "+"}</button>;
}
export const pinTo = (entity: string, x: number, y: number) => select(entity, { plot: [Number(x.toPrecision(5)), Number(y.toPrecision(5))] });
