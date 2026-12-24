/** What the build measured before anybody touched a slider: the firmware's own C against the physics, on the nominal joint and on 80 random ones. */
import { useMemo, useState } from "react";
import { Commentable, LineBody, LinePlot, Figure, num, Scatter, seriesColor } from "../../kit";
import { Seg } from "./bits";
import type { ControlFile } from "./Tuning";

const NAMES: Record<string, string> = { "plot:step.position": "Move", "plot:step.current": "Current", "plot:step.disturbance": "Shove", "plot:step.extremes": "Other loads", "plot:step.rebound": "Rebound", "plot:step.rest": "Standing still", "plot:step.thermal": "Heat" };
export function Recorded({ control }: { control: ControlFile }) {
  const cur = control.bode.find((b) => b.id === "plot:bode.current");
  const [id, setId] = useState(control.steps[0]?.id ?? ""), s = control.steps.find((x) => x.id === id) ?? control.steps[0], mc = control.robustness;
  return (
    <div className="mo-rec">
      {s && <div className="mo-rec-l">
        <Seg label="Which run" value={s.id} onPick={setId} of={control.steps.map((x) => ({ id: x.id, name: NAMES[x.id] ?? x.title }))} />
        {s.unit === "mixed" ? <Panels s={s} /> : <LinePlot entity={s.id} title={s.title} height={300} x={s.t} xAxis={{ label: "Time", unit: "s" }} yAxis={{ unit: s.unit }}
          series={s.series.map((q, i) => ({ name: cap(q.name), y: q.y, quiet: /reference|limit|command/i.test(q.name) && s.series.length > 1, slot: s.series.slice(0, i).filter((r) => !/reference|limit|command/i.test(r.name)).length }))} />}
      </div>}
      {mc && mc.rows.length > 0 && <div className="mo-rec-r">
        <Commentable entity="check:control.mc_success"><p className="mo-big"><b className="k-num">{num(mc.success_rate * 100)}%</b><span>of {mc.n} random joints meet the target: {mc.success_definition.replace(/<=/g, "at most").replace(/>=/g, "at least")}.</span></p></Commentable>
        <Scatter entity="plot:control.monte_carlo" title="80 joints off the line" sub="One dot per joint, drawn from the ranges in the plant data" height={268} xAxis={{ label: "Settling time", unit: "s" }} yAxis={{ label: "Error at rest", unit: "mrad" }}
          points={mc.rows.filter((r) => r.settle_s != null).map((r, i) => ({ name: `Joint ${i + 1}`, x: r.settle_s!, y: Math.max(Math.abs(r.err_rest1_rad ?? 0), Math.abs(r.err_rest2_rad ?? 0)) * 1e3, more: [{ name: "payload", text: `${num(r.payload_m ?? 0)} kg` }, { name: "play", text: `${num(r.backlash_deg ?? 0)}°` }, { name: "friction", text: `${num(r.tc_out ?? 0)} Nm` }] }))} />
      </div>}
      {cur && <p className="k-note mo-wide">The fastest loop, the current control on the driver board, runs at 10 kHz and is not tuned here: {num(cur.margins?.pm_deg ?? NaN)}° phase margin, {num(cur.margins?.gm_db ?? NaN)} dB gain margin, crossover at {num((cur.margins?.w_gc ?? NaN) / (2 * Math.PI))} Hz.</p>}
    </div>
  );
}
const cap = (t: string) => t.charAt(0).toUpperCase() + t.slice(1);
/** Different units never share an axis: one strip each, one cursor for all. */
function Panels({ s }: { s: ControlFile["steps"][number] }) {
  const [at, setAt] = useState<number | null>(null);
  const strips = useMemo(() => s.series.map((q, i) => { const m = /^(.*?)\s*\(([^)]+)\)$/.exec(q.name); return { name: cap(m?.[1] ?? q.name), unit: m?.[2] ?? "", series: [{ name: cap(m?.[1] ?? q.name), y: q.y, slot: i }] }; }), [s]);
  return (
    <Figure entity={s.id} title={s.title} legend={strips.map((p, i) => ({ name: p.name, color: seriesColor(i) }))} table={() => ({ head: [{ label: "Time", unit: "s" }, ...strips.map((p) => ({ label: p.name, unit: p.unit }))], rows: s.t.map((t, i) => [t, ...s.series.map((q) => q.y[i])]) })}>
      <div style={{ display: "grid", gap: 2 }}>{strips.map((p, i) => <LineBody key={p.name} entity={s.id} pins={i === 0} x={s.t} xAxis={{ label: "Time", unit: "s" }} yAxis={{ label: p.name, unit: p.unit }} series={p.series} height={i === strips.length - 1 ? 122 : 98} hideX={i < strips.length - 1} cursor={at} onCursor={setAt} />)}</div>
    </Figure>
  );
}
