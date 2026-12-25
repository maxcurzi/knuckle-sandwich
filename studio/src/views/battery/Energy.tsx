/** What is in the battery against what two hours take, on one scale; and what the two hours are spent on. */
import { Figure, hours as clock, pct, seriesColor, useSize, withUnit, type RobotData, type RobotModel } from "../../kit";
import { goalOf, type Setting } from "./sums";

interface Props { D: RobotData; R: RobotModel; set: Setting }
export function Energy({ D, R, set }: Props) {
  const [box, w] = useSize<HTMLDivElement>();
  const use = R.energy(set), have = R.available(set), B = D.params.battery, pack: number = B.wh;
  const reserve = pack * (1 - B.usable), wear = pack * B.usable * (1 - set.health), cold = pack - reserve - wear - have;
  // the same colour for the same kind of thing in both bars: the screw, the camera, the wheels
  const parts = [
    { name: "Driving", v: use.wh.driving, c: 0 }, { name: "Turning the wheels to steer", v: use.wh.steering, c: 5 }, { name: "Pulling weeds", v: use.wh.pulling, c: 1 },
    { name: "Camera and computer", v: use.wh.computer, c: 2 }, { name: "Lamps, radio, sensors, resting motors", v: use.wh.other, c: 3 }];
  const kept = [{ name: "kept back", v: reserve }, { name: "worn away", v: wear }, { name: "cold", v: cold }];
  const top = Math.max(pack * 1.025, use.total * 1.01), px = (v: number) => (v / top) * w, over = use.total > have + 1e-9, H = 92;
  let at = 0, back = pack;
  return (
    <Figure entity="plot:battery.energy" title="Where the energy goes" sub={`Two hours take ${withUnit(use.total, "Wh")} out of the battery. ${over ? "It can give only" : "It can give"} ${withUnit(have, "Wh")}.`}
      table={() => ({ head: [{ label: "In the battery" }, { label: "Energy", unit: "Wh" }], rows: [...parts.map((p) => [p.name, p.v]), ["Two hours together", use.total], ["The battery can give", have], ...kept.map((q) => [`Not used: ${q.name}`, q.v])] })}>
      <div ref={box} className="bt-pack" style={{ height: H }}>
        {w > 0 && <svg width={w} height={H} aria-hidden="true">
          <defs><pattern id="bt-hatch" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><path d="M0 0V7" className="h" /></pattern></defs>
          <rect className="nub" x={px(pack)} y={24} width={Math.max(4, px(pack * 0.02))} height={22} />
          <rect className="case" x={1.5} y={6.5} width={px(pack) - 3} height={57} />
          {kept.map((q) => { const from = (back -= q.v), wide = px(q.v); return q.v > 0.05 && <g key={q.name}><rect x={px(from)} y={8} width={Math.max(0, wide - (from + q.v >= pack - 1e-6 ? 3 : 1))} height={54} fill="url(#bt-hatch)" />{wide > q.name.length * 6.8 && <text x={px(from) + wide / 2} y={84} textAnchor="middle">{q.name}</text>}</g>; })}
          {parts.map((p) => { const from = at; at += p.v; return <rect key={p.name} className="seg" x={px(from) + 4} y={15} width={Math.max(1, px(p.v) - 2)} height={40} fill={seriesColor(p.c)} />; })}
          <path className="edge" d={`M${px(have)} 0V70`} />
          {over ? <text className="lab" x={Math.min(px(have), w - 4)} y={84} textAnchor="end">empty here</text> : px(have - use.total) > 62 && <text className="lab" x={px((use.total + have) / 2) + 2} y={40} textAnchor="middle">left over</text>}
        </svg>}
      </div>
      <Key rows={parts.map((p) => ({ ...p, text: withUnit(p.v, "Wh"), share: p.v / use.total }))} />
    </Figure>
  );
}
/** the same two hours as time, and in words what the two pictures say */
export function Time({ D, R, set }: Props) {
  const use = R.energy(set), goal = goalOf(D), kept = 1 - D.params.battery.usable;
  const time = [{ name: "Searching", v: Math.max(0, use.hours.search), c: 0 }, { name: "To the drop-off and back", v: use.hours.trips, c: 5 }, { name: "Pulling weeds", v: use.hours.pull, c: 1 }, { name: "Looking closely", v: use.hours.look, c: 2 }];
  const wheels = use.wh.driving + use.wh.steering, thinks = use.wh.computer + use.wh.other, most = Math.max(wheels, thinks, use.wh.pulling);
  return (
    <div className="bt-two">
      <div className="bt-words">
        <p className="k-lead">{most === thinks ? `Everything electronic together costs most, ${pct(thinks / use.total)} of the energy. It draws all the time, also while the robot stands still.` : most === wheels ? `The wheels take the most, ${pct(wheels / use.total)} of the energy.` : `The screw takes the most, ${pct(use.wh.pulling / use.total)} of the energy.`} {use.wh.pulling === 0 ? "The corkscrew does not run at all." : most !== use.wh.pulling && `The corkscrew itself needs only ${pct(use.wh.pulling / use.total)}.`}</p>
        <p className="k-note">Wh, watt-hours, say how much energy is in a battery. {pct(kept)} of it always stays inside as a reserve.</p>
      </div>
      <Figure entity="plot:battery.time" title="Where the time goes" sub={`${clock(goal * 3600)}, cut into what the robot does`} table={() => ({ head: [{ label: "Doing" }, { label: "Time", unit: "min" }], rows: time.map((t) => [t.name, t.v * 60]) })}>
        <div className="bt-time" aria-hidden="true">{time.map((t) => t.v > 0.004 && <span key={t.name} style={{ flexGrow: t.v, background: seriesColor(t.c) }} />)}</div>
        <Key rows={time.map((t) => ({ ...t, text: t.v > 0 && t.v * 60 < 0.5 ? "under 1 min" : clock(t.v * 3600), share: t.v / goal }))} />
      </Figure>
    </div>
  );
}
function Key({ rows }: { rows: { name: string; c: number; text: string; share: number }[] }) {
  return <ul className="bt-key">{rows.map((r) => <li key={r.name}><i style={{ background: seriesColor(r.c) }} /><span>{r.name}</span><b>{r.text}</b><em>{pct(r.share)}</em></li>)}</ul>;
}
