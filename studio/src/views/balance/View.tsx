/** On a slope: when the robot goes over, how light it may be, and what its wheels do to the lawn. */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { calm, CheckMargins, Commentable, isOver, Jump, layersOf, limitText, plural, sortChecks, StatusMark, useArtifact, useDesign, useRobot, withUnit, type Check, type MotionFile } from "../../kit";
import { Dial } from "./Dial";
import { overWhich } from "./fall";
import { Lawn } from "./Lawn";
import { Light } from "./Light";
import { Polar } from "./Polar";
import { Row } from "./Row";
import { deg, neededParts, noseOff, noseWords, OVER, steadiest, weakest } from "./sums";
import { MOST_SLOPE, type Setting, type Tilt } from "./tilt";
import { TiltStage } from "./TiltStage";
import "./ba.css";

const tenth = (v: number) => Math.round(v * 10) / 10;
const WAYS: [number, string][] = [[270, "Nose down"], [180, "Across"], [90, "Nose up"]];
export default function View() {
  const { D, R, error } = useRobot(), { data: file, error: lost } = useArtifact<MotionFile>("motion.json"), { manifest } = useDesign();
  const [set, setSet] = useState<Setting | null>(null), [mast, setMast] = useState<[number, number] | null>(null), rig = useRef<Tilt | null>(null);
  const [ready, setReady] = useState(false), [asked, setAsked] = useState(false); // asked: to tilt it, perhaps before the model has arrived
  const start = useMemo((): Setting => ({ slope: D?.assume.steepest ?? 0, heading: 270, load: 0 }), [D]), now = set ?? start;
  const put = useCallback((q: Partial<Setting>) => { setAsked(false); setSet((s) => ({ ...(s ?? start), ...q })); }, [start]);
  const turn = useCallback((heading: number) => put({ heading }), [put]), fill = useCallback((load: number) => put({ load }), [put]), move = useCallback((slope: number, heading: number) => put({ slope, heading }), [put]);
  const worst = useMemo(() => (R ? weakest(R, now.load) : null), [R, now.load]), best = useMemo(() => (R && D ? steadiest(R, D.assume.full_bin_g) : null), [R, D]);
  const checks = useMemo(() => (manifest?.checks ?? []).filter((c) => layersOf(c).includes("motor") && c.id !== "check:pack.release"), [manifest]), table = useMemo(() => <CheckMargins checks={checks} />, [checks]);
  useEffect(() => { if (ready && asked) { setAsked(false); rig.current?.sweep((slope) => put({ slope })); } }, [ready, asked, put]);
  if (!D || !R || !file || !worst || !best) return <p className="k-note">{error || lost || "Loading…"}</p>;
  const { slope, heading, load } = now, A = D.assume, tip = R.tipAngle(load, heading), over = slope > tip, goes = OVER[overWhich(R.centre(load), D.params.wheel, heading)], need = neededParts(D), slide = deg(Math.atan(A.wheel_grip)), full = A.full_bin_g;
  const tipCheck = `check:balance.tip${goes === "its back" ? "_back" : goes === "its side" ? "_side" : load >= full / 2 ? "_front" : ""}${load >= full / 2 ? "_full" : ""}`;
  const same = slope === start.slope && heading === start.heading && load === start.load;
  const steps: [number, string][] = [[need.slope, "the steepest lawn it may drive on"], [need.bump, `one wheel on a ${withUnit(A.bump, "mm")} stone`], [need.stop, "a hard stop at the wrong moment"]];
  return (
    <div className="page ba-page">
      <Jump items={[["ba-tip", "Falling over"], ["ba-light", "How light"], ["ba-lawn", "On the lawn"], ["ba-checks", "Checks"]]} />
      <section className="k-section" id="ba-tip">
        <div className="ba-top">
          <header className="ba-head"><h2 className="k-h2">When does it fall over?</h2><Fails checks={checks} /></header>
          <div className="ba-show">
            <TiltStage D={D} R={R} file={file} set={now} rig={rig} ready={ready} onReady={setReady} onMast={setMast} />
            <p className="ba-say" role="status">{over ? <><StatusMark status="fail" label="Falls over" /> <b>At {withUnit(slope, "deg")} it rolls over {goes}.</b> The line straight down from its centre of gravity has left the frame between the wheels.</>
              : <><b>At {withUnit(slope, "deg")} it stands.</b> <Commentable as="span" look="inline" entity={tipCheck}>{withUnit(tip - slope < 0.1 ? tip - slope : tenth(tip - slope), "deg")}</Commentable> more, and it rolls over {goes}.{slope > slide ? ` On damp grass its wheels are expected to slide from about ${withUnit(Math.round(slide), "deg")}, before that.` : ""}</>}</p>
            <Row name="Slope" value={slope} now={withUnit(slope, "deg")} min={0} max={MOST_SLOPE} step={0.5} onChange={(v) => put({ slope: v })} marks={[{ at: A.steepest, say: `steepest lawn ${withUnit(A.steepest, "deg")}` }, { at: tip, say: `falls at ${withUnit(tip, "deg")}`, strong: true }]} />
            <div className="ba-do"><button className="k-btn solid" disabled={!over && tip >= MOST_SLOPE} onClick={() => (over ? put({ slope: start.slope }) : setAsked(true))}>{over ? "Stand it up again" : asked ? "Waiting for the robot…" : "Tilt it until it falls"}</button><button className="k-btn" disabled={same} onClick={() => setSet(start)}>Back to the design</button></div>
            <div className="ba-turn">
              <Dial D={D} R={R} set={now} mast={mast} onTurn={turn} />
              <div className="ba-turn-side"><span className="ba-name">Which way it points</span><output className="k-note">{noseWords(heading)}. Seen from above, downhill is to the right. The blue spot is where the line meets the ground.</output></div>
              <div className="k-seg" role="group" aria-label="Which way it points">{WAYS.map(([h, t]) => <button key={h} aria-pressed={noseOff(heading) === noseOff(h)} onClick={() => turn(h)}>{t}</button>)}</div>
            </div>
            <Row name="Weeds in the bin" value={load} now={load === 0 ? "empty" : load >= full ? `${withUnit(load, "g")}, full` : withUnit(load, "g")} min={0} max={full} step={10} onChange={fill} />
          </div>
          <div className="ba-why">
            <Polar D={D} R={R} set={now} mast={mast} onMove={move}><p className="k-note">Drag the dot: its side of the robot points downhill, and its distance from the middle is the slope.</p></Polar>
            <p className="ba-say"><b>It is weakest over {OVER[overWhich(R.centre(load), D.params.wheel, worst.heading)]}, at {withUnit(worst.angle, "deg")}.</b> {load === 0 ? "The battery sits in the nose, and the bin at the back is empty. " : ""}A few weeds make it steadier, because they sit behind and balance the battery. It stands best with about {withUnit(best.load, "g")} in the bin.</p>
            <h3 className="k-h3">What the design wants: {withUnit(R.tipNeeded, "deg")} in every direction</h3>
            <p className="k-note">It has to cope with three things at once. Press one to add it to the slope.</p>
            <div className="ba-sum" role="group" aria-label="What the wanted slope is made of">{steps.map(([v, say], i) => { const sum = steps.slice(0, i + 1).reduce((s, q) => s + q[0], 0), to = tenth(sum); return <button key={say} aria-pressed={slope >= to} onClick={() => put({ slope: to, heading: worst.heading })}><b>{i ? "+ " : ""}{withUnit(tenth(v), "deg")}</b><span>{say}</span></button>; })}</div>
            <p className="k-note">A stone and a hard stop push the robot over just like more slope does, so they are counted in degrees too.</p>
          </div>
        </div>
        <p className="k-note">Everything you set on this page is worked out in your browser, with the same formulas as the design’s own checks. The picture holds the wheels in place, so that you can watch the robot roll. How it lands is a simple estimate from the weights and the outline of the 3D model.</p>
      </section>
      <Light D={D} R={R} />
      <Lawn D={D} R={R} load={load} mast={mast} onLoad={fill} />
      <section className="k-section" id="ba-checks"><header><h2 className="k-h2">Everything that was checked here</h2></header>{table}</section>
    </div>
  );
}
/** What fails here in one line above the picture; the whole table is one press away. */
function Fails({ checks }: { checks: Check[] }) {
  const bad = sortChecks(checks.filter((c) => c.status === "fail" || isOver(c))), worst = bad[0];
  if (!worst) return null;
  return (
    <button className="ba-fails" onClick={() => document.getElementById("ba-checks")?.scrollIntoView({ behavior: calm() ? "auto" : "smooth", block: "start" })}>
      <StatusMark status="fail" label={`${plural(bad.length, "check fails", "checks fail")} here`} /><span>The worst: {worst.title}, {withUnit(worst.value, worst.unit)}, {limitText(worst)}.</span><u>See all</u>
    </button>
  );
}
