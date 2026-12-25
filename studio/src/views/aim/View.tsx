import { useMemo, useState } from "react";
import { Commentable, ConfidenceMark, Explain, Figure, LayerFails, LineBody, num, Plate, seriesColor, StatusMark, TalkMark, useCommentable, useDesign, useRobot, withUnit, type CrownRule, type RobotModel } from "../../kit";
import { Eye } from "./Eye";
import { half } from "./field";
import { Hail } from "./Hail";
import { LANDINGS, useLast, useSums, type Get, type Setting, type Shares } from "./sums";
import "./aim.css";

const ERRORS: [number, number] = [1, 12], BORES: [number, number] = [16, 40], XS = Array.from({ length: 23 }, (_, i) => ERRORS[0] + i * 0.5);
/** mission/crown.py: nobody knows yet what a coil does to a crown that it only half catches. The simulations use the middle one. */
const RULES: { id: CrownRule; name: string; say: string }[] = [
  { id: "clipped", name: "Strict", say: "The whole crown must lie inside. If the wire touches it anywhere, the weed is lost." },
  { id: "line", name: "In between", say: "The further the wire cuts into the crown, the smaller the chance. With its middle under the wire there is none." },
  { id: "centre", name: "Generous", say: "It is enough if the middle of the crown lies inside." },
];
const of100 = (x: number) => Math.round(x * 100), weeds = (n: number) => `${n} ${n === 1 ? "weed" : "weeds"}`;
/** a cost in weeds per hundred, as people say it */
const cost = (x: number) => { const n = Math.round(x * 100); return n < 1 ? "less than one weed" : weeds(n); };

export default function View() {
  const { D, R, error } = useRobot(), { manifest } = useDesign();
  if (!D || !R || !manifest) return <p className="k-note">{error || "Loading…"}</p>;
  return <Page key={manifest.variant} R={R} D={D} manifest={manifest} />;
}

function Page({ R, D, manifest }: { R: RobotModel; D: NonNullable<ReturnType<typeof useRobot>["D"]>; manifest: NonNullable<ReturnType<typeof useDesign>["manifest"]> }) {
  const entity = (id: string) => manifest.entities.find((e) => e.id === id), check = (id: string) => manifest.checks.find((c) => c.id === id);
  const goal = Number(entity("param:crown.error")?.value ?? manifest.metrics.aim_error_mm), student: number = D.params.camera.crown_error_mm, bore: number = D.params.screw.inside_d, [lo, hi] = D.crown.radius_mm;
  const design: Setting = { error: goal, bore, rule: "line" }, [set, setSet] = useState<Setting>(design), put = (p: Partial<Setting>) => setSet((s) => ({ ...s, ...p }));
  const asDesigned = set.error === goal && set.bore === bore && set.rule === "line";

  const get = useSums(R, useMemo(() => {
    const s = (error: number, rule = set.rule, b = set.bore): Setting => ({ error, bore: b, rule });
    return [[s(set.error), s(goal, "line", bore), s(student, "line", bore)], [s(set.error + 1)], RULES.map((r) => s(set.error, r.id)), [s(goal), s(student)], XS.map((x) => s(x))];
  }, [set, goal, student, bore]));
  const now = useLast(get(set)), more = useLast(get({ ...set, error: set.error + 1 })), atGoal = useLast(get(design)), atStudent = useLast(get({ ...design, error: student }));
  const hereGoal = useLast(get({ ...set, error: goal })), hereStudent = useLast(get({ ...set, error: student }));
  const rules = useLast(useRules(get, set));
  const curve = useLast(useCurve(get, set));
  const detector = check("check:software.detector"), drivers = check("check:software.drivers"), [why, setWhy] = useState(false);
  /** weeds of a hundred in the simulated outings, rounded like the number in the head of the page */
  const lawn = ["param:mission.first_try", "param:mission.after_retry"].map((id) => { const v = entity(id)?.value; return typeof v === "number" ? Math.round(v) : null; });

  return (
    <div className="page aim">
      <Plate role="shout" tone="unknown" as="section" seed="aim-goal" className="aim-shout" aria-label="Not known yet">
        <b>{withUnit(goal, "mm")} is our goal, and nobody has measured it.</b>
        <button className="k-btn aim-why" aria-expanded={why} aria-controls="aim-why" onClick={() => setWhy(!why)}>{why ? "Close" : "Why"}</button>
        {why && <p id="aim-why">The program that finds dandelions in the picture and aims at them is not written yet, so there is nothing to measure.</p>}
      </Plate>

      <Hail R={R} D={D} set={set}>
        <p className="aim-lead">The screw does not land in the same place each time. If it typically scatters by <Commentable as="span" look="inline" entity="param:crown.error">{withUnit(goal, "mm")}</Commentable> along and {withUnit(goal, "mm")} across, half of the landings are more than {withUnit(Number(half(goal).toFixed(1)), "mm")} off. <b>Counting aim alone, {atGoal ? of100(atGoal[0]) : "…"} of 100 weeds then come out at the first try.</b>{lawn[0] != null && <> With stones, soil and lost weeds it is <Commentable as="span" look="inline" entity="param:mission.first_try">{lawn[0]}</Commentable>, the number above.</>} At <Commentable as="span" look="inline" entity="param:camera.crown_error_mm">{withUnit(student, "mm")}</Commentable>, as reported for the closest student robot, aim alone leaves only {atStudent ? of100(atStudent[0]) : "…"}.</p>
        <div className="aim-ctls">
          <div className="aim-ctl"><label htmlFor="aim-e"><b>Aiming error</b><output htmlFor="aim-e" className="k-num">{withUnit(set.error, "mm")}</output></label>
            <Range id="aim-e" value={set.error} min={ERRORS[0]} max={ERRORS[1]} step={0.1} onChange={(v) => put({ error: v })} />
            <div className="aim-quick"><button className="k-btn small" aria-pressed={set.error === goal} onClick={() => put({ error: goal })}>{withUnit(goal, "mm")}, our goal</button><button className="k-btn small" aria-pressed={set.error === student} onClick={() => put({ error: student })}>{withUnit(student, "mm")}, student robot</button></div></div>
          <div className="aim-ctl"><label htmlFor="aim-b"><b>Opening of the corkscrew</b><output htmlFor="aim-b" className="k-num">{withUnit(set.bore, "mm")}</output></label>
            <Range id="aim-b" value={set.bore} min={BORES[0]} max={BORES[1]} step={1} onChange={(v) => put({ bore: v })} /></div>
          <div className="aim-ctl"><b id="aim-r">When does a crown count as caught?</b>
            <div className="k-seg" role="group" aria-labelledby="aim-r">{RULES.map((r) => <button key={r.id} aria-pressed={set.rule === r.id} onClick={() => put({ rule: r.id })}>{r.name}</button>)}</div>
            <p className="k-note">{RULES.find((r) => r.id === set.rule)!.say}{set.rule === "line" && " The simulations use this one."}</p></div>
          <button className="k-btn aim-reset" disabled={asDesigned} onClick={() => setSet(design)}>{asDesigned ? "This is the design" : "Back to the design"}</button>
        </div>
        <div className="aim-res">
          <Tally now={now} />
          <p className="aim-now">{now && <>Half of all landings lie inside the dashed circle, closer than <b>{withUnit(Number(half(set.error).toFixed(1)), "mm")}</b> to the middle. {more && <>One more millimetre of error would cost <b>{cost(now[0] - more[0])}</b> in a hundred at the first try, and {cost(now[1] - more[1])} after a second one.</>}{set.bore !== bore && ` A ${set.bore > bore ? "wider" : "narrower"} corkscrew also leaves a ${set.bore > bore ? "bigger" : "smaller"} hole, ${set.bore + 2 * D.params.screw.wire_d} mm across instead of ${bore + 2 * D.params.screw.wire_d}. Whether this robot could turn it in is not worked out here.`}</>}</p>
          {lawn[1] != null && atGoal && <p className="k-note">This page looks at aim alone, which gives the design {of100(atGoal[1])} of 100 after a second try. In the simulated two hours on a lawn, where stones, soil and lost weeds count as well, it is <Commentable as="span" look="inline" entity="param:mission.after_retry">{lawn[1]}</Commentable>.</p>}
        </div>
      </Hail>

      <section className="k-section"><header><h2 className="k-h2">Three ways to judge a near miss</h2></header>
        <p className="k-prose">Nobody knows yet what the wire does to a crown that it only half catches. These three rules span the range until somebody tries the corkscrew in a real lawn. The simulations use the middle one. Press a rule to use it on the whole page.</p>
        <div className="aim-rules" role="group" aria-label="Rule">{RULES.map((r) => <button key={r.id} aria-pressed={set.rule === r.id} onClick={() => put({ rule: r.id })}>
          <Clip R={R} rule={r.id} bore={set.bore} wire={D.params.screw.wire_d} r={(lo + hi) / 2} />
          <span className="aim-rule-t"><b>{r.name}</b><span>{r.say}</span></span>
          <span className="aim-rule-n">{rules ? <><b className="k-num">{of100(rules[r.id][0])}</b> of 100, then <b className="k-num">{of100(rules[r.id][1])}</b></> : "…"}</span></button>)}</div>
        <p className="k-note">The two numbers: out at the first try, then out after a second one, with the aiming error and the opening set above. The small picture shows the same half caught crown each time, and what the rule makes of it.</p>
      </section>

      <section className="k-section"><header><h2 className="k-h2">What a millimetre costs</h2></header>
        <p className="k-lead">From {withUnit(goal, "mm")} to {withUnit(student, "mm")} every extra millimetre costs about <b>{hereGoal && hereStudent ? cost((hereGoal[0] - hereStudent[0]) / (student - goal)) : "…"}</b> in a hundred at the first try{set.bore !== bore || set.rule !== "line" ? " with these settings" : ""}. A second try wins some of them back.</p>
        {curve ? <Figure entity="plot:aim.error" title="Weeds out of the lawn, of every hundred" sub={`Opening ${set.bore} mm, rule “${RULES.find((r) => r.id === set.rule)!.name}”`} legend={curve.map((s) => ({ name: s.name, color: seriesColor(s.slot) }))}
          table={() => ({ head: [{ label: "Aiming error", unit: "mm" }, ...curve.map((s) => ({ label: s.name }))], rows: XS.map((x, i) => [x, ...curve.map((s) => s.y[i])]) })}>
          <Flags goal={goal} student={student} now={set.error} />
          <LineBody entity="plot:aim.error" x={XS} xAxis={{ label: "Aiming error", unit: "mm", domain: ERRORS }} yAxis={{ label: "Weeds of 100", domain: [0, 100], ticks: [0, 25, 50, 75, 100] }} height={290} series={curve} marks={[{ x: goal }, { x: student }, { x: set.error }]} />
        </Figure> : <p className="k-note aim-curve">Working out the curve…</p>}
        <div className="aim-two">
          <p className="k-prose">The second try helps less than the first. We assume that {D.crown.own_share === 0.5 ? "half" : `${of100(D.crown.own_share)}%`} of the scatter comes from the plant itself, so a second look gets that part wrong again. We also assume that {of100(1 - D.crown.root_holds)} of 100 well caught roots break. Both are guesses.</p>
          <p className="k-prose">Read the <Commentable as="span" look="inline" entity="param:camera.crown_error_mm">{withUnit(student, "mm")}</Commentable> with care. The student robot's builders reported it, and our notes do not say how they measured. Here an error counts along and across, each by itself. If theirs is the straight distance on average, it belongs at {num(Number((student / Math.sqrt(Math.PI / 2)).toFixed(1)))} mm on this curve.</p>
        </div>
      </section>

      <section className="k-section"><header><h2 className="k-h2">The last bit is driven blind</h2></header>
        <p className="k-prose">The camera sits at the nose and looks forwards. The corkscrew works in the middle of the robot. Move the weed and see when the camera loses it.</p>
        <Eye D={D} goal={goal} />
      </section>

      <section className="k-section"><header><h2 className="k-h2">What is missing, and what fails</h2></header>
        <p className="k-prose">The robot cannot find a single weed without these two programs, and neither is written yet. Everything above says how well they will have to work.</p>
        <div className="aim-open">{[detector, drivers].map((c) => c && <Open key={c.id} c={c} />)}
          {(() => { const e = entity("param:screw.inside_d"); return e && <Commentable entity={e.id} className="aim-q"><StatusMark status="unknown" label="To be measured" /><b>The opening itself</b><p>{withUnit(e.value, e.unit)} is our reading. {e.note}</p><ConfidenceMark confidence={e.confidence} source={e.source} /></Commentable>; })()}</div>
        <LayerFails layer="bay" />
        <p className="k-note">The shares, the curve and the thrown crowns are worked out in your browser, with the same formulas as the robot's own programs. The shares use {num(LANDINGS)} landings per setting and always the same random numbers, so a number changes only when you change something. None of it was tried on a real lawn.</p>
      </section>
    </div>
  );
}

function useRules(get: Get, set: Setting) {
  const v = RULES.map((r) => get({ ...set, rule: r.id })); return v.every(Boolean) ? ({ clipped: v[0]!, line: v[1]!, centre: v[2]! } as Record<CrownRule, Shares>) : undefined;
}
function useCurve(get: Get, set: Setting) {
  const v = XS.map((x) => get({ ...set, error: x }, true)), ready = v.every(Boolean), id = `${set.bore}/${set.rule}/${ready}/${XS.every((x) => get({ ...set, error: x }))}`;
  return useMemo(() => (ready ? [{ name: "After a second try", y: v.map((s) => s![1] * 100), slot: 2 }, { name: "At the first try", y: v.map((s) => s![0] * 100), slot: 0 }] : undefined), [id]);
}
function Range({ id, value, min, max, step, onChange }: { id: string; value: number; min: number; max: number; step: number; onChange: (v: number) => void }) {
  return <input id={id} className="k-range" type="range" min={min} max={max} step={step} value={value} style={{ ["--v" as string]: `${((value - min) / (max - min)) * 100}%` }} onChange={(e) => onChange(Number(e.target.value))} />;
}

/** The names of the dashed lines stand above the chart, each over its own line, so none of them lies on a line or on a curve. */
function Flags({ goal, student, now }: { goal: number; student: number; now: number }) {
  const flag = (x: number, text: string, cls = "") => <span className={cls} style={{ ["--f" as string]: (x - ERRORS[0]) / (ERRORS[1] - ERRORS[0]) }}><b>{text}, {num(x)} mm</b></span>;
  return <div className="aim-flags k-num" aria-hidden="true">{now !== goal && now !== student && flag(now, "now", "now")}{flag(goal, "goal", "goal")}{flag(student, "student robot")}</div>;
}

/** A hundred weeds, one mark each: out at once, out after a second try, still there. */
function Tally({ now }: { now: Shares | undefined }) {
  const a = now ? of100(now[0]) : 0, b = now ? of100(now[1]) : 0, one = useCommentable("plot:aim.hundred");
  return (
    <div className="aim-tally" aria-busy={!now} {...one.props}>
      <h3 className="k-h3">Of 100 dandelions<TalkMark count={one.e.open} /></h3>
      <div className="aim-big"><p className="a"><b className="k-num">{now ? a : "…"}</b><span>come out at the first try</span></p><p className="b"><b className="k-num">{now ? b : "…"}</b><span>after a second try</span></p><p className="c"><b className="k-num">{now ? 100 - b : "…"}</b><span>stay in the lawn</span></p></div>
      <svg className="aim-100" viewBox="0 0 200 50" role="img" aria-label={now ? `${a} at the first try, ${b - a} more at the second, ${100 - b} stay` : "Being worked out"}>{Array.from({ length: 100 }, (_, i) => { const x = (i % 20) * 10 + 5, y = Math.floor(i / 20) * 10 + 5; return i < a ? <circle key={i} className="a" cx={x} cy={y} r="3.7" /> : i < b ? <circle key={i} className="b" cx={x} cy={y} r="3.7" /> : <path key={i} className="c" d={`M${x - 2.7} ${y - 2.7}l5.4 5.4m0-5.4l-5.4 5.4`} />; })}</svg>
    </div>
  );
}
/** One and the same crown, half under the wire, judged by each rule. */
function Clip({ R, rule, bore, wire, r }: { R: RobotModel; rule: CrownRule; bore: number; wire: number; r: number }) {
  const off = bore / 2 - 0.45 * r, g = R.grip(off, r, bore / 2, rule), x = off - bore / 2;
  return (
    <span className="aim-clip"><svg viewBox="-13 -11 22 22" aria-hidden="true">
      <circle className="e" cx={-bore / 2} cy="0" r={(bore + wire) / 2} strokeWidth={wire + 1.2} /><circle className="w" cx={-bore / 2} cy="0" r={(bore + wire) / 2} strokeWidth={wire} />
      <circle className={g >= 1 ? "in" : g <= 0 ? "no" : "half"} cx={x} cy="0" r={r} /><circle className="dot" cx={x} cy="0" r="0.9" /></svg>
      <small className="k-num">{g >= 1 ? "held" : g <= 0 ? "lost" : `${Math.round(g * 100)} in 100`}</small></span>
  );
}
function Open({ c }: { c: NonNullable<ReturnType<typeof useDesign>["manifest"]>["checks"][number] }) {
  return <Commentable entity={c.id} className="aim-q"><StatusMark status={c.status} label="Not written yet" /><b>{c.title}</b><p><Explain c={c} /></p></Commentable>;
}
