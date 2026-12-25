/** Horizontal bars, limit bars and the radar. Values are always printed, so no hover is needed to read them. */
import { useState, type ReactNode } from "react";
import { num, unitText, withUnit } from "../data/format";
import type { Status } from "../data/types";
import { StatusMark } from "../pair/bits";
import { Commentable } from "../pair/Commentable";
import { DataTable, Figure, seriesColor, Tip, useSize } from "./core";

export interface Bar { name: ReactNode; key?: string; value: number; entity?: string; /** draws a tick at this value */ limit?: number; /** which side of the limit is safe; "max" (stay below) unless told otherwise */ sense?: "max" | "min"; quiet?: boolean; note?: string }
/** One series, one colour. For ranked costs, masses, times. */
export function Bars({ entity, title, sub, unit, bars, max }: { entity?: string; title?: ReactNode; sub?: ReactNode; unit?: string; bars: Bar[]; max?: number }) {
  const top = max ?? Math.max(...bars.flatMap((b) => [b.value, b.limit ?? 0]), 1e-9);
  const list = (
    <ul className="bars">{bars.map((b, i) => {
      const inner = <>
        <span>{b.name}{b.note && <span className="k-note"> {b.note}</span>}</span>
        <span className="track"><span className="bar" style={{ width: `${(Math.max(0, b.value) / top) * 100}%`, background: b.quiet ? "var(--quiet)" : "var(--s1)" }} />{b.limit != null && <span className="lim" style={{ left: `calc(${(b.limit / top) * 100}% - 1px)` }} title={`${b.sense === "min" ? "at least" : "at most"} ${withUnit(b.limit, unit)}`} />}</span>
        <span className="val">{withUnit(b.value, unit)}</span>
      </>;
      return b.entity ? <Commentable as="li" look="row" entity={b.entity} key={b.key ?? i}>{inner}</Commentable> : <li key={b.key ?? i}>{inner}</li>;
    })}</ul>
  );
  return title ? <Figure entity={entity} title={title} sub={sub}>{list}</Figure> : list;
}

/** Stacked share of one whole (mass by part, time by stage). Four parts at most read well; fold the rest into "Other". */
export function Share({ parts, unit, label }: { parts: { name: string; value: number; slot?: number }[]; unit?: string; label: string }) {
  const sum = parts.reduce((a, p) => a + p.value, 0) || 1;
  return (
    <div className="share" role="group" aria-label={label}>
      <div className="share-bar">{parts.map((p, i) => p.value > 0 && <span key={p.name} tabIndex={0} title={`${p.name}: ${withUnit(p.value, unit)}, ${Math.round((p.value / sum) * 100)}%`} style={{ flexGrow: p.value / sum, background: seriesColor(p.slot ?? i) }} />)}</div>
      <ul className="fig-legend">{parts.map((p, i) => <li key={p.name}><i className="bar" style={{ background: seriesColor(p.slot ?? i) }} />{p.name} <b className="k-num" style={{ color: "var(--ink)" }}>{withUnit(p.value, unit)}</b></li>)}</ul>
    </div>
  );
}

export interface MarginRow { id: string; label: string; /** with its direction: "at least 3 Nm" */ wanted: string; got: string; margin: number | null; /** the same in words, from room(check): "12%", "64 °C" */ room?: string; status: Status; /** a word about where the number comes from */ note?: ReactNode; /** what it was before the last change */ was?: string }
/** Asked for, got, and the room that is left, all on one scale whatever the unit. What fails comes first and is larger. Left of the line means over the limit. */
export function MarginBars({ rows, span = 0.6 }: { rows: MarginRow[]; span?: number }) {
  const rank = (r: MarginRow) => (r.status === "fail" ? 0 : 1), sorted = rows.map((r, i) => [r, i] as const).sort((a, b) => rank(a[0]) - rank(b[0]) || a[1] - b[1]).map(([r]) => r);
  return (
    <div className="mb-box"><div className="mb" role="table" aria-label="Asked for against achieved">
      <div className="mb-head" role="row"><span role="columnheader" className="sr-only">Result</span><i /><span role="columnheader">Check</span><span role="columnheader" className="mb-w">Asked for</span><span role="columnheader" className="n">Got</span><span role="columnheader" className="mb-r">Room left</span></div>
      {sorted.map((r) => {
        const m = r.margin == null ? null : Math.max(-0.12, Math.min(span, r.margin)), zero = 0.12 / (0.12 + span), pc = r.margin == null ? "" : Math.abs(r.margin) > 9.995 ? ">10×" : r.room ?? `${Math.abs(Math.round(r.margin * 100))}%`;
        return (
          <Commentable key={r.id} entity={r.id} look="row" className={`mb-row ${r.status}`}>
            <StatusMark status={r.status} bare />
            <span className="mb-l"><b>{r.label}</b>{r.note && <span className="k-note">{r.note}</span>}<span className="k-note mb-under">{r.wanted}</span></span>
            <span className="mb-w">{r.wanted}</span>
            <span className="mb-g">{r.was && <em>was {r.was}</em>}{r.got}</span>
            <span className="mb-r">{m == null ? r.status === "unknown" && <span className="k-note">not known yet</span> : <>
              <span className="mb-t" aria-hidden="true"><i className="z" style={{ left: `${zero * 100}%` }} /><i className={`f ${r.status}`} style={m >= 0 ? { left: `${zero * 100}%`, width: `max(3px, ${(m / (0.12 + span)) * 100}%)` } : { right: `${(1 - zero) * 100}%`, width: `max(4px, ${(-m / (0.12 + span)) * 100}%)` }} /></span>
              <span className="mb-p">{pc}{r.margin! < 0 && <b>{r.wanted.startsWith("at least") ? " short" : " over"}</b>}</span></>}</span>
          </Commentable>
        );
      })}
    </div></div>
  );
}

export interface RadarAxis { name: string; /** raw value that sits on the rim */ best: number; /** raw value in the centre */ worst: number; unit?: string }
/** Up to three things compared on 4 to 8 axes. Every axis is stretched from its worst to its best value, so read shapes, then read the table. */
export function Radar({ entity, title, sub, axes, series, height = 320 }: { entity?: string; title: ReactNode; sub?: ReactNode; axes: RadarAxis[]; series: { name: string; values: number[]; slot?: number; quiet?: boolean }[]; height?: number }) {
  const [ref, w] = useSize<HTMLDivElement>();
  const [at, setAt] = useState<number | null>(null);
  const shown = series.slice(0, 3), n = axes.length, cx = w / 2, cy = height / 2 + 2, R = Math.max(40, Math.min(height / 2 - 34, w / 2 - 84));
  const col = (i: number) => (series[i].quiet ? "var(--quiet)" : seriesColor(series[i].slot ?? i));
  const pt = (k: number, r: number) => { const a = -Math.PI / 2 + (2 * Math.PI * k) / n; return [cx + Math.cos(a) * r * R, cy + Math.sin(a) * r * R] as const; };
  const norm = (k: number, v: number) => { const a = axes[k]; return a.best === a.worst ? 1 : Math.max(0, Math.min(1, (v - a.worst) / (a.best - a.worst))); };
  const poly = (f: (k: number) => number) => axes.map((_, k) => pt(k, f(k)).map((v) => v.toFixed(1)).join(",")).join(" ");
  const table = () => ({ head: [{ label: "" }, ...shown.map((s) => ({ label: s.name }))], rows: axes.map((a, k) => [`${a.name}${a.unit ? `, ${unitText(a.unit)}` : ""}`, ...shown.map((s) => s.values[k])]) });
  if (n < 3) return <DataTable data={table()} />;
  return (
    <Figure entity={entity} title={title} sub={sub} legend={shown.map((s, i) => ({ name: s.name, color: col(i), mark: "line" }))} table={table}>
      <div ref={ref} className="plot radar" style={{ height }} onPointerLeave={() => setAt(null)}
        onPointerMove={(e) => { const r = e.currentTarget.getBoundingClientRect(), a = Math.atan2(e.clientY - r.top - cy, e.clientX - r.left - cx) + Math.PI / 2; setAt(((Math.round((a / (2 * Math.PI)) * n) % n) + n) % n); }}>
        {w > 0 && <svg width={w} height={height} aria-hidden="true">
          {[0.25, 0.5, 0.75, 1].map((r) => <polygon key={r} points={poly(() => r)} fill="none" stroke={r === 1 ? "var(--axis)" : "var(--grid)"} />)}
          {axes.map((a, k) => { const [x, y] = pt(k, 1), [lx, ly] = pt(k, 1.1); return <g key={a.name}><line x1={cx} y1={cy} x2={x} y2={y} stroke={at === k ? "var(--ink)" : "var(--grid)"} /><text className={at === k ? "lab" : ""} x={lx} y={ly + 4} textAnchor={Math.abs(lx - cx) < 8 ? "middle" : lx > cx ? "start" : "end"} style={{ fontSize: 12.5, fill: "var(--ink-2)" }}>{a.name}</text></g>; })}
          {shown.map((s, i) => <polygon key={s.name} points={poly((k) => norm(k, s.values[k]))} fill={col(i)} fillOpacity=".1" stroke={col(i)} strokeWidth="2" strokeLinejoin="round" />)}
          {shown.map((s, i) => s.values.map((v, k) => { const [x, y] = pt(k, norm(k, v)); return <circle key={`${i}-${k}`} className="ring" cx={x} cy={y} r="4.500" fill={col(i)} />; }))}
        </svg>}
        {at != null && w > 0 && <Tip x={pt(at, 1)[0]} y={pt(at, 0.8)[1]} w={w} title={axes[at].name} rows={shown.map((s, i) => ({ name: s.name, color: col(i), text: `${num(s.values[at])} ${unitText(axes[at].unit)}` }))} />}
      </div>
    </Figure>
  );
}
