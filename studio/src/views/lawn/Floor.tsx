/** Does it leave weeds on the floor? A few slip off the screw, and most of these the robot finds again. The check itself tells the story, so that the page follows new outings. */
import { useMemo, useState } from "react";
import { Commentable, EntityLink, Explain, explain, Figure, num, plural, Plate, Slider, useEntity, useSize, withUnit, type Lawn } from "../../kit";
import { leftLying, sameRuns } from "./Lawns";
import { median } from "./tape";

/** 1.08 % reads "about 1 in 100" */
const often = (pc: number) => (pc >= 0.5 ? `about ${Math.round(pc)} in 100` : pc > 0 ? `about 1 in ${num(Number((100 / pc).toPrecision(1)))}` : "none");
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

export function Floor({ lawn }: { lawn: Lawn }) {
  const dropped = useEntity("check:mission.dropped").check, alone = useEntity("check:mission.alone").check, base = lawn.scenarios[0], typical = median(base.runs.map((r) => r.pulled)), one = Math.round(typical);
  const all = lawn.scenarios.filter((s) => !sameRuns(s.runs, base.runs)).flatMap((s) => s.runs), lying = leftLying(all), pulled = all.reduce((a, r) => a + r.pulled, 0), [n, setN] = useState(one);
  const pc = dropped?.value ?? (lying == null ? NaN : (100 * lying) / Math.max(1, pulled)), p = pc / 100, sure = Math.round(100 * (1 - (1 - p) ** n)), astray = lawn.scenarios.filter((s) => s.runs.some((r) => !r.docked));
  // the first sentence of the check is what the headline says already
  const { plain, how } = explain(dropped?.method ?? ""), then = plain.split(/(?<=[.!?])\s+/).slice(1).join(" ");
  return (
    <section className="k-section" id="lw-floor">
      <header><h2 className="k-h2">Does it leave weeds on the floor?</h2></header>
      <div className="lw-floor">
        {Number.isNaN(p) ? <p className="k-lead">Nobody counted it in these outings.</p> : <><Plate role="shout" tone={p > 0 ? "fail" : "pass"} seed="floor" className="lw-answer">
          <Commentable entity="check:mission.dropped"><b>{p > 0 ? cap(often(pc)) : "No"}</b><span>{p > 0 ? `pulled weeds ${Math.round(pc) > 1 ? "stay" : "stays"} on the grass. The target was none at all. ${then}` : `In the simulated outings no pulled weed stayed on the grass. ${then}`}</span></Commentable>
        </Plate>
        <div className="lw-odds">
          <h3 className="k-h3">How many would lie on your lawn?</h3>
          <label className="lw-ask"><span>Weeds pulled</span><output className="k-num">{num(n)}</output></label>
          <Slider label="Weeds pulled" value={n} min={1} max={Math.max(500, one * 5)} step={1} onChange={setN} />
          <p className="lw-tale">Of {plural(n, "weed")}, expect {n * p < 0.95 ? "less than one" : `about ${num(Math.round(n * p))}`} on the grass. The chance to find at least one is <b>{p > 0 && sure > 99 ? "more than 99" : p > 0 && sure < 1 ? "less than 1" : sure}%</b>.</p>
          <p className="k-note">Worked out in your browser, as if every weed had the same chance to stay behind. {n === one ? `This is ${one === typical ? "" : "about "}one outing as designed.` : <button className="k-link lw-back" onClick={() => setN(one)}>Back to one outing, {num(one)} weeds</button>}</p>
        </div></>}
      </div>
      {dropped && <p className="k-prose"><Explain c={{ ...dropped, method: how }} /></p>}
      <Every lawn={lawn} />
      <Handover lawn={lawn} />
      <div className="lw-floor">{alone && <div className="lw-alone">
        <h3 className="k-h3">Does it always come home?</h3>
        <p className="lw-tale"><Commentable as="span" look="inline" entity="check:mission.alone"><b>{withUnit(alone.value, alone.unit)}</b></Commentable> of all simulated outings end on the dock without help. The target was {withUnit(alone.limit, alone.unit)}. {astray.length > 0 && <>Among the outings above it needed help here: {astray.map((s) => `“${s.name}”, ${s.runs.filter((r) => !r.docked).length} of ${s.runs.length} outings`).join("; ")}.</>}</p>
        <p className="k-prose"><Explain c={alone} /></p>
      </div>}
      <Plate role="note" seed="rests" className="lw-rests"><h3 className="k-h3">What all of this rests on</h3><p>No robot has been built, and no weed has been pulled. The driving program ran on made-up lawns. The program that finds dandelions in a picture is not written yet: the outings assume that the screw lands close enough to the middle of the weed. See <EntityLink id="param:crown.error" /> and <EntityLink id="check:software.detector" />.</p></Plate></div>
    </section>
  );
}

/** Every weed of the outings as designed, one row per outing. */
function Every({ lawn }: { lawn: Lawn }) {
  const runs = useMemo(() => [...lawn.scenarios[0].runs].sort((a, b) => b.pulled - a.pulled), [lawn]), [box, w] = useSize<HTMLDivElement>(), most = Math.max(1, ...runs.map((r) => r.pulled)), fell = runs.reduce((a, r) => a + r.fell_on_lawn, 0), lying = leftLying(runs), total = runs.reduce((a, r) => a + r.pulled, 0);
  const step = Math.min(13, (w - 20) / most), h = Math.max(11, Math.min(15, step * 1.5)), r = Math.min(3.4, step * 0.36);
  const small = w > 0 ? runs.map((q, j) => Array.from({ length: q.pulled - q.fell_on_lawn }, (_, i) => `M${(8 + i * step - r).toFixed(1)} ${(j * h + h / 2).toFixed(1)}a${r} ${r} 0 1 0 ${2 * r} 0a${r} ${r} 0 1 0 ${-2 * r} 0`).join("")).join("") : "";
  return (
    <Figure entity="plot:lawn.dropped" title={`Every weed of the ${runs.length} outings as designed`} sub={<>{num(total)} weeds pulled. {num(fell)} slipped off the screw on the way to the bin{lying == null ? ". How many of these still lay on the grass at the end, nobody counted" : `, and ${lying ? num(lying) : "none"} of these still lay on the grass at the end`}. One row is one outing.</>}
      table={() => ({ head: [{ label: "Outing" }, { label: "Pulled" }, { label: "Slipped off" }, { label: "Still on the grass" }], rows: runs.map((q, i) => [i + 1, q.pulled, q.fell_on_lawn, q.left_lying]) })}>
      <div ref={box} className="lw-every">{w > 0 && <svg width={w} height={runs.length * h + 4} role="img" aria-label={`${num(total)} dots, ${num(fell)} of them marked as slipped off${lying == null ? "" : `, ${num(lying)} as still on the grass`}`}><path d={small} fill="var(--quiet)" />{runs.flatMap((q, j) => Array.from({ length: q.fell_on_lawn }, (_, i) => { const x = 8 + (q.pulled - q.fell_on_lawn + i * 1.6 + 0.7) * step, y = j * h + h / 2; return <path key={`${j}-${i}`} d={`M${x} ${y - 5}l5 5-5 5-5-5z`} fill={i < (q.left_lying ?? 0) ? "var(--ink)" : "none"} stroke="var(--ink)" strokeWidth={1.5} />; }))}</svg>}
        <ul className="fig-legend"><li><i className="dot" style={{ background: "var(--quiet)" }} />went into the bin</li><li><svg width="13" height="13" aria-hidden="true"><path d="M6.500 1.500l5 5-5 5-5-5z" fill="none" stroke="var(--ink)" strokeWidth={1.5} /></svg>{lying == null ? "slipped off" : "slipped off, and picked up again"}</li>{lying != null && <li><svg width="13" height="13" aria-hidden="true"><path d="M6.500 1.500l5 5-5 5-5-5z" fill="var(--ink)" stroke="var(--ink)" strokeWidth={1.5} /></svg>still on the grass</li>}</ul></div>
    </Figure>
  );
}

/** The closer look at single weeds and single loads: screw to bin, bin to mat. */
function Handover({ lawn }: { lawn: Lawn }) {
  const rows = Object.entries(lawn.handover), first = rows[0]?.[1]; if (!first) return null;
  return (
    <Figure entity="plot:lawn.handover" title="From the screw into the bin, and out again" sub="A second, finer simulation: single weeds with bendy roots and leaves. One box is one load that was emptied out."
      table={() => ({ head: [{ label: "Weeds" }, { label: "Loads" }, { label: "Weeds" }, { label: "Lost" }, { label: "Emptied" }, { label: "Emptied with some left inside" }, { label: "Most left inside" }], rows: rows.map(([k, v]) => [cap(k), v.loads, v.weeds, v.lost, v.emptied, v.loads_with_one_left_inside, v.most_left_inside]) })}>
      <ul className="lw-hand">{rows.map(([k, v]) => <li key={k}><b>{cap(k.split(",")[0])}</b><span className="lw-loads" aria-hidden="true">{Array.from({ length: v.emptied }, (_, i) => <i key={i} data-left={i < v.loads_with_one_left_inside || undefined} />)}</span><span>{v.lost ? `${v.lost} of ${v.weeds} weeds missed the bin` : `None of ${v.weeds} weeds missed the bin`}, {v.loads_with_one_left_inside} of {v.emptied} times something stayed inside</span></li>)}</ul>
      <p className="k-note">A filled box is a load that did not come out completely: up to {plural(Math.max(...rows.map(([, v]) => v.most_left_inside)), "weed")} stayed in the bin. Those are still in the robot and not on the lawn.</p>
    </Figure>
  );
}
