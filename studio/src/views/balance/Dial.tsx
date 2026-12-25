/** The slope seen from above, downhill to the right as in the 3D picture. Turn the robot on it; the blue spot is where the plumb line meets the ground, to scale. */
import { useRef, type KeyboardEvent, type PointerEvent } from "react";
import type { RobotData, RobotModel } from "../../kit";
import { FromAbove } from "./Outline";
import { noseOff, noseWords, rad, round360 } from "./sums";
import type { Setting } from "./tilt";

export function Dial({ D, R, set, mast, onTurn }: { D: RobotData; R: RobotModel; set: Setting; mast: [number, number] | null; onTurn: (heading: number) => void }) {
  const svg = useRef<SVGSVGElement>(null), hold = useRef(false), { x: wx, y: wy } = D.params.wheel;
  const C = R.centre(set.load), h = rad(set.heading), side = C[1] * Math.sin(h) - C[2] * Math.cos(h), down = C[1] * Math.cos(h) + C[2] * Math.sin(h) + C[3] * Math.tan(rad(set.slope));
  const to = (e: PointerEvent) => {
    const b = svg.current!.getBoundingClientRect(), a = (Math.atan2(b.top + b.height / 2 - e.clientY, e.clientX - b.left - b.width / 2) * 180) / Math.PI, raw = round360(270 - a), square = Math.round(raw / 90) * 90;
    onTurn(round360(Math.abs(raw - square) < 5 ? square : Math.round(raw)));
  };
  const key = (e: KeyboardEvent) => { const d = { ArrowRight: 5, ArrowUp: 5, ArrowLeft: -5, ArrowDown: -5 }[e.key]; if (d) { e.preventDefault(); onTurn(round360(set.heading + d)); } };
  return (
    <svg ref={svg} className="ba-dial" viewBox="-200 -200 400 400" role="slider" tabIndex={0} aria-label="Which way the nose points on the slope" aria-valuemin={-180} aria-valuemax={180} aria-valuenow={Math.round(noseOff(set.heading))} aria-valuetext={noseWords(set.heading)}
      onKeyDown={key} onPointerDown={(e) => { hold.current = true; e.currentTarget.setPointerCapture(e.pointerId); to(e); }} onPointerMove={(e) => { if (hold.current) to(e); }} onPointerUp={() => { hold.current = false; }} onPointerCancel={() => { hold.current = false; }}>
      <circle className="ba-dial-plate" r="196" />
      {[-132, -88, -44, 0, 44, 88, 132].map((x) => <line key={x} className="ba-contour" x1={x} x2={x} y1={-Math.sqrt(196 ** 2 - x * x)} y2={Math.sqrt(196 ** 2 - x * x)} />)}
      <g transform={`rotate(${set.heading})`}>
        <FromAbove D={D} mast={mast} />
        <rect className="ba-foot" x={-wx} y={-wy} width={2 * wx} height={2 * wy} />
        <path className="ba-nose" d="M0 188L-24 148H24Z" />
      </g>
      <line className="ba-drop" x1={down - C[3] * Math.tan(rad(set.slope))} x2={Math.min(190, down)} y1={side} y2={side} />
      <circle className="ba-spot" cx={Math.min(190, down)} cy={side} r="13" />
    </svg>
  );
}
