/** The charts the design program drew: those of this subsystem first, then the ones about the whole design. */
import { useMemo, type ReactNode } from "react";
import { Bars, EntityLink, entityIndex, Figure, LinePlot, num, Scatter, StatusMark, unitText, withUnit, type Chart, type Check, type Manifest } from "../../kit";
import { useCharts, useHere } from "../_open/data";
import "./ch.css";

export default function View() {
  const { manifest: m, group, mine, loose } = useHere(), { data, error, loading } = useCharts();
  if (!m) return null;
  if (!data) return <div className="page"><p className="k-note">{loading ? "Loading…" : error}</p></div>;
  const own = data.filter(mine), whole = data.filter(loose);
  return (
    <div className="page ch">
      {own.length > 0 && <Sheet charts={own} m={m} title={group?.key ? "What the numbers look like" : "Charts"} />}
      {whole.length > 0 && <Sheet charts={whole} m={m} title="About the whole design" />}
      {!own.length && !whole.length && <div className="k-empty"><b>There is no chart here yet.</b><p className="k-prose">The design program draws them with <code>d.chart</code>{group?.key ? <> and files them here with <code>group="{group.key}"</code></> : null}.</p></div>}
    </div>
  );
}
const Sheet = ({ charts, m, title }: { charts: Chart[]; m: Manifest; title: string }) => (
  <section className="k-section"><header><h2 className="k-h2">{title}</h2></header><div className="ch-grid" data-n={Math.min(3, charts.length)}>{charts.map((c, i) => <One key={c.id} c={c} m={m} big={charts.length !== 2 && i === 0} />)}</div></section>
);

function One({ c, m, big }: { c: Chart; m: Manifest; big: boolean }) {
  const by = entityIndex(m), about = c.entities.filter((id) => by.byId.has(id) || by.checkById.has(id));
  return (
    <div className="ch-one"><Draw c={c} h={big ? 330 : 250} />
      {about.length > 0 && <ul className="ch-about" aria-label="What this chart is about">{about.map((id) => { const k: Check | undefined = by.checkById.get(id); return <li key={id}>{k && <StatusMark status={k.status} bare />}<EntityLink id={id} />{k?.value != null && <span className="k-note k-num">{withUnit(k.value, k.unit)}</span>}</li>; })}</ul>}
    </div>
  );
}

const real = (v: unknown, log: boolean) => (typeof v === "number" && Number.isFinite(v) && (!log || v > 0) ? v : NaN);
interface Mk { x?: number; y?: number; label?: string }
function Draw({ c, h }: { c: Chart; h: number }) {
  const words = c.x.some((x) => typeof x === "string"), kind = c.kind === "bars" || words ? "bars" : c.kind;
  const d = useMemo(() => {
    const x = c.x.map((v) => real(v, c.x_log)), series = c.series.map((s) => ({ name: s.name, quiet: s.quiet, y: s.y.map((v) => real(v, c.y_log)) }));
    // reading a value under the pointer needs x to grow
    if (kind === "line" && x.length > 1 && x.every((v, i) => !i || v < x[i - 1])) { x.reverse(); for (const s of series) { while (s.y.length < x.length) s.y.push(NaN); s.y.reverse(); } }
    // a limit without words still has to say its number
    const marks = (c.marks as Mk[]).map((k): Mk => ({ ...k, label: k.label || (k.y != null && k.x == null ? withUnit(k.y, c.y_unit) : k.x != null && k.y == null ? withUnit(k.x, c.x_unit) : undefined) }));
    const ok = x.filter(Number.isFinite), mx = marks.flatMap((k) => (k.x != null ? [k.x] : [])), lo = Math.min(...ok, ...mx), hi = Math.max(...ok, ...mx);
    return { x, series, marks, domain: (mx.some((v) => v < Math.min(...ok) || v > Math.max(...ok)) && hi > lo ? [lo, hi] : undefined) as [number, number] | undefined, some: series.some((s) => s.y.some(Number.isFinite)) && (kind === "bars" || ok.length > 0) };
  }, [c, kind]);
  const xAxis = { label: c.x_label, unit: c.x_unit, log: c.x_log, domain: d.domain }, yAxis = { label: c.y_label, unit: c.y_unit, log: c.y_log }, title = c.title || "Chart", sub = c.how || undefined;
  if (!d.some) return <Figure entity={c.id} title={title} sub={sub}><p className="k-note">The program made this chart without a single number in it.</p></Figure>;
  if (kind === "bars") return <BarChart c={c} title={title} sub={sub} marks={d.marks} />;
  if (kind === "scatter") {
    const many = d.series.length > 1, points = d.series.flatMap((s, g) => d.x.flatMap((x, i) => (Number.isFinite(x) && Number.isFinite(s.y[i]) ? [{ x, y: s.y[i], group: g, name: s.name || title }] : [])));
    return <Scatter entity={c.id} title={title} sub={sub} points={points} xAxis={xAxis} yAxis={yAxis} groups={many ? d.series.map((s) => s.name) : undefined} marks={d.marks} height={h} />;
  }
  return <LinePlot entity={c.id} title={title} sub={sub} x={d.x} xAxis={xAxis} yAxis={yAxis} series={d.series} marks={d.marks} height={h} dots={d.x.length <= 14} />;
}

/** Bars lie down, so their names can be read. Several series stand below each other on one scale. */
function BarChart({ c, title, sub, marks }: { c: Chart; title: string; sub?: ReactNode; marks: Mk[] }) {
  const names = c.x.map((x) => (typeof x === "number" ? withUnit(x, c.x_unit) : x)), all = c.series.flatMap((s) => s.y.filter((v): v is number => v != null && Number.isFinite(v))), lim = marks.find((k) => k.y != null), max = Math.max(...all, lim?.y ?? 0, 1e-9);
  const sense = /at least|minimum|\bmin\b|≥/i.test(lim?.label ?? "") ? "min" as const : "max" as const;
  const table = () => ({ head: [{ label: c.x_label || "" , unit: typeof c.x[0] === "number" ? c.x_unit : undefined }, ...c.series.map((s) => ({ label: s.name || c.y_label, unit: c.y_unit }))], rows: c.x.map((x, i) => [x, ...c.series.map((s) => s.y[i] ?? null)]) });
  return (
    <Figure entity={c.id} title={title} sub={sub} table={table}>
      <p className="k-note ch-unit">{[c.y_label, unitText(c.y_unit)].filter(Boolean).join(", ")}{c.x_label && <> by {c.x_label.toLowerCase()}</>}{lim && <span className="ch-lim"><i />{lim.label}</span>}</p>
      <div className="ch-bars">{c.series.map((s, k) => <div key={s.name || k}>{c.series.length > 1 && <h4 className="k-h3">{s.name}</h4>}
        {all.some((v) => v < 0) ? <Both names={names} y={s.y} unit={c.y_unit} lo={Math.min(...all, lim?.y ?? 0)} hi={max} limit={lim?.y} />
          : <Bars unit={c.y_unit} max={max} bars={s.y.flatMap((v, i) => (v == null ? [] : [{ name: names[i] ?? num(i + 1), key: String(i), value: v, quiet: s.quiet, limit: lim?.y, sense }]))} />}</div>)}</div>
    </Figure>
  );
}
/** Bars to both sides of zero. */
function Both({ names, y, unit, lo, hi, limit }: { names: string[]; y: (number | null)[]; unit: string; lo: number; hi: number; limit?: number }) {
  const at = (v: number) => ((v - lo) / (hi - lo)) * 100;
  return <ul className="bars">{y.map((v, i) => v != null && <li key={i}><span>{names[i]}</span><span className="track"><span className="bar" style={{ left: `${at(Math.min(0, v))}%`, width: `${Math.abs(at(v) - at(0))}%`, background: "var(--s1)" }} /><span className="ch-zero" style={{ left: `${at(0)}%` }} />{limit != null && <span className="lim" style={{ left: `calc(${at(limit)}% - 1px)` }} />}</span><span className="val">{withUnit(v, unit)}</span></li>)}</ul>;
}
