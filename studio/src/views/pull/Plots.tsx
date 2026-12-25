/** Two plots over the time of the pull, and the map of all pulls. A line in the plots follows the scrubber; a tap moves it. */
import { useEffect, useMemo, useRef, type PointerEvent, type ReactNode } from "react";
import { extent, linePath } from "./lines";
import { Commentable, Figure, linear, num, Pin, pinTo, seriesColor, StatusIcon, unitText, usePlotPins, useSize, withUnit, type Pulls, type Status, type Way } from "../../kit";
import { wayWord, type Choice, type Track } from "./act";
import type { Player } from "./player";

export interface Row { name: string; y: number[]; slot: number; thin?: boolean; end?: string }
export function TimePlot({ entity, title, sub, k, rows, unit, player, marks, level, between, note }: { entity: string; title: string; sub: ReactNode; k: Track; rows: Row[]; unit: string; player: Player; marks: { t: number; say: string }[]; level?: { y: number; say: string }; between?: [number, number]; note?: ReactNode }) {
  const [ref, w] = useSize<HTMLDivElement>(), now = useRef<SVGGElement>(null), pins = usePlotPins(entity), H = 236, L = 40, R = 12, T = 22, B = 32, t = k.line.t;
  const g = useMemo(() => {
    if (!w) return null;
    const [y0, y1] = extent(...rows.map((r) => r.y), level ? [level.y * 1.3] : []), sx = linear(0, k.end, L, w - R, Math.max(3, Math.floor(w / 90)), false), sy = linear(Math.min(0, y0), y1 * 1.04, H - B, T, 4, true);
    let gap = "";
    if (between) { // where the first line lies above the second one
      const [a, b] = between.map((i) => rows[i].y); let pen: string[] = [];
      const flush = (i: number) => { if (pen.length > 1) { const from = i - pen.length; gap += `M${pen.join("L")}L${pen.map((_, q) => { const j = from + pen.length - 1 - q; return `${sx(t[j]).toFixed(1)} ${sy(b[j]).toFixed(1)}`; }).join("L")}Z`; } pen = []; };
      t.forEach((s, i) => { if (a[i] > b[i]) pen.push(`${sx(s).toFixed(1)} ${sy(a[i]).toFixed(1)}`); else flush(i); }); flush(t.length);
    }
    return { sx, sy, gap, paths: rows.map((r) => linePath(t, r.y, sx, sy)) };
  }, [w, rows, k, level, between, t]);
  useEffect(() => {
    if (!g) return;
    const put = () => { const el = now.current, m = player.now; if (!el || !m) return; const on = m.u != null && player.act != null; el.style.display = on ? "" : "none"; if (!on) return; const u = m.u!, i = Math.floor(u), j = Math.min(i + 1, k.n - 1), s = t[i] + (t[j] - t[i]) * (u - i); el.setAttribute("transform", `translate(${g.sx(s).toFixed(1)} 0)`); rows.forEach((r, q) => { const c = el.children[q + 1] as SVGCircleElement | undefined; c?.setAttribute("cy", String(g.sy(r.y[i] + (r.y[j] - r.y[i]) * (u - i)))); }); };
    player.on.add(put); put(); return () => { player.on.delete(put); };
  }, [g, player, k, rows, t]);
  const go = (e: PointerEvent) => { if (!g || (e.target as Element).closest("button")) return; const r = ref.current!.getBoundingClientRect(), s = g.sx.invert(e.clientX - r.left); player.pause(); player.seekSimulated(Math.min(k.end, Math.max(0, s))); };
  const drag = useRef(false);
  return (
    <Figure entity={entity} title={title} sub={sub} legend={rows.map((r) => ({ name: r.name, color: seriesColor(r.slot), mark: r.thin ? "dot" as const : "line" as const }))} table={() => ({ head: [{ label: "Time", unit: "s" }, { label: "Depth", unit: "mm" }, ...rows.map((r) => ({ label: r.name, unit }))], rows: t.map((s, i) => [s, k.line.depth[i], ...rows.map((r) => r.y[i])]) })}>
      <div ref={ref} className="plot pu-plot" style={{ height: H }} onPointerDown={(e) => { drag.current = true; go(e); }} onPointerMove={(e) => { if (drag.current && e.buttons) go(e); }} onPointerUp={() => { drag.current = false; }}>
        {g && <svg width={w} height={H} aria-hidden="true">
          {g.sy.ticks.map((v) => <g key={v}><line className="g" x1={L} x2={w - R} y1={g.sy(v)} y2={g.sy(v)} /><text x={L - 7} y={g.sy(v) + 4} textAnchor="end">{num(v)}</text></g>)}
          {g.sx.ticks.map((v) => <text key={v} x={g.sx(v)} y={H - B + 17} textAnchor={g.sx(v) > w - R - 14 ? "end" : g.sx(v) < L + 8 ? "start" : "middle"}>{num(v)}</text>)}
          <line className="ax" x1={L} x2={w - R} y1={g.sy(0)} y2={g.sy(0)} />
          <text className="unit" x={L} y={12}>{unitText(unit)}</text><text className="unit" x={w - R} y={H - 2} textAnchor="end">seconds since the tip touched the turf</text>
          {g.gap && <path className="pu-gap" d={g.gap} />}
          {level && <g><line x1={L} x2={w - R} y1={g.sy(level.y)} y2={g.sy(level.y)} stroke="var(--ink-2)" strokeWidth="1.5" strokeDasharray="2 4" /><text className="lab halo" x={w - R - 2} y={g.sy(level.y) - 6} textAnchor="end">{level.say}</text></g>}
          {marks.map((m, i) => { const x = g.sx(m.t), left = x > w * 0.55; return <g key={m.say}><line x1={x} x2={x} y1={T} y2={H - B} stroke="var(--ink)" strokeWidth="1.5" strokeDasharray="5 4" /><text className="lab halo" x={x + (left ? -6 : 6)} y={T + 11 + 16 * i} textAnchor={left ? "end" : "start"}>{m.say}</text></g>; })}
          {rows.map((r, i) => <path key={r.name} d={g.paths[i]} fill="none" stroke={seriesColor(r.slot)} strokeWidth={r.thin ? 1.5 : 2.5} strokeDasharray={r.thin ? "1 4" : undefined} strokeLinejoin="round" strokeLinecap="round" />)}
          <g ref={now}><line x1={0} x2={0} y1={T - 6} y2={H - B} stroke="var(--ink)" strokeWidth="2.5" />{rows.map((r) => <circle key={r.name} className="ring" r={r.thin ? 0 : 5.5} fill={seriesColor(r.slot)} />)}</g>
        </svg>}
        {g && pins.map((q) => <Pin key={q.id} x={g.sx(q.x)} y={g.sy(q.y)} n={q.n} onClick={() => pinTo(entity, q.x, q.y)} label="Open the comment pinned here" />)}
      </div>
      {note && <p className="k-note">{note}</p>}
    </Figure>
  );
}

/** how a square looks, what the legend says about it, and the one word for the table */
const MARK: Record<Track["verdict"], [Status, string, string]> = { out: ["pass", "it holds, the plug comes up", "holds"], lost: ["fail", "it fails: the robot turns, tips, slides or gives up", "fails"] };
const Arrow = ({ way }: { way: Way }) => <svg viewBox="0 0 12 12" width="12" height="12" role="img" aria-label={wayWord[way]}><path d={way === "up" ? "M6 11V2M2.500 5.500 6 2l3.500 3.500" : way === "down" ? "M6 1v9M2.500 6.500 6 10l3.500-3.500" : "M1 6h10M4 3 1 6l3 3M8 3l3 3-3 3"} fill="none" stroke="currentColor" strokeWidth="2" /></svg>;

/** Every soil by every slope for the bump and the grass that are chosen. One tap chooses that pull. */
export function PullMap({ P, choice, verdicts, limits, onPick }: { P: Pulls; choice: Choice; verdicts: Map<string, Track["verdict"]>; limits: { kpa: number; slope: number }; onPick: (soil: number, slope: number, way: Way) => void }) {
  const soils = [...P.soil].reverse(), at = (soil: number, slope: number, way: Way) => verdicts.get(`${soil}|${slope}|${slope ? way : "up"}`), key = (s: number, a: number, w: Way) => s === choice.soil && a === choice.slope && (a === 0 || w === choice.way);
  const steps = [...new Set(P.slope.map(([a]) => a))], mine = P.slope.filter(([a]) => a <= limits.slope), inside = P.soil.filter((s) => s <= limits.kpa).flatMap((s) => mine.map(([a, w]) => at(s, a, w))), good = inside.filter((v) => v === "out").length;
  return (
    <Figure entity="plot:pull.map" title="Every soil on every slope" sub={<>{choice.bump === 0 ? "Even ground" : `Ground ${Math.abs(choice.bump)} mm ${choice.bump > 0 ? "higher" : "lower"} under the foot`}, {choice.grass} grass. Tap a square to see that pull.</>}
      table={() => ({ head: [{ label: "Soil", unit: "kPa" }, ...P.slope.map(([a, w]) => ({ label: a ? `${a}° ${wayWord[w]}` : "level" }))], rows: soils.map((s) => [s, ...P.slope.map(([a, w]) => { const v = at(s, a, w); return v ? MARK[v][2] : "–"; })]) })}>
      <div className="pu-map" role="group" aria-label="Map of all simulated pulls" style={{ gridTemplateColumns: `minmax(38px, max-content) repeat(${P.slope.length}, minmax(0, 1fr))` }}>
        <span className="pu-corner">kPa</span>
        {steps.map((a) => <span key={a} className="pu-step" data-no={a > limits.slope || undefined} style={{ gridColumn: `span ${P.slope.filter(([x]) => x === a).length}` }}>{a > limits.slope ? `${a}°, refused` : `${a}°`}</span>)}
        <span />
        {P.slope.map(([a, w]) => <span key={`${a}${w}`} className="pu-way" data-no={a > limits.slope || undefined}>{a ? <Arrow way={w} /> : null}</span>)}
        {soils.map((s) => [
          <b key={s} className="pu-kpa" data-now={s === choice.soil || undefined}>{s}</b>,
          ...P.slope.map(([a, w], i) => {
            const v = at(s, a, w), m = v && MARK[v], within = s <= limits.kpa && a <= limits.slope;
            return <button key={`${s}${a}${w}`} className={`pu-cell ${m ? m[0] : ""}`} data-no={a > limits.slope || undefined} data-top={(within && !(soils[soils.indexOf(s) - 1] <= limits.kpa)) || undefined} data-right={(within && !(P.slope[i + 1]?.[0] <= limits.slope)) || undefined} aria-pressed={key(s, a, w)} onClick={() => onPick(s, a, w)}
              aria-label={`${s} kPa, ${a ? `${a} degrees, ${wayWord[w]}` : "level"}: ${m ? m[1] : "not simulated"}`}>{m && <StatusIcon status={m[0]} size={13} />}</button>;
          })])}
      </div>
      <ul className="pu-key">
        {(["out", "lost"] as const).map((v) => <li key={v} className={`pu-cell ${MARK[v][0]}`}><i><StatusIcon status={MARK[v][0]} size={12} /></i>{MARK[v][1]}</li>)}
        <li><Arrow way="up" />nose up</li><li><Arrow way="down" />nose down</li><li><Arrow way="across" />across the slope</li>
      </ul>
      <p className="k-prose">Inside the thick line lies what the robot is made for: soil of <Commentable as="span" look="inline" entity="param:pull.max_shear_kpa">at most {withUnit(limits.kpa, "kPa")}</Commentable> and slopes of <Commentable as="span" look="inline" entity="param:pull.max_slope_deg">at most {withUnit(limits.slope, "deg")}</Commentable>. {good === inside.length ? `The robot holds in all ${inside.length} pulls in there.` : good === 0 ? `The robot holds in none of the ${inside.length} pulls in there.` : `Of the ${inside.length} pulls in there, the robot holds in ${good} and fails in ${inside.length - good}.`}</p>
    </Figure>
  );
}
