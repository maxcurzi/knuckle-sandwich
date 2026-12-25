/** The robot from above in millimetres, drawn from its own numbers: x to the right, the nose at the bottom. Turn the group to turn the robot. */
import type { RobotData } from "../../kit";

export function FromAbove({ D, mast, faint }: { D: RobotData; /** where the antenna stands, once the model has said so */ mast: [number, number] | null; faint?: boolean }) {
  const { body: b, wheel: w } = D.params, X = b.width / 2, Y = b.length / 2, c = 26;
  return (
    <g className={`ba-robot ${faint ? "faint" : ""}`}>
      {[-1, 1].flatMap((sx) => [-1, 1].map((sy) => <rect key={`${sx}${sy}`} className="ba-tyre" x={sx * w.x - w.width / 2} y={-sy * w.y - w.d / 2} width={w.width} height={w.d} />))}
      <path className="ba-body" d={`M${-X} ${-Y + c}L${-X + c} ${-Y}H${X - c}L${X} ${-Y + c}V${Y - c}L${X - c} ${Y}H${-X + c}L${-X} ${Y - c}Z`} />
      <circle className="ba-eye" cx={-30} cy={Y - 24} r={11} /><circle className="ba-eye" cx={30} cy={Y - 24} r={11} />
      {mast && <circle className="ba-mast" cx={mast[0]} cy={-mast[1]} r={13} />}
    </g>
  );
}
