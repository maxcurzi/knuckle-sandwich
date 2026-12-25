/** The joint alive in the browser. On Control the loops follow underneath, on Swing the physics; the joint and everything set on it are the same. */
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { calm, Commentable, fileUrl, go, hasFile, num, Plate, Scope, StatusMark, useArtifact, useDesign, withUnit } from "../../kit";
import type { PlantFile, PolicyFile } from "../../core";
import { Concerns, Fast, Head, Knob, mrad, Origin, Seg } from "./bits";
import { Diagram } from "./Diagram";
import { useFresh, type Fresh } from "./fresh";
import { designedGains, FAULT, readHeader, type Firmware } from "./law";
import type { Ranges, Values } from "./loop";
import { Limits } from "./Limits";
import { Race, type Rider } from "./Race";
import { Recorded } from "./Recorded";
import { Referees } from "./Referees";
import type { Job } from "./scenarios";
import { SpeedMap } from "./SpeedMap";
import { Strip } from "./Strip";
import { Tuning, type ControlFile } from "./Tuning";
import { TwinStage } from "./TwinStage";
import { REST, setRig, Twin, useRig, type Who } from "./twin";
import type { DriverSpec } from "./twin.worker";
import "./motion.css";

/** Loads a file only when the manifest has it, so a design without the learn stage asks for nothing that is not there. */
export function useMaybe<T>(name: string): T | undefined {
  const { manifest } = useDesign(), has = hasFile(manifest, name), a = useArtifact<T>(has ? name : "plant.json");
  return has ? a.data : undefined;
}
let lastPlant: PlantFile | null = null;
/** Swing opens with a show, once per visit to the studio; Control takes over an untouched joint in its ordinary state. */
let show: "due" | "on" | "over" = "due";
const OFF: DriverSpec = { kind: "off" };
interface Shoved { episodes: number; policy_success: number; policy_peak_worst: number; classic_peak_worst: number }
interface LearnFile { tasks: Partial<Record<"swingup" | "track", { payload_kg: [number, number]; classic_gains_raw: number[]; exam?: { shove?: Shoved } }>> }

/** ctrl_gains.h is C, not JSON. "none" when this variant has no such file. */
function useFirmware(): Firmware | "none" | null {
  const { manifest } = useDesign(), [got, set] = useState<{ url: string; fw: Firmware | "none" } | null>(null);
  const url = manifest && hasFile(manifest, "ctrl_gains.h") ? fileUrl(manifest, "ctrl_gains.h") : "";
  useEffect(() => {
    if (!manifest) return;
    if (!url) return;
    let gone = false;
    fetch(url).then((r) => (r.ok ? r.text() : "")).then((t) => { if (!gone) set({ url, fw: readHeader(t) ?? "none" }); }, () => { if (!gone) set({ url, fw: "none" }); });
    return () => { gone = true; };
  }, [url, !!manifest]);
  // never hand out the header of the version that was on screen before
  return !manifest ? null : !url ? "none" : got?.url === url ? got.fw : null;
}

/** Which page the joint is on: the loops (Control) or the world they work in (Swing). */
export type Place = "loops" | "world";
export default function View({ place = "loops" }: { place?: Place }) {
  const { data: plant, error } = useArtifact<PlantFile>("plant.json"), fw = useFirmware();
  if (error) return <div className="page"><p className="k-note">{error}</p></div>;
  if (!plant || !fw) return <div className="page"><p className="k-note">Loading…</p></div>;
  return <Room plant={plant} fw={fw === "none" ? null : fw} place={place} />;
}

function Room({ plant, fw, place }: { plant: PlantFile; fw: Firmware | null; place: Place }) {
  const [twin, setTwin] = useState<Twin | null>(null);
  const control = useMaybe<ControlFile>("control.json"), learn = useMaybe<LearnFile>("learn.json"), up = useMaybe<PolicyFile>("policy_swingup.json"), follow = useMaybe<PolicyFile>("policy_track.json");
  const trained = useFresh((s) => s.fresh), fresh = trained?.plant === plant ? trained : null;
  const values = useMemo<Values>(() => Object.fromEntries(Object.entries(plant.params).map(([k, v]) => [k, v.value])), [plant]);
  const rand = useMemo<Ranges>(() => Object.fromEntries(Object.entries(plant.params).map(([k, v]) => [k, v.rand])), [plant]);
  // gains and loads of another version mean nothing here
  useEffect(() => { if (lastPlant && lastPlant !== plant) setRig({ ...REST }); lastPlant = plant; const t = new Twin(plant, fw); setTwin(t); return () => { t.stop(); setTwin(null); }; }, [plant, fw]);

  const rig = useRig();
  const gains = useMemo(() => rig.gains ?? (fw && designedGains(fw)), [rig.gains, fw]);
  // each driver keeps its identity while sliders move: a new object means a new controller at the wheel
  const mine = rig.fresh ? fresh : null, swingNet = mine?.task === "swingup" ? mine.policy : up, trackNet = mine?.task === "track" ? mine.policy : follow;
  const learned = useMemo<DriverSpec | null>(() => (swingNet || trackNet ? { kind: "pilot", swingup: swingNet, track: trackNet } : null), [swingNet, trackNet]);
  const classic = useMemo<DriverSpec | null>(() => { const c = learn?.tasks; return c?.swingup && c.track ? { kind: "pilot", swingup: { gains: c.swingup.classic_gains_raw }, track: { gains: c.track.classic_gains_raw } } : null; }, [learn]);
  const law = useMemo<DriverSpec>(() => ({ kind: "code", src: rig.flying }), [rig.flying]);
  const riders: Rider[] = [
    { id: "cascade", name: "Cascade", driver: gains ? { kind: "cascade", gains } : null, why: "Needs ctrl_gains.h from the control stage" },
    { id: "learned", name: "Learned", driver: learned, why: "Needs the learn stage, or a policy you train in the arena" },
    { id: "classic", name: "Tuned classic", driver: classic, why: "Needs the learn stage: it tunes this one for comparison" },
  ];
  const swing = learn?.tasks.swingup?.payload_kg ?? null;

  // ---- settings to the simulation
  const missing = rig.who !== "off" && rig.who !== "code" && !riders.find((r) => r.id === rig.who)?.driver;
  const wheel = missing || rig.who === "off" ? OFF : rig.who === "learned" ? learned! : rig.who === "classic" ? classic! : rig.who === "code" ? law : "cascade";
  // changed gains go to the cascade in flight, everything else puts a new controller at the wheel
  useEffect(() => { if (twin) twin.drive(wheel === "cascade" ? { kind: "cascade", gains: gains! } : wheel); }, [twin, wheel]);
  useEffect(() => { if (twin && gains && rig.who === "cascade") twin.send({ type: "gains", gains }); }, [twin, gains]);
  useEffect(() => { twin?.send({ type: "job", job: rig.job, target: rig.target }); }, [twin, rig.job, rig.target]);
  const kg = rig.payload ?? values.payload_m, volts = rig.volts ?? values.v_bus;
  useEffect(() => { twin?.send({ type: "set", values: { payload_m: kg, v_bus: volts, tc_out: values.tc_out * rig.friction, ts_out: values.ts_out * rig.friction, backlash: values.backlash * rig.play } }); }, [twin, kg, volts, rig.friction, rig.play]);
  useEffect(() => {
    // the arena sent its best pupil
    if (!useFresh.getState().send || !fresh) return;
    useFresh.setState({ send: false });
    const mid = swing ? (swing[0] + swing[1]) / 2 : null;
    setRig({ ...REST, ready: useRig.getState().ready, fresh: true, who: "learned", job: fresh.task === "swingup" ? "swing" : "follow", payload: fresh.task === "swingup" ? mid : null });
  }, [fresh, swing]);
  // a scene from the limits or from the exam: set the conditions, keep the gains somebody turned, let them reach the simulation, then roll
  useEffect(() => {
    const d = rig.demo; if (!twin || !rig.ready || !d) return;
    setRig({ ...REST, gains: useRig.getState().gains, ready: true, showing: d.title, who: d.who, job: d.job ?? "go", target: 0, payload: d.payload ?? null, friction: d.friction ?? 1, play: d.play ?? 1 });
    setTimeout(() => twin.show(d), 60);
  }, [twin, rig.ready, rig.demo]);
  // the weight is too heavy to lift: the network has to swing it up. Only while nobody has touched anything, and not for people who asked for calm
  useEffect(() => {
    if (!twin || !rig.ready || !swing) return;
    const staged = rig.who === "learned" && rig.job === "swing", fresh = rig.who === REST.who && rig.job === REST.job && rig.target === REST.target && !rig.gains && rig.payload == null && !rig.demo && !rig.showing;
    if (place === "world" && show === "due" && learned && fresh && !calm()) { show = "on"; setRig({ who: "learned", job: "swing", payload: (swing[0] + swing[1]) / 2 }); }
    else if (place === "loops" && show === "on") { show = "over"; if (staged) setRig({ who: REST.who, job: REST.job, payload: null }); }
  }, [twin, rig.ready, swing, learned]);
  useEffect(() => { if (missing && rig.who === "cascade" && !fw) setRig({ who: "off" }); }, [missing]);

  const job = (j: Job) => setRig({ job: j, payload: j === "swing" ? (swing ? (swing[0] + swing[1]) / 2 : rig.payload) : rig.job === "swing" ? null : rig.payload });
  const armMm = values.arm_l * 1000;
  return (
    <div className="page mo">
      {twin && <Strip twin={twin} />}
      <Concerns layer={place === "loops" ? "motor" : "load"} />
      <section className="mo-live" id="mo-top" aria-label="The live joint">
        <div className="mo-a">
          {twin ? <TwinStage twin={twin} armMm={armMm}><Banner twin={twin} missing={missing} /><div className="mo-tag"><Origin live /></div></TwinStage> : <div className="mo-stage" />}
          {twin && <Clock twin={twin} hot={Math.min(values.T_w_max - 5, 105)} />}
          {twin && <Numbers twin={twin} />}
        </div>
        <div className="mo-b">
          <Desk riders={riders} swing={swing} setJob={job} trained={fresh} shoved={learn?.tasks.track?.exam?.shove} />
          {twin && <Scopes twin={twin} speed={rig.speed} />}
        </div>
        <div className="mo-knobs">
          <Knob entity="param:plant.payload_m" name="Payload" value={kg} min={0} max={Math.max(1.5, (swing?.[1] ?? 0) * 1.05)} step={0.01} mark={values.payload_m} show={`${num(kg)} kg`} note={kg > values.payload_m * 1.02 && !(rig.job === "swing") ? "the controller still believes the data sheet" : `data sheet: ${num(values.payload_m)} kg`} onChange={(v) => setRig({ payload: v })} />
          <Knob entity="param:plant.tc_out" name="Gear friction" value={rig.friction} min={0} max={6} step={0.05} mark={1} show={`${num(values.tc_out * rig.friction)} Nm`} note={range(rand.tc_out, values.tc_out, "Nm")} onChange={(v) => setRig({ friction: v })} />
          <Knob entity="param:plant.backlash" name="Play in the gears" value={rig.play} min={0} max={6} step={0.05} mark={1} show={`${num((values.backlash * rig.play * 180) / Math.PI)}°`} note={range(rand.backlash, (values.backlash * 180) / Math.PI, "°")} onChange={(v) => setRig({ play: v })} />
          <Knob entity="param:plant.v_bus" name="Bus voltage" value={volts} min={3} max={Math.round(values.v_bus * 1.2)} step={0.5} mark={values.v_bus} show={`${num(volts)} V`} note="less voltage, less speed" onChange={(v) => setRig({ volts: v })} />
        </div>
        <p className="k-note mo-honest">This runs the same compiled physics core as the build, in its finest steps, and calls the controller once per millisecond. The cascade is the firmware's C code carried over line by line, with the constants of <code>ctrl_gains.h</code>. The cascade, the learned controller and your own law get encoder readings with their steps, delay and wobble. They never see the true state.</p>
      </section>

      {place === "loops" ? <>
        {twin && !!control?.limits?.length && <section className="k-section" id="mo-limits"><Head title="What it cannot do well" /><Limits key={twin.id} control={control} fw={fw} twin={twin} values={values} rand={rand} /></section>}
        {control && !control.limits?.length && <section className="k-section"><Head title="What it cannot do well" /><p className="k-note">This version was built before the control step wrote its limits down. Build it again and they appear here, with the scenes that show them.</p></section>}
        {twin && control && fw && <section className="k-section" id="mo-gains"><Head title="Turn the gains" live /><Tuning key={twin.id} control={control} fw={fw} twin={twin} values={values} rand={rand} /></section>}
        {twin && control && control.blocks.length > 0 && <section className="k-section"><Head title="How it is controlled" live note="Drawn from the build's design" /><Diagram data={control} twin={twin} /></section>}
        {twin && <section className="k-section"><Head title="Race your own law" live /><Race key={twin.id} twin={twin} fw={fw} values={values} rand={rand} riders={riders} swing={swing} /></section>}
        {control && control.steps.length > 0 && <section className="k-section"><Head title="Tests the build ran" /><Recorded control={control} /></section>}
        {!control && <p className="k-note">The control stage has not run for this version, so there are no loops to show.</p>}
      </> : <>
        {twin && <section className="k-section"><Head title="Torque and speed" live /><SpeedMap twin={twin} values={values} /></section>}
        <section className="k-section"><Head title="How the physics was checked" /><Referees /></section>
      </>}
      <p className="k-note">{place === "loops" ? "The torque left at each speed and the cross-check of the physics are on " : "The loops, their limits, the gains and the race for your own law are on "}<button className="k-link" onClick={() => { go({ view: place === "loops" ? "swing" : "motion", at: undefined }); }}>{place === "loops" ? "Swing" : "Control"}</button>. The joint keeps its settings when you go there.</p>
    </div>
  );
}
const range = (r: [number, number] | null | undefined, v: number, unit: string): ReactNode => (r ? `printed joints: ${withUnit(v * r[0], "")} to ${num(v * r[1])}${unit === "°" ? "" : " "}${unit}` : undefined);

function Desk({ riders, swing, setJob, trained, shoved }: { riders: Rider[]; swing: [number, number] | null; setJob: (j: Job) => void; trained: Fresh | null; shoved?: Shoved }) {
  const { who, job, fresh, gains } = useRig(), f = trained?.task === (job === "swing" ? "swingup" : "track") ? trained : null, lawError = useRig((s) => s.lawError);
  const says: Record<Who, string> = {
    cascade: gains ? "The firmware's own loops with the gains you turned below." : job === "swing" ? "This is not what the cascade is for, but it may use the peak current, so it heaves the weight straight up. The other two only get the continuous current." : "The firmware's own loops with the designed gains.",
    learned: `${fresh && f ? `The policy you trained ${f.success >= 0.995 ? "" : `(${Math.round(f.success * 100)}% in its exam) `}a moment ago in the arena.` : "A small neural network from the build."}${job === "swing" ? " The weight is too heavy to lift with the continuous current, so it has to swing it up. Throw it off balance." : shoved && !f ? ` In its exam it kept ${shoved.policy_success >= 0.9995 ? "hold in every hard shove" : `hold in ${num(shoved.policy_success * 100)}% of hard shoves`} on a heavy arm, but was once ${mrad(shoved.policy_peak_worst)} off. The classic was never more than ${mrad(shoved.classic_peak_worst)} off.` : job === "go" ? " Push it hard with a heavy load and it can lose the target." : ""}`,
    classic: job === "swing" ? "It pumps energy into the swing, then catches the arm at the top. Tuned as hard as the network was trained." : "Computed torque with friction compensation, tuned as hard as the network was trained.",
    code: "The JavaScript you wrote below.", off: "0 A. Only friction and gravity are left.",
  };
  return (
    <div className="mo-desk">
      <div><span className="mo-lab">Controller</span><Seg<Who> label="Controller" value={who} onPick={(w) => { setRig(w === "code" ? { who: w, lawError: "", flying: useRig.getState().law } : { who: w, lawError: "" }); }} of={[...riders.map((r) => ({ id: r.id, name: r.name, off: r.driver ? undefined : r.why })), { id: "code", name: "Your law" }, { id: "off", name: "Off" }]} /></div>
      <div><span className="mo-lab">Job</span><Seg<Job> label="Job" value={job} onPick={setJob} of={[{ id: "go", name: "Go to a target" }, { id: "follow", name: "Follow" }, { id: "swing", name: "Swing up", off: swing ? undefined : "Needs the learn stage: it chooses the payload" }]} /></div>
      {who === "learned" && f && <div><span className="mo-lab">Network</span><Seg label="Which network" value={fresh ? "yours" : "build"} onPick={(v) => setRig({ fresh: v === "yours" })} of={[{ id: "yours", name: "Trained by you" }, { id: "build", name: "From the build" }]} /></div>}
      <p className="k-note">{lawError && who === "off" ? <b className="mo-lawerr">{lawError}</b> : says[who]}</p>
    </div>
  );
}

function Banner({ twin, missing }: { twin: Twin; missing: boolean }) {
  const { fault, error, ready, showing, speed } = useRig();
  if (error) return <div className="mo-banner" role="alert"><b>The simulation stopped.</b><span>{error}</span></div>;
  if (fault) return <div className="mo-banner bad" role="alert"><StatusMark status="fail" label="The firmware switched the motor off" /><span>{FAULT[fault] ?? fault}</span><button className="k-btn small" onClick={() => twin.send({ type: "clear" })}>Clear the fault</button></div>;
  if (!ready) return <div className="mo-banner"><span>Starting the physics…</span></div>;
  if (missing) return <div className="mo-banner"><span>This version has no such controller yet. The motor is off.</span></div>;
  if (showing) return <div className="mo-scene-bar" role="status"><b>{showing}</b><span>{speed < 1 ? "1/10 speed" : "real time"}</span><button className="k-link" onClick={() => { twin.cut(); setRig({ speed: 1 }); }}>Stop</button></div>;
  return <Hint twin={twin} />;
}
/** Shown until somebody has grabbed the arm once. */
function Hint({ twin }: { twin: Twin }) {
  const [done, set] = useState(() => sessionStorage_("mo-grabbed"));
  useEffect(() => { if (done) return; const f = () => { if (Math.abs(twin.frame?.hand ?? 0) > 0.3) { set(true); try { sessionStorage.setItem("mo-grabbed", "1"); } catch { /* fine */ } } }; twin.on.add(f); return () => { twin.on.delete(f); }; }, [twin, done]);
  return done ? null : <Plate role="tag" className="mo-hint"><b>Grab the weight and throw it.</b><span> Drag the triangle to move the target.</span></Plate>;
}
const sessionStorage_ = (k: string) => { try { return !!sessionStorage.getItem(k); } catch { return false; } };

function Clock({ twin, hot }: { twin: Twin; hot: number }) {
  const { speed, paused } = useRig();
  return (
    <div className="mo-clock">
      <button className="k-btn small" aria-pressed={paused} onClick={() => setRig({ paused: !paused })}>{paused ? "Run" : "Pause"}</button>
      <button className="k-btn small" onClick={() => { twin.cut(); twin.clear(); twin.send({ type: "reset", q: 0, warm: null }); setRig({ payload: useRig.getState().job === "swing" ? useRig.getState().payload : null, friction: 1, play: 1, volts: null, paused: false }); }}>Reset</button>
      <button className="k-btn small" onClick={() => twin.send({ type: "shove", tau: 2, seconds: 0.1 })}>Shove</button>
      <button className="k-btn small" title="As if it had worked hard for half an hour. Watch the current limit come down." onClick={() => twin.send({ type: "warm", tw: hot })}>Heat to {num(hot)} °C</button>
      <Seg label="Speed of time" value={String(speed)} onPick={(v) => { twin.clear(); setRig({ speed: Number(v), paused: false }); }} of={[{ id: "0.1", name: "1/10" }, { id: "1", name: "Real time" }, { id: "60", name: "1 min per s" }]} />
    </div>
  );
}

function Numbers({ twin }: { twin: Twin }) {
  const s = (i: number) => twin.frame?.state[i] ?? NaN, one = (v: number, d: number) => (Number.isFinite(v) ? v.toFixed(d).replace(/^-(0\.?0*)$/, "$1").replace("-", "−") : "–");
  const off = () => { const f = twin.frame; if (!f) return "–"; const r = useRig.getState(), to = r.job === "swing" ? Math.PI : r.job === "follow" ? f.ref : r.target, e = Math.atan2(Math.sin(f.state[3] - to), Math.cos(f.state[3] - to)) * 1e3; return Math.abs(e) >= 100 ? one(e, 0) : one(e, 1); };
  const all: [string, string, () => string, string][] = [
    ["signal:q", "Angle", () => one((s(3) * 180) / Math.PI, 1), "°"], ["block:ctrl.pos_loop", "Off target", off, "mrad"], ["signal:w", "Speed", () => one(s(4), 1), "rad/s"], ["signal:tau_out", "Torque", () => one(s(9), 2), "Nm"],
    ["signal:iq", "Current", () => one(s(5), 2), "A"], ["signal:i_bus", "Supply", () => one(s(10) * (useRig.getState().volts ?? twin.plant.params.v_bus.value), 1), "W"], ["signal:Tw", "Winding", () => one(s(7), 1), "°C"], ["signal:Th", "Housing", () => one(s(8), 1), "°C"],
  ];
  return <ul className="mo-nums">{all.map(([id, name, read, unit]) => <Commentable as="li" key={id} entity={id}><span>{name}</span><b><Fast read={read} />{unit === "°" ? "" : " "}<small>{unit}</small></b></Commentable>)}</ul>;
}

const AB = { angle: [{ name: "Target", quiet: true }, { name: "Arm", slot: 0 }], torque: [{ name: "Joint", slot: 0 }, { name: "Your hand", slot: 1 }], current: [{ name: "Asked for", quiet: true }, { name: "Flowing", slot: 0 }, { name: "Allowed", slot: 3 }], speed: [{ name: "Target", quiet: true }, { name: "Arm", slot: 0 }], heat: [{ name: "Winding", slot: 1 }, { name: "Housing", slot: 2 }, { name: "In the firmware", quiet: true }] };
function Scopes({ twin, speed }: { twin: Twin; speed: number }) {
  const w = speed > 1 ? 6 * speed : speed < 1 ? 1.5 : 6, b = twin.scopes, h = 118;
  return (
    <div className="mo-scopes">
      <Scope entity="plot:live.angle" title="Angle" unit="rad" buffer={b.angle} series={AB.angle} window={w} height={h + 10} />
      <Scope entity="plot:live.torque" title="Torque" unit="Nm" buffer={b.torque} series={AB.torque} window={w} height={h} />
      <Scope entity="plot:live.current" title="Current" unit="A" buffer={b.current} series={AB.current} window={w} height={h} />
      <Scope entity="plot:live.speed" title="Speed" unit="rad/s" buffer={b.speed} series={AB.speed} window={w} height={h} />
      <Scope entity="plot:live.temperature" title="Temperature" unit="degC" buffer={b.heat} series={AB.heat} window={w} height={h} />
    </div>
  );
}
