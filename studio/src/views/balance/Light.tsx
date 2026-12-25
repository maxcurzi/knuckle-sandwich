/** How light may it be? Only the weight presses the first turn of the screw into the soil. */
import { memo, useMemo, useState } from "react";
import { Commentable, Figure, LineBody, num, Plate, seriesColor, useDesign, useSize, withUnit, type LineSeries, type RobotData, type RobotModel, type Way } from "../../kit";
import { Meter } from "./Meter";
import { Press } from "./Press";
import { Row } from "./Row";
import { firmest, lightest, onTurf, push } from "./sums";

const LEAST = 2000, MOST = 3500, WAYS: [Way, string][] = [["down", "Nose down"], ["across", "Across"], ["up", "Nose up"]];
export const Light = memo(function Light({ D, R }: { D: RobotData; R: RobotModel }) {
  const { manifest } = useDesign(), P = D.params, A = D.assume, soils = P.soil as { names: string[]; shear_kpa: number[] };
  const start = { grams: Math.round(D.centre[0]), slope: P.pull.max_slope_deg as number, way: "down" as Way, soil: Math.max(0, soils.shear_kpa.indexOf(P.pull.max_shear_kpa)) };
  const [set, setSet] = useState(start), { grams, slope, way, soil } = set, put = (q: Partial<typeof start>) => setSet((s) => ({ ...s, ...q }));
  const kpa = soils.shear_kpa[soil], name = soils.names[soil], need = R.startPush(kpa), give = push(R, grams, slope, way), times = give / need, want = A.soil_doubt, meant: number = P.pull.max_shear_kpa;
  const lifts = firmest(D, R, give), safe = firmest(D, R, give / want), lo = soils.shear_kpa[0], hi = soils.shear_kpa[soils.shear_kpa.length - 1];
  const x = useMemo(() => Array.from({ length: hi - lo + 1 }, (_, i) => lo + i), [lo, hi]);
  const needs = useMemo(() => x.map((k) => R.startPush(k)), [x, R]), wants = useMemo(() => needs.map((n) => n * want), [needs, want]), gives = useMemo(() => x.map(() => give), [x, give]);
  const top = Math.ceil((wants[wants.length - 1] + 2) / 5) * 5, y = useMemo((): [number, number] => [0, top], [top]);
  const places = [{ at: meant, say: "meant for up to" }, ...(lifts != null && lifts < hi ? [{ at: lifts, say: "starts in up to" }] : [])], marks = useMemo(() => [{ x: meant }, ...(lifts != null && lifts < hi ? [{ x: lifts }] : [])], [meant, lifts, hi]);
  const series = useMemo((): LineSeries[] => [{ name: "The weight can hold", y: gives, slot: 0 }, { name: "The first turn needs", y: needs, slot: 1 }, { name: `The same with ${withUnit(want, "x")} in reserve`, y: wants, quiet: true }], [gives, needs, wants, want]);
  const enough = lightest(R, kpa, slope, way, want, LEAST, MOST), lawn = manifest?.checks.find((c) => c.id === "check:wheel.pressure");
  const where = slope === 0 ? "on the level" : `on ${withUnit(slope, "deg")}, ${way === "down" ? "nose down" : way === "up" ? "nose up" : "across the slope"}`;
  const cut = (v: number | null) => (v == null ? lo : Math.min(hi, v)), share = (a: number, b: number) => Math.max(0, (b - a) / (hi - lo));
  const changed = (Object.keys(start) as (keyof typeof start)[]).some((k) => set[k] !== start[k]);
  // the design's own checks of the same thing: they count with the weight in its list of numbers, this page with the weight of the 3D model
  const holds = (g: number, deg: number) => num(push(R, g, deg, "down") / R.startPush(meant)), listed: number = P.body.target_mass;
  const own = [{ id: "check:pull.first_turn_slope", deg: start.slope }, { id: "check:pull.first_turn", deg: 0 }].map((q) => ({ ...q, value: manifest?.checks.find((c) => c.id === q.id)?.value ?? NaN }));
  const apart = own.every((q) => num(q.value) === holds(listed, q.deg)) && own.some((q) => num(q.value) !== holds(start.grams, q.deg));
  return (
    <section className="k-section" id="ba-light"><header><h2 className="k-h2">It cannot get much lighter</h2></header>
      <Plate role="dark" seed="lighter" className="ba-loud" hold={false}><p>A lighter robot would be kinder to the lawn. But then the screw would lift the robot instead of going in.</p></Plate>
      <p className="k-prose">The first turn of the corkscrew has to be pushed into the soil, and nothing but the robot’s own weight pushes. After that turn the screw pulls itself down.</p>
      <div className="ba-light">
        <div className="ba-scene">
          <Press D={D} slope={slope} way={way} need={need} give={give} soil={name} />
          <div className="ba-pick"><span>Soil in the picture</span><div className="k-seg" role="group" aria-label="Soil in the picture">{soils.names.map((n, i) => <button key={n} aria-pressed={soil === i} onClick={() => put({ soil: i })}>{n}, {withUnit(soils.shear_kpa[i], "kPa")}</button>)}</div></div>
          <p className="ba-say" role="status">{times < 1 ? <><b>The robot lifts itself.</b> In {name} soil {where}, the first turn needs {withUnit(need, "N")}. Its weight holds only {withUnit(give, "N")} down, then its wheels come off the ground.</>
            : times < want ? <><b>The screw goes in, but only just.</b> {where.charAt(0).toUpperCase() + where.slice(1)}, the weight holds {withUnit(times, "x")} the push that {name} soil needs. The design wants {withUnit(want, "x")}, because nobody knows the soil that well.</>
              : <><b>The screw goes in.</b> {where.charAt(0).toUpperCase() + where.slice(1)}, the weight holds {withUnit(times, "x")} the push that {name} soil needs, and the design wants {withUnit(want, "x")}.</>}</p>
          {apart && <p className="k-note">The design’s own checks say <Commentable as="span" look="inline" entity={own[0].id}>{withUnit(own[0].value, "x")}</Commentable> on {withUnit(own[0].deg, "deg")}, nose down, and <Commentable as="span" look="inline" entity={own[1].id}>{withUnit(own[1].value, "x")}</Commentable> on the level. They were worked out for {withUnit(listed, "g")}. The 3D model weighs {withUnit(start.grams, "g")}, and this page starts with that.</p>}
        </div>
        <div className="ba-ctl">
          <Row name="Weight of the robot, empty" value={grams} now={withUnit(grams / 1000, "kg")} min={LEAST} max={MOST} step={10} onChange={(v) => put({ grams: Math.abs(v - start.grams) <= 5 ? start.grams : v })} marks={[{ at: start.grams, say: `as designed, ${withUnit(start.grams / 1000, "kg")}`, strong: true }]} />
          <Row name="Slope" value={slope} now={withUnit(slope, "deg")} min={0} max={A.steepest} step={0.5} onChange={(v) => put({ slope: v })} marks={[{ at: start.slope, say: `steepest it pulls on, ${withUnit(start.slope, "deg")}` }]} />
          <div className="ba-pick"><span>Which way it points</span><div className="k-seg" role="group" aria-label="Which way it points">{WAYS.map(([k, t]) => <button key={k} aria-pressed={way === k} onClick={() => put({ way: k })}>{t}</button>)}</div></div>
          <div className="ba-pair">
            <Meter entity="check:pull.first_turn" name="Weight over the push needed" value={times} unit="x" limit={want} sense="min" margin={A.margin} top={3} note={enough == null ? `, and even ${withUnit(MOST / 1000, "kg")} would not do here` : enough > LEAST ? `, that takes ${withUnit(enough / 1000, "kg")} here` : ""} />
            {lawn?.limit != null && <Meter entity="check:wheel.pressure" name="Pressure on the lawn, bin full" value={onTurf(D, R, grams, A.full_bin_g).most} unit={lawn.unit} limit={lawn.limit} sense="max" margin={A.margin} top={lawn.limit * 1.3} />}
          </div>
          <button className="k-btn" disabled={!changed} onClick={() => setSet(start)}>Back to the design</button>
        </div>
      </div>
      <Figure entity="plot:balance.push" title="The push the first turn needs, and what the weight can hold" sub={`At ${withUnit(grams / 1000, "kg")}, ${where}`} legend={series.map((s) => ({ name: s.name, color: s.quiet ? "var(--quiet)" : seriesColor(s.slot!) }))}
        table={() => ({ head: [{ label: "Strength of the soil", unit: "kPa" }, ...series.map((s) => ({ label: s.name, unit: "N" }))], rows: x.map((k, i) => [k, ...series.map((s) => s.y[i])]) })}>
        <div className="ba-push"><LineBody entity="plot:balance.push" x={x} xAxis={{ label: "Strength of the soil", unit: "kPa" }} yAxis={{ label: "Push", unit: "N", domain: y }} height={300} marks={marks} series={series} /><Places at={places} lo={lo} hi={hi} /></div>
      </Figure>
      <div className="ba-band">
        <div className="ba-band-bar" aria-hidden="true"><i className="in" style={{ flexGrow: share(lo, cut(safe)) }} /><i className="just" style={{ flexGrow: share(cut(safe), cut(lifts)) }} /><i className="up" style={{ flexGrow: share(cut(lifts), hi) }} /></div>
        <ul className="fig-legend"><li><i className="bar in" />goes in, with the reserve{safe != null && safe > lo && safe < hi && <b>up to {withUnit(safe, "kPa")}</b>}</li><li><i className="bar just" />goes in, too little in hand</li><li><i className="bar up" />lifts the robot{lifts != null && lifts < hi && <b>from {withUnit(lifts, "kPa")}</b>}</li></ul>
      </div>
      <p className="k-note">The numbers of the soil are estimates, good to about a factor of two.</p>
    </section>
  );
});
/** What the dashed lines of the chart mean, written beside them and never across: the left one has its words on the left, the right one on the right. Where the paper
 *  ends the words change sides, and stand one below the other. The chart's own frame: 46 px on the left, 14 on the right. */
function Places({ at, lo, hi }: { at: { at: number; say: string }[]; lo: number; hi: number }) {
  const [box, w] = useSize<HTMLDivElement>(), WIDE = 98, px = (v: number) => 46 + ((v - lo) / (hi - lo)) * (w - 60);
  let taken: [number, number] | null = null;
  const rows = [...at].sort((a, b) => b.at - a.at).map((q, i, all) => {
    const x = px(q.at), right = x + WIDE < w, left = x - WIDE > 6, side = (i === 0 && all.length > 1 ? right : !left) ? "right" : "left";
    const span: [number, number] = side === "right" ? [x, x + WIDE] : [x - WIDE, x], low = taken != null && span[0] < taken[1] && span[1] > taken[0];
    taken = span; return { ...q, x, side, low };
  });
  return <div className="ba-places" ref={box}>{w > 0 && rows.map((q) => <span key={q.say} data-side={q.side} style={{ left: q.x, top: q.low ? 58 : 20 }}>{q.say}<b>{withUnit(q.at, "kPa")}</b></span>)}</div>;
}
