/** How long one battery lasts, what decides it, and how to put in the next one. */
import { useCallback, useMemo, useRef, useState } from "react";
import { calm, CheckMargins, Commentable, hasFile, LayerFails, StatusMark, useArtifact, useDesign, useRobot, withUnit, type Lawn as Lawns, type RobotData, type RobotModel } from "../../kit";
import { Dial } from "./Dials";
import { Energy, Time } from "./Energy";
import { Lawn } from "./Lawn";
import { designOf, goalOf, knobs, minutes, presets, reaches, run, same, statusOf, type KnobId, type Setting } from "./sums";
import { Swap } from "./Swap";
import { Tornado } from "./Tornado";
import "./bt.css";

export default function View() {
  const { D, R, error } = useRobot();
  if (!D || !R) return <p className="k-note">{error || "Loading…"}</p>;
  return <Battery D={D} R={R} />;
}

function Battery({ D, R }: { D: RobotData; R: RobotModel }) {
  const { manifest } = useDesign(), ks = useMemo(() => knobs(D, R), [D, R]), days = useMemo(() => presets(D), [D]), home = useMemo(() => designOf(D), [D]), goal = goalOf(D);
  const [set, setSet] = useState<Setting>(home), top = useRef<HTMLElement>(null);
  const change = useCallback((id: KnobId, v: number) => setSet((s) => (s[id] === v ? s : { ...s, [id]: v })), []);
  const h = run(R, set), status = statusOf(D, h), day = days.find((d) => same(d.set, set)), atHome = same(home, set);
  // the lawn is as long as the best that these sliders can give
  const span = useMemo(() => { const best = { ...home }; for (const r of reaches(R, ks, home)) best[r.knob.id] = r.at[r.best]; return Math.ceil(run(R, best) * 2) / 2; }, [R, ks, home]);
  const empty = D.centre[0], full = empty + D.assume.full_bin_g, most = ks.find((k) => k.id === "pulls")!.max;

  // which of the changes costs most: put one after the other back to the design
  const moved = ks.filter((k) => Math.abs(set[k.id] - k.design) > k.step / 2).map((k) => ({ k, costs: run(R, { ...set, [k.id]: k.design }) - h })).sort((a, b) => Math.abs(b.costs) - Math.abs(a.costs));
  const first = moved[0], why = !first ? "This is the robot as designed: a new battery at 20 °C on normal grass." : Math.abs(first.costs) * 60 < 0.5 ? "What you changed makes no difference here."
    : `${cap(first.k.blame(set[first.k.id]))} ${first.costs > 0 ? "costs" : "gives you"} ${moved.length > 1 ? "the most of what you changed, " : ""}${minutes(first.costs)}.`;
  const verdict = Math.abs(h - goal) * 60 < 0.5 ? "Just the two hours" : h > goal ? `${minutes(h - goal)} to spare` : `${minutes(goal - h)} too short`;

  const checks = (manifest?.checks ?? []).filter((c) => /^check:battery\./.test(c.id)), said = checks.find((c) => c.id === "check:battery.run_double");
  const rows = useMemo(() => reaches(R, ks, set), [R, ks, set]), big = rows[0], small = rows.at(-1)!, pullsHelp = run(R, { ...set, pulls: most }) > run(R, { ...set, pulls: 0 });
  // what the hardest day would need: the draw of the electronics that makes it last exactly as long as asked
  const worst = days.find((d) => d.id === "worst")!, wh = R.energy(worst.set).wh, thinks = wh.computer + wh.other, cut = (R.available(worst.set) - (wh.driving + wh.steering + wh.pulling)) / thinks, worstH = run(R, worst.set);
  const show = (s: Setting) => { setSet(s); top.current?.scrollIntoView({ behavior: calm() ? "auto" : "smooth", block: "start" }); };

  const { data: lawns } = useArtifact<Lawns>(hasFile(manifest, "lawn.json") ? "lawn.json" : "robot.json");
  const sim = useMemo(() => {
    const all = lawns?.scenarios?.[0]?.runs, free = lawns?.scenarios?.find((s) => /no two-hour limit/i.test(s.name))?.runs;
    if (!all?.length || !free?.length) return null;
    const out = free.map((r) => Object.values(r.minutes).reduce((a, b) => a + b, 0) / 60);
    return { wh: all.reduce((a, r) => a + r.battery_wh, 0) / all.length, from: Math.min(...out), to: Math.max(...out), n: all.length };
  }, [lawns]);

  return (
    <div className="page bt">
      <LayerFails layer="board" />
      <section className="bt-top" ref={top} aria-label="Hours on one battery">
        <div className="bt-left">
          <div className="bt-pic">
            <div className="bt-head">
              <Commentable entity="req:hours" className="bt-big"><strong>{withUnit(h, "h").replace(/ h$/, "")}<small> h</small></strong></Commentable>
              <div className="bt-said"><StatusMark status={status} label={verdict} /><p aria-live="polite">{why}</p></div>
            </div>
            <Commentable entity="plot:battery.lawn"><Lawn hours={h} goal={goal} span={span} set={set} most={most} empty={empty} full={full} status={status} say={`A lawn measured in hours. The robot gets as far as ${withUnit(h, "h")}; the flag stands at ${withUnit(goal, "h")}.`} /></Commentable>
          </div>
          <div className="bt-under"><Energy D={D} R={R} set={set} /></div>
        </div>
        <div className="bt-ctl">
          <div className="bt-days" role="group" aria-label="Days to try">
            {days.map((d) => <button key={d.id} className="k-btn" aria-pressed={day?.id === d.id} onClick={() => setSet(d.set)}><b>{d.name}</b><span>{d.what}</span><em>{withUnit(run(R, d.set), "h")}</em></button>)}
          </div>
          {day?.more && <p className="k-note">{day.more}</p>}
          <div className="bt-ctl-top"><span className="k-note"><svg viewBox="0 0 10 8" width="10" height="8" aria-hidden="true"><path d="M5 0 10 8H0z" fill="currentColor" /></svg> is the design’s own value</span><button className="k-btn" disabled={atHome} onClick={() => setSet(home)}>Back to the design</button></div>
          <div className="bt-dials">{ks.map((k) => <Dial key={k.id} knob={k} value={set[k.id]} means={k.means(set[k.id], set)} onChange={change} />)}</div>
          <p className="k-note">With the sliders at the design’s values this is the design’s own result. Everything you move is worked out in your browser with the same sums. The lawn is a picture; the hours are read at the small pointer under the line.</p>
        </div>
      </section>
      <Time D={D} R={R} set={set} />

      <section className="k-section"><header><h2 className="k-h2">What costs most</h2><span className="bt-now">now <b>{withUnit(h, "h")}</b></span></header>
        <p className="k-lead">{big.knob.subject} makes the biggest difference: anything from {withUnit(big.h[big.worst], "h")} to {withUnit(big.h[big.best], "h")}. {small.knob.subject} makes the smallest. {small.knob.id === "pulls" && pullsHelp && "More weeds even make the battery last a little longer: while the screw works the wheels stand still, and the wheels need more."}</p>
        <Tornado goal={goal} now={h} rows={rows} set={set} span={span} onChange={change} />
      </section>

      <section className="k-section"><header><h2 className="k-h2">Does it last two hours?</h2><span className="k-note">Calculated, never measured</span></header>
        <CheckMargins checks={checks} empty="No run times have been checked yet." />
        <div className="bt-fix">
          {worstH < goal ? <p>One day is lost: an aged battery, 5 °C and long grass together miss the two hours by {minutes(goal - worstH)}. {cut > 0 && cut < 1 && <>It would just last if everything electronic drew {Math.ceil((1 - cut) * 100)}% less. A second battery solves it too. </>}</p> : <p>Even the hardest of these days lasts the two hours.</p>}
          <button className="k-btn" onClick={() => show(worst.set)}>Set the sliders to that day</button>
        </div>
        {said && <p className="k-note bt-wide">“Electronics drawing twice as much” counts all of them, not only camera and computer: lamps, radio, sensors and resting motors too. The slider does the same.</p>}
        {sim && <Commentable entity="check:battery.run_new_20" as="p" className="k-prose">A second opinion comes from the simulated lawns. There, two hours took {withUnit(sim.wh, "Wh")} on average over {sim.n} outings, against {withUnit(D.energy.total_wh, "Wh")} in this calculation. With no clock to call it home, a new battery kept the robot out for {withUnit(sim.from, "h")} to {withUnit(sim.to, "h")}. So the calculation is on the careful side of the simulation. Neither has met a real lawn.</Commentable>}
      </section>

      <Swap />
    </div>
  );
}
const cap = (s: string) => s.replace(/^./, (c) => c.toUpperCase());
