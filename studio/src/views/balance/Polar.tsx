/** In every direction: how steep before it goes over. From above, nose at the top; the distance from the middle is the slope. The dot is the page's own setting and can be dragged. */
import { useMemo, useRef, type ReactNode } from "react";
import { Figure, num, seriesColor, useSize, withUnit, type RobotData, type RobotModel } from "../../kit";
import { FromAbove } from "./Outline";
import { clamp, deg, rad, round360 } from "./sums";
import { MOST_SLOPE, type Setting } from "./tilt";

const RIM = 49, HEADS = Array.from({ length: 181 }, (_, i) => i * 2);
/** a robot heading on this chart: its back is at the bottom, and seen from above its x side lies on the left */
const at = (h: number, r: number): [number, number] => [-Math.cos(rad(h)) * r, Math.sin(rad(h)) * r];
/** where the rings carry their numbers: towards the corner without the antenna. And where the dashed one does: beside the body, clear of every outline */
const RINGS = 45, WANTED = 22;
export function Polar({ D, R, set, mast, onMove, children }: { D: RobotData; R: RobotModel; set: Setting; mast: [number, number] | null; onMove: (slope: number, heading: number) => void; children?: ReactNode }) {
  const [box, w] = useSize<HTMLDivElement>(), hold = useRef(false), H = Math.min(w, 430), k = (H / 2 - 20) / RIM;
  const curve = useMemo(() => (load: number) => HEADS.map((h) => at(h, R.tipAngle(load, h) * k).map((v) => v.toFixed(1)).join(" ")).join("L"), [R, k]);
  const empty = useMemo(() => curve(0), [curve]), loaded = useMemo(() => curve(set.load), [curve, set.load]);
  const wants = `What the design wants, ${withUnit(R.tipNeeded, "deg")}`, names = [set.load ? "With this bin" : "Empty bin", ...(set.load ? ["Empty bin"] : []), wants], dot = at(set.heading, set.slope * k), over = set.slope > R.tipAngle(set.load, set.heading);
  const move = (e: { clientX: number; clientY: number }) => {
    const b = box.current!.getBoundingClientRect(), x = -(e.clientX - b.left - w / 2), y = e.clientY - b.top - H / 2, raw = round360(deg(Math.atan2(y, x))), square = Math.round(raw / 90) * 90;
    onMove(clamp(Math.round((Math.hypot(x, y) / k) * 2) / 2, 0, MOST_SLOPE), round360(Math.abs(raw - square) < 4 ? square : Math.round(raw)));
  };
  // an empty bin needs one column of numbers, not the same one twice
  const loads = set.load ? [0, set.load] : [0];
  const table = () => ({ head: [{ label: "This side points down the slope" }, ...loads.map((g) => ({ label: g ? `Bin with ${withUnit(g, "g")}` : "Empty bin", unit: "deg" }))],
    rows: [[270, "nose"], [292.5, ""], [315, "between nose and side"], [337.5, ""], [0, "side without the antenna"], [45, "between that side and back"], [90, "back"], [135, "between back and antenna side"], [180, "side with the antenna"], [225, "between antenna side and nose"]].filter((q) => q[1]).map(([h, n]) => [n, ...loads.map((g) => R.tipAngle(g, h as number))]) });
  return (
    <Figure entity="plot:balance.tipping" title="How steep before it goes over, in every direction" sub="Seen from above, nose at the top. Further out is steeper." table={table}
      legend={names.map((name) => ({ name, color: name === wants ? "var(--ink)" : name === "Empty bin" && set.load ? "var(--quiet)" : seriesColor(0) }))}>
      <div className="plot ba-polar" ref={box} style={{ height: H || 340 }}>
        {w > 0 && <svg width={w} height={H} role="img" aria-label={`Slope at which the robot goes over: ${[["nose", 270], ["back", 90], ["side", 0]].map(([n, h]) => `over its ${n} at ${withUnit(R.tipAngle(set.load, h as number), "deg")}`).join(", ")}`}
          onPointerDown={(e) => { if (e.pointerType === "touch" && !(e.target as Element).closest(".ba-grab")) return; hold.current = true; e.currentTarget.setPointerCapture(e.pointerId); move(e); }}
          onPointerMove={(e) => { if (hold.current) move(e); }} onPointerUp={() => { hold.current = false; }} onPointerCancel={() => { hold.current = false; }} onClick={move}>
          <g transform={`translate(${w / 2} ${H / 2})`}>
            {[10, 20, 30, 40].map((r) => <circle key={r} className="ba-ring" r={r * k} />)}
            <g transform={`rotate(180) scale(${(23 * k) / 125})`}><FromAbove D={D} mast={mast} faint /></g>
            <path d={`M${loaded}Z`} fill={seriesColor(0)} fillOpacity={0.09} stroke="none" />
            {set.load > 0 && <path d={`M${empty}Z`} fill="none" stroke="var(--quiet)" strokeWidth={1.75} />}
            <circle className="ba-need" r={R.tipNeeded * k} />
            <path d={`M${loaded}Z`} fill="none" stroke={seriesColor(0)} strokeWidth={2.5} strokeLinejoin="round" />
            {[10, 20, 30, 40].map((r) => ([0, set.load].every((l) => Math.abs(R.tipAngle(l, RINGS) - r) * k > 13) ? <OnPaper key={r} at={at(RINGS, r * k)} say={`${num(r)}°`} /> : null))}
            <OnPaper at={at(WANTED, R.tipNeeded * k)} say={withUnit(R.tipNeeded, "deg")} strong />
            {([[270, 0, -16], [90, 0, 16], [0, -24, 0], [180, 24, 0]] as const).map(([h, dx, dy]) => {
              const v = R.tipAngle(set.load, h), p = at(h, v * k), x = p[0] + dx, y = p[1] + dy, near = Math.hypot(x - dot[0], y - dot[1]) < 34; // the dot is on its way through: step aside
              return <OnPaper key={h} at={[x + (near && !dx ? 38 : 0), y - (near && dx ? 26 : 0)]} say={withUnit(v, "deg")} strong />;
            })}
            <text textAnchor="middle" y={-H / 2 + 11}>over its nose</text><text textAnchor="middle" y={H / 2 - 4}>over its back</text>
            <line className="ba-ray" x2={dot[0]} y2={dot[1]} />
            <g className="ba-grab" transform={`translate(${dot[0].toFixed(1)} ${dot[1].toFixed(1)})`}><circle r="26" fill="transparent" /><circle className="ba-dot" r="10" />{over && <path className="ba-cross" d="M-4.500 -4.500L4.500 4.500M4.500 -4.500L-4.500 4.500" />}</g>
          </g>
        </svg>}
      </div>
      {children}
    </Figure>
  );
}
/** A number on a plain piece of paper, so that no line runs through it, like the heights on a hiking map. */
function OnPaper({ at: [x, y], say, strong }: { at: [number, number]; say: string; strong?: boolean }) {
  const wide = say.length * 6.6 + 8;
  return <g transform={`translate(${x.toFixed(1)} ${y.toFixed(1)})`}><rect className="ba-paper" x={-wide / 2} y={-9} width={wide} height={18} /><text className={strong ? "lab" : ""} textAnchor="middle" y="4.5">{say}</text></g>;
}
