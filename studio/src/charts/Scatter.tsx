/** Points with an optional Pareto edge. Made for "every design we tried": quiet dots, the good edge, and the one we picked. */
import { useMemo, useState, type ReactNode } from "react";
import { num, unitText } from "../data/format";
import { extent, Figure, linear, logScale, Pin, pinTo, seriesColor, Tip, usePlotPins, useSize, type TipRow } from "./core";
import type { Axis, Mark } from "./LinePlot";
import { select, useSelected } from "../pair/entity";
import { useStore } from "../data/store";

export interface ScatterPoint {
  x: number; y: number; name: string;
  /** index into `groups` (at most three groups: more cannot be told apart by everyone) */
  group?: number;
  /** drawn large with its name */
  chosen?: boolean;
  /** breaks a requirement: drawn as a hollow ring */
  out?: boolean;
  /** click opens this element instead of pinning a comment on the plot */
  entity?: string;
  more?: TipRow[];
}
interface Props {
  entity?: string; title: ReactNode; sub?: ReactNode; points: ScatterPoint[]; xAxis: Axis; yAxis: Axis; groups?: string[];
  /** which corner is best, to draw the Pareto edge, e.g. ["less", "more"] */
  better?: ["less" | "more", "less" | "more"]; height?: number;
  /** limits, as in LinePlot: a level line for `y`, an upright one for `x` */
  marks?: Mark[];
}
const NONE: Mark[] = [];
export function paretoEdge(ps: ScatterPoint[], better: NonNullable<Props["better"]>) {
  const sx = better[0] === "less" ? 1 : -1, sy = better[1] === "less" ? 1 : -1;
  const s = ps.filter((p) => !p.out).sort((a, b) => sx * (a.x - b.x) || sy * (a.y - b.y));
  const edge: ScatterPoint[] = []; let best = Infinity;
  for (const p of s) if (sy * p.y < best) { best = sy * p.y; edge.push(p); }
  return edge;
}
export function Scatter({ entity, title, sub, points, xAxis, yAxis, groups, better, height = 300, marks = NONE }: Props) {
  const [ref, w] = useSize<HTMLDivElement>();
  const [at, setAt] = useState<number | null>(null);
  const [touch, setTouch] = useState(false);
  const placed = usePlotPins(entity);
  const sel = useSelected(), anchor = useStore((s) => s.anchor);
  const L = 50, R = 18, T = 22, B = 34, H = height;
  const g = useMemo(() => {
    if (!w || !points.length) return null;
    const pad = ([a, b]: [number, number]): [number, number] => { const p = (b - a) * 0.06 || Math.abs(a) * 0.1 || 1; return [a - p, b + p]; };
    const dx = xAxis.domain ?? extent(points.map((p) => p.x), marks.flatMap((m) => (m.x != null ? [m.x] : []))), dy = yAxis.domain ?? extent(points.map((p) => p.y), marks.flatMap((m) => (m.y != null ? [m.y] : [])));
    const sx = xAxis.log ? logScale(dx[0] / 1.1, dx[1] * 1.1, L, w - R) : linear(...pad(dx), L, w - R, Math.max(3, Math.floor(w / 100)), false);
    const sy = yAxis.log ? logScale(dy[0] / 1.1, dy[1] * 1.1, H - B, T) : linear(...pad(dy), H - B, T, Math.max(3, Math.floor(H / 60)), false);
    const edge = better ? paretoEdge(points, better) : [];
    return { sx, sy, edge, xy: points.map((p) => [sx(p.x), sy(p.y)] as const) };
  }, [w, H, points, better?.[0], better?.[1], xAxis.log, yAxis.log, marks]);
  const find = (x: number, y: number) => { let b = -1, d = 40 * 40; g!.xy.forEach(([a, c], i) => { const q = (a - x) ** 2 + (c - y) ** 2; if (q < d) { d = q; b = i; } }); return b < 0 ? null : b; };
  const open = (i: number) => { const p = points[i]; if (p.entity) select(p.entity); else if (entity) pinTo(entity, p.x, p.y); };
  const color = (p: ScatterPoint) => (groups && groups.length > 1 ? seriesColor(p.group ?? 0) : "var(--s1)");
  const edgeSet = new Set(g?.edge);
  const chosen = points.findIndex((p) => p.chosen);
  const p = at != null ? points[at] : null, judged = !!better || points.some((q) => q.out);
  return (
    <Figure entity={entity} title={title} sub={sub} legend={groups?.map((n, i) => ({ name: n, color: seriesColor(i), mark: "dot" }))}
      table={() => ({ head: [{ label: "Name" }, { label: xAxis.label ?? "x", unit: xAxis.unit }, { label: yAxis.label ?? "y", unit: yAxis.unit }, ...(judged ? [{ label: "Meets every limit" }] : [])], rows: points.map((q) => [q.name, q.x, q.y, ...(judged ? [q.out ? "no" : "yes"] : [])]) })}>
      <div ref={ref} className="plot pick" style={{ height: H }} tabIndex={0} role="group" aria-label={`${points.length} points, ${yAxis.label} against ${xAxis.label}. Arrow keys step through them, Enter opens one.`}
        onPointerMove={(e) => { if (e.pointerType !== "touch" && g) { setTouch(false); const r = e.currentTarget.getBoundingClientRect(); setAt(find(e.clientX - r.left, e.clientY - r.top)); } }}
        onPointerDown={(e) => { if (e.pointerType === "touch" && g) { setTouch(true); const r = e.currentTarget.getBoundingClientRect(); setAt(find(e.clientX - r.left, e.clientY - r.top)); } }}
        onPointerLeave={(e) => { if (e.pointerType !== "touch") setAt(null); }}
        onClick={(e) => { if (!touch && at != null && !(e.target as Element).closest("button")) open(at); }}
        onKeyDown={(e) => { if (e.key === "ArrowRight" || e.key === "ArrowLeft") { e.preventDefault(); const o = points.map((_, i) => i).sort((a, b) => points[a].x - points[b].x), k = at == null ? -1 : o.indexOf(at); setAt(o[Math.max(0, Math.min(o.length - 1, k + (e.key === "ArrowRight" ? 1 : -1)))]); } else if (e.key === "Enter" && at != null) open(at); }}>
        {g && <svg width={w} height={H} aria-hidden="true">
          {g.sy.ticks.map((t) => <g key={t}><line className="g" x1={L} x2={w - R} y1={g.sy(t)} y2={g.sy(t)} /><text x={L - 7} y={g.sy(t) + 4} textAnchor="end">{num(t)}</text></g>)}
          {g.sx.ticks.map((t) => <g key={t}><line className="g" y1={T} y2={H - B} x1={g.sx(t)} x2={g.sx(t)} /><text x={g.sx(t)} y={H - B + 16} textAnchor="middle">{num(t)}</text></g>)}
          <text className="unit" x={L} y={12}>{[yAxis.label, unitText(yAxis.unit)].filter(Boolean).join(", ")}</text>
          <text className="unit" x={w - R} y={H - 3} textAnchor="end">{[xAxis.label, unitText(xAxis.unit)].filter(Boolean).join(", ")}</text>
          {marks.map((m, i) => <g key={`m${i}`}>
            {m.x != null && <line x1={g.sx(m.x)} x2={g.sx(m.x)} y1={T} y2={H - B} stroke="var(--ink)" strokeWidth="1.500" strokeDasharray="5 4" />}
            {m.x == null && m.y != null && <line x1={L} x2={w - R} y1={g.sy(m.y)} y2={g.sy(m.y)} stroke="var(--ink)" strokeWidth="1.500" strokeDasharray="5 4" />}
            {m.label && <text className="lab halo" x={m.x != null ? g.sx(m.x) + (g.sx(m.x) > w * 0.6 ? -6 : 6) : w - R} y={m.x != null ? (m.y != null ? g.sy(m.y) : T + 12) : g.sy(m.y!) - 6} textAnchor={m.x == null || g.sx(m.x) > w * 0.6 ? "end" : "start"}>{m.label}</text>}
          </g>)}
          {g.edge.length > 1 && <path d={g.edge.map((q, i) => `${i ? "L" : "M"}${g.sx(q.x).toFixed(1)} ${g.sy(q.y).toFixed(1)}`).join("")} fill="none" stroke="var(--ink)" strokeWidth="1.500" />}
          {points.map((q, i) => i !== chosen && (q.out
            ? <circle key={i} cx={g.xy[i][0]} cy={g.xy[i][1]} r="3.500" fill="none" stroke="var(--quiet)" strokeWidth="1.500" />
            : <circle key={i} className="ring" cx={g.xy[i][0]} cy={g.xy[i][1]} r={edgeSet.has(q) ? 5.5 : 4.5} fill={better && !edgeSet.has(q) && !(groups && groups.length > 1) ? "var(--quiet)" : color(q)} />))}
          {chosen >= 0 && <g><circle className="ring" cx={g.xy[chosen][0]} cy={g.xy[chosen][1]} r="9" fill="var(--ink)" /><text className="lab halo" x={g.xy[chosen][0] + (g.xy[chosen][0] > w * 0.6 ? -14 : 14)} y={g.xy[chosen][1] - 8} textAnchor={g.xy[chosen][0] > w * 0.6 ? "end" : "start"}>{points[chosen].name}</text></g>}
          {at != null && <circle cx={g.xy[at][0]} cy={g.xy[at][1]} r="11" fill="none" stroke="var(--ink)" strokeWidth="2" />}
        </svg>}
        {g && placed.map((q) => <Pin key={q.id} x={g.sx(q.x)} y={g.sy(q.y)} n={q.n} onClick={() => pinTo(entity!, q.x, q.y)} label="Open the comment pinned here" />)}
        {g && entity && sel === entity && anchor.plot && !placed.some((q) => q.x === anchor.plot![0]) && <Pin live x={g.sx(anchor.plot[0])} y={g.sy(anchor.plot[1])} label="New comment here" />}
        {g && p && <Tip x={g.xy[at!][0]} y={g.xy[at!][1]} w={w} title={p.name} rows={[{ name: yAxis.label ?? "y", text: `${num(p.y)} ${unitText(yAxis.unit)}` }, { name: xAxis.label ?? "x", text: `${num(p.x)} ${unitText(xAxis.unit)}` }, ...(p.more ?? []), ...(p.out ? [{ name: "", text: "Breaks a limit" }] : [])]}
          action={touch ? <button className="k-btn small pink" onClick={(e) => { e.stopPropagation(); open(at!); }}>{p.entity ? "Open" : "Comment here"}</button> : undefined} />}
      </div>
    </Figure>
  );
}
