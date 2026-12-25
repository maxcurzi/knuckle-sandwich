/** Gentle on the lawn: what the four wheels press with, against what young turf takes. */
import { useDesign, withUnit, type RobotData, type RobotModel } from "../../kit";
import { FromAbove } from "./Outline";
import { Meter } from "./Meter";
import { Row } from "./Row";
import { onTurf } from "./sums";

export function Lawn({ D, R, load, mast, onLoad }: { D: RobotData; R: RobotModel; load: number; mast: [number, number] | null; onLoad: (g: number) => void }) {
  const { manifest } = useDesign(), check = manifest?.checks.find((c) => c.id === "check:wheel.pressure"), full = D.assume.full_bin_g, t = onTurf(D, R, D.centre[0], load), w = D.params.wheel, may = check?.limit;
  if (!check || may == null) return null;
  const worst = t.wheels.reduce((a, b) => (b.kpa > a.kpa ? b : a));
  return (
    <section className="k-section" id="ba-lawn"><header><h2 className="k-h2">Gentle on the lawn</h2></header>
      <div className="ba-lawn">
        <svg className="ba-patches" viewBox="-210 -150 420 300" role="img" aria-label={`Pressure under the wheels from above, nose at the top: ${t.wheels.map((q) => withUnit(q.kpa, "kPa")).join(", ")}`}>
          <g transform="rotate(180)"><FromAbove D={D} mast={mast} faint /></g>
          {t.wheels.map((q) => <g key={`${q.sx}${q.sy}`} transform={`translate(${-q.sx * w.x} ${q.sy * w.y})`}>
            <rect className="ba-patch" x={-t.wide / 2} y={-t.long / 2} width={t.wide} height={t.long} /><rect className="ba-patch on" x={-t.wide / 2} y={-t.long / 2} width={t.wide} height={t.long} fillOpacity={Math.min(1, q.kpa / may)} />
            <text x={-q.sx * 28} y="5" textAnchor={q.sx > 0 ? "end" : "start"} className={q === worst ? "strong" : ""}>{withUnit(q.kpa, "kPa")}</text></g>)}
          <text y={-134} textAnchor="middle" className="small">nose</text>
        </svg>
        <div className="ba-ctl">
          <p className="ba-say" role="status"><b>{worst.sy < 0 ? "The front wheels press hardest." : "The back wheels press hardest."}</b> {load === 0 ? "The bin is empty, and the battery sits in the nose." : worst.sy < 0 ? "The battery in the nose still weighs more than the weeds behind." : "The weeds in the bin now weigh more than the battery in the nose."}</p>
          <Row name="Weeds in the bin" value={load} now={load === 0 ? "empty" : load >= full ? `${withUnit(load, "g")}, full` : withUnit(load, "g")} min={0} max={full} step={10} onChange={onLoad} />
          <Meter entity={check.id} name="Under the hardest pressed wheel" value={worst.kpa} unit={check.unit} limit={may} sense="max" margin={D.assume.margin} top={may * 1.3} />
          <p className="k-note">Young turf is the softest of the soils this design is worked out for. It should give way only under {D.assume.soil_safety} times the {withUnit(may, check.unit)}. The design’s own check is made with a full bin.</p>
        </div>
      </div>
    </section>
  );
}
