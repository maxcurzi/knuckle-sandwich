/** What the joint can do at every speed, from the plant's own steady-state equations, with the live operating point on top. */
import { useEffect, useMemo, useRef } from "react";
import { Figure, linear, num, seriesColor, useDesign, useSize, withUnit } from "../../kit";
import { useRig, type Twin } from "./twin";
import type { Values } from "./loop";

/** Torque left at the arm at steady speed w with current i: core/src/plant.rs with every derivative at zero. */
function torque(p: Values, w: number, i: number) {
  const dir = Math.sign(w) || Math.sign(i), N = p.ratio, tau = N * (p.Kt * i - p.b_rotor * N * w - dir * p.tc_rotor);
  const fric = p.tc_out + (p.ts_out - p.tc_out) * Math.exp(-((w / p.vs_stribeck) ** 2)) + (1 - p.eta) * Math.abs(tau);
  const net = tau - dir * fric - p.b_out * w;
  return w === 0 && Math.sign(net) !== Math.sign(i) ? 0 : net;
}
/** Largest and smallest current the bus voltage and a limit allow at this speed, winding warm at Tw. */
function currents(p: Values, w: number, lim: number, Tw: number): [number, number] | null {
  const R = p.R * (1 + p.alpha_cu * (Tw - 20)) + (p.R_ext ?? 0), e = (2 / 3) * p.Kt * p.ratio * w, v = p.v_bus / Math.sqrt(3);
  const hi = Math.min(lim, (v - e) / R), lo = Math.max(-lim, (-v - e) / R);
  return hi < lo ? null : [lo, hi];
}
/** Closed outline over all four quadrants. */
function outline(p: Values, lim: number, wTop: number, Tw: number) {
  const up: [number, number][] = [], down: [number, number][] = [];
  for (let k = -240; k <= 240; k++) { const w = (wTop * k) / 240 + 1e-6, i = currents(p, w, lim, Tw); if (!i) continue; const hi = torque(p, w, i[1]), lo = torque(p, w, i[0]); if (hi < lo) continue; up.push([w, hi]); down.push([w, lo]); }
  return [...up, ...down.reverse()];
}

export function SpeedMap({ twin, values }: { twin: Twin; values: Values }) {
  const { manifest } = useDesign(), req = manifest?.intent.requirements;
  const [ref, w] = useSize<HTMLDivElement>(), dot = useRef<SVGCircleElement>(null), trail = useRef<SVGPathElement>(null), H = 320;
  const volts = useRig((s) => s.volts) ?? values.v_bus, friction = useRig((s) => s.friction);
  const g = useMemo(() => {
    const p = { ...values, v_bus: volts, tc_out: values.tc_out * friction, ts_out: values.ts_out * friction }, wTop = (values.v_bus * 1.18) / Math.sqrt(3) / ((2 / 3) * values.Kt) / values.ratio, tTop = values.i_peak * values.Kt * values.ratio * 1.4;
    const sx = linear(-wTop, wTop, 46, Math.max(60, w - 14), Math.max(4, Math.floor(w / 90)), false), sy = linear(-tTop, tTop, H - 30, 20, 6, false);
    const path = (o: [number, number][]) => (o.length ? o.map((q, i) => `${i ? "L" : "M"}${sx(q[0]).toFixed(1)} ${sy(q[1]).toFixed(1)}`).join("") + "Z" : "");
    const peak = outline(p, values.i_peak, wTop, 60), cont = outline(p, values.i_cont, wTop, 60);
    return { sx, sy, peak: path(peak), cont: path(cont), rows: peak.slice(0, peak.length / 2).filter((_, i) => i % 12 === 0).map((q) => [q[0], q[1]]) };
  }, [w, volts, friction, values]);
  useEffect(() => {
    const past: string[] = [];
    let n = 0;
    const put = () => {
      const f = twin.frame; if (!f || !dot.current || ++n % 2) return;
      const x = g.sx(f.state[4]), y = g.sy(f.state[9]);
      dot.current.setAttribute("cx", String(x)); dot.current.setAttribute("cy", String(y));
      past.push(`${x.toFixed(1)} ${y.toFixed(1)}`); if (past.length > 60) past.shift();
      trail.current?.setAttribute("d", `M${past.join("L")}`);
    };
    twin.on.add(put);
    return () => { twin.on.delete(put); };
  }, [twin, g]);
  return (
    <Figure entity="plot:live.speed_torque" title="Torque against speed at the arm" sub={`Limits at ${num(volts)} V with the winding at 60 °C, steady speed, worked out in this tab from the plant data`}
      legend={[{ name: "For seconds (peak current)", color: "var(--quiet)", mark: "bar" }, { name: "For good (continuous current)", color: "var(--axis)", mark: "bar" }, { name: "The live joint", color: seriesColor(0), mark: "dot" }]}
      table={() => ({ head: [{ label: "Speed", unit: "rad/s" }, { label: "Largest torque", unit: "Nm" }], rows: g.rows })}>
      <div ref={ref} className="plot" style={{ height: H }}>
        {w > 0 && <svg width={w} height={H} style={{ overflow: "hidden" }} aria-hidden="true">
          <path d={g.peak} fill="var(--quiet)" fillOpacity=".3" stroke="var(--quiet)" strokeWidth="1.500" /><path d={g.cont} fill="var(--axis)" fillOpacity=".4" stroke="var(--ink-3)" strokeWidth="1.500" />
          {g.sy.ticks.map((t) => <g key={t}><line className="g" x1={46} x2={w - 14} y1={g.sy(t)} y2={g.sy(t)} /><text x={39} y={g.sy(t) + 4} textAnchor="end">{num(t)}</text></g>)}
          {g.sx.ticks.map((t) => <text key={t} x={g.sx(t)} y={H - 13} textAnchor="middle">{num(t)}</text>)}
          <line className="ax" x1={g.sx(0)} x2={g.sx(0)} y1={20} y2={H - 30} /><line className="ax" x1={46} x2={w - 14} y1={g.sy(0)} y2={g.sy(0)} />
          <text className="unit" x={46} y={11}>Torque, Nm</text><text className="unit" x={w - 14} y={H - 1} textAnchor="end">Speed, rad/s</text>
          {req && [[req.speed_min_rad_s, req.torque_cont_nm, `asked for: at least ${withUnit(req.torque_cont_nm, "Nm")} at ${withUnit(req.speed_min_rad_s, "rad/s")}`], [0, req.torque_peak_nm, `asked for: at least ${withUnit(req.torque_peak_nm, "Nm")} for a moment`]].map(([x, y, t]) => <g key={t}><path d={`M${g.sx(+x) - 5} ${g.sy(+y)}h10m-5-5v10`} stroke="var(--ink)" strokeWidth="2.500" /><text className="lab halo" x={w < 560 ? w - 16 : g.sx(+x) + 9} textAnchor={w < 560 ? "end" : "start"} y={g.sy(+y) - 8}>{t}</text></g>)}
          <path ref={trail} fill="none" stroke={seriesColor(0)} strokeWidth="2" strokeLinejoin="round" opacity=".55" /><circle ref={dot} className="ring" r="7" fill={seriesColor(0)} cx={g.sx(0)} cy={g.sy(0)} />
        </svg>}
      </div>
    </Figure>
  );
}
