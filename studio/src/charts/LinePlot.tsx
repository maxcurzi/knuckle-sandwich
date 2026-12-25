/** Lines over a shared x: time histories, sweeps, learning curves, Bode panels. Hover reads every series; click pins a comment. */
import { useMemo, useState, type ReactNode } from "react";
import { num, unitText } from "../data/format";
import { useStore } from "../data/store";
import { extent, Figure, linear, linePath, logScale, nearest, Pin, pinTo, seriesColor, Tip, usePlotPins, useSize, type Scale } from "./core";
import { useSelected } from "../pair/entity";

export interface LineSeries {
  name: string; y: ArrayLike<number>;
  /** colour slot 0..5; defaults to the position in the list. Set it when series can be switched off. */
  slot?: number;
  /** grey and thinner: a reference, a command, a previous version */
  quiet?: boolean;
}
export interface Mark { x?: number; y?: number; label?: string }
export interface Axis { label?: string; unit?: string; log?: boolean; domain?: [number, number]; ticks?: number[] }
export interface LinePlotProps {
  entity?: string; title?: ReactNode; sub?: ReactNode;
  x: ArrayLike<number>; xAxis?: Axis; yAxis?: Axis;
  series: LineSeries[]; marks?: Mark[];
  height?: number;
  /** a thin wash under a single series */
  area?: boolean;
  /** show a dot on every point (sweeps with few points) */
  dots?: boolean;
  /** share the crosshair between panels */
  cursor?: number | null; onCursor?: (i: number | null) => void;
  /** which plane of a two-panel figure the comment pins belong to */
  pins?: boolean; hideX?: boolean;
  bare?: boolean;
}
export const colorOf = (s: Pick<LineSeries, "slot" | "quiet">, i: number) => (s.quiet ? "var(--quiet)" : seriesColor(s.slot ?? i));

export function LinePlot(p: LinePlotProps) {
  const body = <LineBody {...p} />;
  if (p.bare) return body;
  return (
    <Figure entity={p.entity} title={p.title ?? ""} sub={p.sub} legend={p.series.map((s, i) => ({ name: s.name, color: colorOf(s, i) }))}
      table={() => ({ head: [{ label: p.xAxis?.label ?? "x", unit: p.xAxis?.unit }, ...p.series.map((s) => ({ label: s.name, unit: p.yAxis?.unit }))], rows: Array.from(p.x, (v, i) => [v, ...p.series.map((s) => s.y[i] ?? null)]) })}>
      {body}
    </Figure>
  );
}

let clips = 0;
export function LineBody({ entity, x, xAxis = {}, yAxis = {}, series, marks = [], height = 220, area, dots, cursor, onCursor, pins = true, hideX }: LinePlotProps) {
  const [ref, w] = useSize<HTMLDivElement>();
  const [clip] = useState(() => `kp${++clips}`);
  const [own, setOwn] = useState<number | null>(null);
  const [touch, setTouch] = useState(false);
  const at = cursor !== undefined ? cursor : own;
  const move = (i: number | null) => { setOwn(i); onCursor?.(i); };
  const placed = usePlotPins(pins ? entity : undefined);
  const sel = useSelected();
  const anchor = useStore((s) => s.anchor);

  const L = 46, R = 14, T = 20, B = hideX ? 8 : 30, H = height;
  const g = useMemo(() => {
    if (!w) return null;
    const [x0, x1] = xAxis.domain ?? extent(x);
    const sx: Scale = xAxis.log ? logScale(x0, x1, L, w - R) : linear(x0, x1, L, w - R, Math.max(3, Math.floor(w / 90)), false);
    let [y0, y1] = yAxis.domain ?? extent(...series.map((s) => s.y), marks.flatMap((m) => (m.y != null && m.x == null ? [m.y] : [])));
    if (!yAxis.domain && !yAxis.log) { const pad = (y1 - y0) * 0.05 || 0.5; y0 = y0 >= 0 && y0 < (y1 - y0) ? 0 : y0 - pad; y1 += pad; }
    const sy: Scale = yAxis.log ? logScale(y0, y1, H - B, T) : linear(y0, y1, H - B, T, Math.max(3, Math.floor(H / 48)), !yAxis.domain);
    return { sx, sy, paths: series.map((s) => linePath(x, s.y, sx, sy)) };
  }, [w, H, B, x, series, xAxis.log, xAxis.domain?.[0], xAxis.domain?.[1], yAxis.log, yAxis.domain?.[0], yAxis.domain?.[1], marks]);

  const idx = (e: { clientX: number }) => { const r = ref.current!.getBoundingClientRect(); return g ? nearest(x, g.sx.invert(e.clientX - r.left)) : null; };
  const yTicks = yAxis.ticks ?? g?.sy.ticks ?? [];
  const main = series.findIndex((s) => !s.quiet);
  const pinAt = (i: number) => entity && pinTo(entity, x[i], series[Math.max(0, main)].y[i]);
  const live = entity && sel === entity && anchor.plot && pins ? anchor.plot : null;
  // direct labels only while the line ends stay apart
  const ends = g ? series.map((s, i) => ({ s, i, y: g.sy(s.y[Math.min(s.y.length, x.length) - 1] ?? 0) })) : [];
  const roomy = series.length > 1 && series.length <= 4 && ends.every((a) => ends.every((b) => a === b || Math.abs(a.y - b.y) > 15));

  return (
    <div ref={ref} className={`plot ${entity ? "pick" : ""}`} style={{ height: H }} tabIndex={entity ? 0 : undefined} role="group" aria-label={`${series.map((s) => s.name).join(", ")} against ${xAxis.label ?? "x"}. Arrow keys read values, Enter comments.`}
      onPointerMove={(e) => { if (e.pointerType !== "touch") { setTouch(false); move(idx(e)); } }}
      onPointerDown={(e) => { if (e.pointerType === "touch") { setTouch(true); move(idx(e)); } }}
      onPointerLeave={(e) => { if (e.pointerType !== "touch") move(null); }}
      onBlur={() => { if (!touch) move(null); }}
      onClick={(e) => { if (touch || (e.target as Element).closest("button")) return; /* where the click is, not where the last move was read: on a busy page that may still be under way */ const i = idx(e) ?? at; if (i != null) pinAt(i); }}
      onKeyDown={(e) => {
        const n = x.length, d = e.shiftKey ? Math.ceil(n / 20) : 1;
        if (e.key === "ArrowRight") { e.preventDefault(); move(Math.min(n - 1, (at ?? -1) + d)); }
        else if (e.key === "ArrowLeft") { e.preventDefault(); move(Math.max(0, (at ?? n) - d)); }
        else if (e.key === "Enter" && at != null) pinAt(at);
      }}>
      {g && <svg width={w} height={H} aria-hidden="true">
        {yTicks.map((t) => <g key={t}><line className="g" x1={L} x2={w - R} y1={g.sy(t)} y2={g.sy(t)} /><text x={L - 7} y={g.sy(t) + 4} textAnchor="end">{num(t)}</text></g>)}
        {g.sx.ticks.map((t) => <g key={t}>{xAxis.log && <line className="g" x1={g.sx(t)} x2={g.sx(t)} y1={T} y2={H - B} />}{!hideX && <text x={g.sx(t)} y={H - B + 17} textAnchor={g.sx(t) > w - R - 12 ? "end" : g.sx(t) < L + 8 ? "start" : "middle"}>{num(t)}</text>}</g>)}
        <line className="ax" x1={L} x2={w - R} y1={H - B} y2={H - B} />
        <text className="unit" x={L} y={11}>{[yAxis.label, unitText(yAxis.unit)].filter(Boolean).join(", ")}</text>
        {!hideX && (xAxis.label || xAxis.unit) && <text className="unit" x={w - R} y={H - 2} textAnchor="end">{[xAxis.label, unitText(xAxis.unit)].filter(Boolean).join(", ")}</text>}
        {marks.map((m, i) => (
          <g key={i}>
            {m.x != null && <line x1={g.sx(m.x)} x2={g.sx(m.x)} y1={T} y2={H - B} stroke="var(--ink)" strokeWidth="1.500" strokeDasharray="5 4" />}
            {m.x == null && m.y != null && <line x1={L} x2={w - R} y1={g.sy(m.y)} y2={g.sy(m.y)} stroke="var(--ink)" strokeWidth="1.500" strokeDasharray="5 4" />}
            {m.label && <text className="lab halo" x={m.x != null ? g.sx(m.x) + (g.sx(m.x) > w * 0.6 ? -6 : 6) : w - R} y={m.x != null ? (m.y != null ? g.sy(m.y) : T + 12) : g.sy(m.y!) - 6} textAnchor={m.x == null || g.sx(m.x) > w * 0.6 ? "end" : "start"}>{m.label}</text>}
          </g>
        ))}
        <clipPath id={clip}><rect x={L - 1} y={T - 2} width={Math.max(0, w - L - R + 2)} height={H - T - B + 4} /></clipPath>
        <g clipPath={`url(#${clip})`}>
        {area && series.length === 1 && g.paths[0] && <path d={`${g.paths[0]}L${g.sx(x[x.length - 1])} ${H - B}L${g.sx(x[0])} ${H - B}Z`} fill={colorOf(series[0], 0)} opacity=".1" />}
        {series.map((s, i) => <path key={s.name} d={g.paths[i]} fill="none" stroke={colorOf(s, i)} strokeWidth={s.quiet ? 1.75 : 2} strokeLinejoin="round" strokeLinecap="round" />)}
        </g>
        {dots && series.map((s, i) => Array.from(x, (v, k) => Number.isFinite(s.y[k]) && Number.isFinite(v) && <circle key={`${i}-${k}`} className="ring" cx={g.sx(v)} cy={g.sy(s.y[k])} r="4.500" fill={colorOf(s, i)} />))}
        {roomy && ends.map((e) => <text key={e.i} className="lab halo" x={w - R - 2} y={e.y - 7} textAnchor="end">{e.s.name}</text>)}
        {at != null && at < x.length && <g><line className="cross" x1={g.sx(x[at])} x2={g.sx(x[at])} y1={T} y2={H - B} />{series.map((s, i) => Number.isFinite(s.y[at]) && s.y[at] >= g.sy.domain[0] && s.y[at] <= g.sy.domain[1] && <circle key={i} className="ring" cx={g.sx(x[at])} cy={g.sy(s.y[at])} r="5" fill={colorOf(s, i)} />)}</g>}
      </svg>}
      {g && placed.map((q) => <Pin key={q.id} x={g.sx(q.x)} y={g.sy(q.y)} n={q.n} onClick={() => pinTo(entity!, q.x, q.y)} label="Open the comment pinned here" />)}
      {g && live && !placed.some((q) => q.x === live[0]) && <Pin live x={g.sx(live[0])} y={g.sy(live[1])} label="New comment here" />}
      {g && at != null && at < x.length && <Tip x={g.sx(x[at])} y={T + 6} w={w} title={`${xAxis.label ? `${xAxis.label} ` : ""}${num(x[at])} ${unitText(xAxis.unit)}`}
        rows={series.map((s, i) => ({ name: s.name, color: colorOf(s, i), text: `${num(s.y[at])} ${unitText(yAxis.unit)}` }))}
        action={touch && entity ? <button className="k-btn small pink" onClick={(e) => { e.stopPropagation(); pinAt(at); }}>Comment here</button> : undefined} />}
    </div>
  );
}
