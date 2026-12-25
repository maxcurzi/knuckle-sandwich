/** The first turn of the screw, seen from the side: it goes into the soil, or it stands on it and the robot comes up. Drawn from the robot's own sizes in mm. */
import { calm, seriesColor, withUnit, type RobotData, type Way } from "../../kit";

export function Press({ D, slope, way, need, give, soil }: { D: RobotData; slope: number; way: Way; need: number; give: number; soil: string }) {
  const { body: b, wheel: w, screw: sc, foot } = D.params, across = way === "across", half: number = across ? w.x : w.y, wide = (across ? b.width : b.length) / 2, lifts = need > give, nose = way === "down" ? 1 : -1;
  const tip = lifts ? 0 : sc.pitch, turns = 3.6, r = sc.outside_d / 2 - sc.wire_d / 2, long = (n: number) => n * 2.5, top = -b.height;
  const coil = Array.from({ length: 73 }, (_, i) => { const t = i / 72; return `${(Math.sin(t * turns * 2 * Math.PI) * r * Math.min(1, t * 9)).toFixed(1)} ${(-t * turns * sc.pitch).toFixed(1)}`; }).join("L");
  /** words stay level: only their place goes along with the slope */
  const level = (x: number, y: number) => { const a = (slope * Math.PI) / 180; return { x: x * Math.cos(a) - y * Math.sin(a), y: x * Math.sin(a) + y * Math.cos(a) + 5 }; };
  const smooth = calm() ? undefined : { transition: "transform .38s cubic-bezier(.3,1.3,.5,1)" };
  return (
    <svg className="ba-press" viewBox="-205 -330 410 440" role="img" aria-label={lifts ? "The screw stands on the turf and the robot's uphill wheels are off the ground" : "The screw has gone in by one turn and all wheels stand on the ground"}>
      <g style={{ ...smooth, transform: `rotate(${slope}deg)` }}>
        <path className="ba-soil" d="M-330 0H330V260H-330Z" /><path className="ba-turf" d="M-330 0H330" />
        <g className="ba-coil" style={{ ...smooth, transform: `translateY(${tip}px)` }}><path d={`M${coil}V${-turns * sc.pitch - 34}`} strokeWidth={sc.wire_d} /></g>
        <g style={{ ...smooth, transformOrigin: `${half}px 0px`, transform: `rotate(${lifts ? 6 : 0}deg)` }}>
          <g className="ba-side">
            <path className="ba-shellside" d={`M${-wide} ${-b.belly - 74}L${-wide + 14} ${top + 12}L${-wide + 40} ${top}H${wide - 40}L${wide - 14} ${top + 12}L${wide} ${-b.belly - 74}V${-b.belly}H${-wide}Z`} />
            {across ? [-1, 1].map((s) => <rect key={s} className="ba-tyre" x={s * w.x - w.width / 2} y={-w.d} width={w.width} height={w.d} />) : [-1, 1].map((s) => <g key={s}><circle className="ba-tyre" cx={s * w.y} cy={-w.d / 2} r={w.d / 2} /><circle className="ba-hub" cx={s * w.y} cy={-w.d / 2} r={w.d / 5} /></g>)}
            {across ? <g><circle className="ba-eye" cx={-30} cy={top + 46} r="13" /><circle className="ba-eye" cx={30} cy={top + 46} r="13" /></g> : <circle className="ba-eye" cx={nose * (wide - 24)} cy={top + 46} r="13" />}
            <rect className="ba-ringfoot" x={-foot.across / 2} y={-foot.thickness - 2} width={foot.across} height={foot.thickness + 2} />
          </g>
        </g>
        <Force from={top - 12 - long(give)} to={top - 12} color={seriesColor(0)} />
        <Force from={tip + 10 + long(need)} to={tip + 10} color={seriesColor(1)} />
      </g>
      <text className="ba-force" textAnchor="end" {...level(-22, top - 14 - long(give))}>weight holds {withUnit(give, "N")}</text>
      <text className="ba-force low" {...level(24, tip + 16 + long(need) / 2)}>turn needs {withUnit(need, "N")}</text>
      <text className="ba-soilname" x="-196" y="100">{soil} soil</text>
    </svg>
  );
}
/** an arrow along the screw whose length is the force */
function Force({ from, to, color }: { from: number; to: number; color: string }) {
  const s = Math.sign(to - from), neck = to - s * 17;
  return <g><path d={`M0 ${from}V${neck}`} stroke={color} strokeWidth="9" fill="none" /><path d={`M0 ${to}L-13 ${neck}H13Z`} fill={color} /></g>;
}
