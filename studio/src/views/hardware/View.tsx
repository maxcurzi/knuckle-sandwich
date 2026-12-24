import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Commentable, LayerArt, LayerFails, num, Plate, plural, Scope, StatusMark, useArtifact, useDesign, withUnit } from "../../kit";
import type { PlantFile } from "../../core";
import { IdentPanel } from "./Ident";
import { Live3D } from "./Live3D";
import { IDENT_PHASE, LIMIT, MODE, STATE, faultNames } from "./proto";
import { Rig } from "./rig";
import { serialSupported } from "./session";
import "./hw.css";

const ANGLE = [{ name: "Reference", quiet: true }, { name: "Measured", slot: 0 }, { name: "Simulated", slot: 1 }], CURRENT = [{ name: "Measured", slot: 0 }, { name: "Commanded", quiet: true }];
const useRig = (rig: Rig) => useSyncExternalStore((f) => rig.subscribe(f), () => rig.version);

export default function View() {
  const rigRef = useRef<Rig>(null as unknown as Rig);
  if (!rigRef.current) rigRef.current = new Rig();
  const rig = rigRef.current;
  useRig(rig);
  const { info } = useDesign();
  const plantA = useArtifact<PlantFile>("plant.json"), fw = useArtifact<{ build_id?: string }>("firmware.json").data;
  const plant = plantA.data ?? null;
  const [err, setErr] = useState(""), [busy, setBusy] = useState(false), [, tick] = useState(0);
  // leaving the page lets go of the joint: disarmed, port closed
  useEffect(() => { const bye = () => { void rig.disconnect(); }; window.addEventListener("pagehide", bye); return () => { window.removeEventListener("pagehide", bye); void rig.disconnect(); }; }, [rig]);
  useEffect(() => { const id = setInterval(() => tick((n) => n + 1), 100); return () => clearInterval(id); }, []);
  const run = useCallback(async (f: () => Promise<unknown>) => { setErr(""); setBusy(true); try { await f(); } catch (e) { const m = e instanceof Error ? e.message : String(e); if (!/No port selected|cancel/i.test(m)) setErr(m); } finally { setBusy(false); } }, []);
  const s = rig.session, live = rig.live;

  if (!s) return <Connect plant={plant} busy={busy} err={err} onUsb={() => run(() => rig.connectUsb(plant))} onVirtual={() => plant && run(() => rig.connectVirtual(plant, info?.title))} />;
  const virtual = s.kind === "virtual";
  return (
    <div className="page hw">
      <Safety rig={rig} run={run} />
      {err && <Trouble say={err} />}
      {virtual && <Plate role="dark" seed="virtual" aria="note" className="hw-virtual" hold={false}><b>Virtual joint</b><span>No hardware is connected. Everything here is a simulation in this tab: the physics of this design, and a simple controller written for this page, not your firmware.</span></Plate>}
      <Status rig={rig} virtual={virtual} fwBuild={fw?.build_id} run={run} />
      <section className="k-section"><header><h2 className="k-h2">Move</h2><span className="k-note k-num">{live?.state === 2 ? `Now at ${num(live.q)} rad, going to ${num(live.th_ref)} rad` : live?.state === 4 ? "Busy identifying itself" : "Arm the joint first"}</span></header>
        <div className="hw-now"><Live3D rig={rig} /><Move rig={rig} run={run} /></div></section>
      <section className="k-section"><header><h2 className="k-h2">Live</h2><span className="k-note k-num">{live ? `${Math.round(rig.tNow * 10) / 10} s of joint time` : "waiting for telemetry"}</span></header>
        <Readouts rig={rig} />
        <Scope entity="plot:hardware.angle" title="Output angle" sub={rig.sim ? "Simulated: the physics model, started again from the measured state every quarter second and fed the current the joint really used. Where it leaves the measured line, the model is wrong." : undefined} unit="rad" buffer={rig.scope} window={8}
          series={ANGLE} height={220} />
        <Scope entity="plot:hardware.current" title="Motor current" unit="A" buffer={rig.current} window={8} series={CURRENT} height={150} />
      </section>
      <Recording rig={rig} />
      <IdentPanel rig={rig} virtual={virtual} run={run} />
    </div>
  );
}

const Trouble = ({ say }: { say: string }) => <p className="hw-err" role="alert"><StatusMark status="fail" bare /><span>{say}</span></p>;

const STEPS: [string, string][] = [
  ["Hello", "The page asks the joint who it is. It must speak protocol 1 and name its firmware build, which is compared with the build of this design."],
  ["Disarmed", "The joint starts with its motor limp and stays that way. It sends 250 values a second, and they draw live."],
  ["Arm", "You tick that the arm is clear, then hold the arm button for a second. Arming means: hold the angle you are at. Nothing jumps."],
  ["Move", "Pick an angle, a top speed and an acceleration. The joint makes its own way there, inside its own current and temperature limits."],
  ["Disarm", "The big button, the space bar and the escape key all cut the current at once. Leaving this page or pulling the cable disarms too."],
  ["Identify", "The joint runs a routine of 45 seconds: ramps, speed steps, a gentle shake. The studio replays the measured current through the physics model and changes the friction until both agree. You watch the design's guess become a measurement."],
];
function Connect({ plant, busy, err, onUsb, onVirtual }: { plant: PlantFile | null; busy: boolean; err: string; onUsb: () => void; onVirtual: () => void }) {
  const ok = serialSupported();
  return (
    <div className="page hw">
      <LayerFails layer="bay" />
      <p className="k-lead">Plug the joint into this computer and talk to it: arm it, move it, record what it does, and let the studio work out its friction. Nothing moves until you say so.</p>
      <div className="hw-choices">
        <Plate as="section" role="card" seed="real" className="hw-choice">
          <header><h2 className="k-h1">The real joint</h2><LayerArt layer="bay" className="hw-art" /></header>
          <p>Connect it over USB. The browser asks which device to use.</p>
          {ok ? <button className="k-btn solid" onClick={onUsb} disabled={busy}>Connect the joint</button>
            : <p className="hw-err"><StatusMark status="unknown" bare /><span>This browser cannot talk to USB devices. Use Chrome or Edge on a computer, on a secure address (https or localhost).</span></p>}
          <p className="k-note">No joint has been built yet. The first one to press this button for real will be you.</p>
        </Plate>
        <Plate as="section" role="card" seed="virtual joint" className="hw-choice">
          <header><h2 className="k-h1">The virtual joint</h2><LayerArt layer="load" className="hw-art" /></header>
          <p>No hardware needed: the same screen and the same commands, with the physics model of this design in your browser. Its friction is a little different from the design's numbers on purpose, so there is something to find.</p>
          <button className={`k-btn ${ok ? "" : "solid"}`} onClick={onVirtual} disabled={!plant || busy}>Use the virtual joint</button>
          {!plant && <p className="k-note">This version has no physics model yet (plant.json). The step “Plant” makes it.</p>}
        </Plate>
      </div>
      {err && <Trouble say={err} />}
      <section className="k-section"><header><h2 className="k-h2">What will happen</h2></header>
        <ol className="hw-steps">{STEPS.map(([t, x]) => <li key={t}><b>{t}</b><span>{x}</span></li>)}</ol>
        <p className="hw-mind"><StatusMark status="warn" bare /><span>Never run the joint with a hand, a cable or a loose payload in the swing. While it identifies itself, the arm moves about 0.6 rad to either side of where it starts.</span></p>
      </section>
    </div>
  );
}

function Status({ rig, virtual, fwBuild, run }: { rig: Rig; virtual: boolean; fwBuild?: string; run: (f: () => Promise<unknown>) => void }) {
  const { manifest } = useDesign();
  const h = rig.hello!, live = rig.live;
  const same = virtual ? null : fwBuild ? h.build === fwBuild : null;
  const lag = rig.session!.lastAt ? performance.now() - rig.session!.lastAt : Infinity;
  return (
    <section className="hw-status">
      <div className="hw-id"><b className="hw-name">{h.joint}</b><span className="k-note">firmware {h.fw}, build <code>{h.build}</code>, protocol {h.proto}{rig.session!.badFrames ? `, ${plural(rig.session!.badFrames, "damaged frame")} ignored` : ""}</span>
        {!virtual && (same === null ? <span className="k-note">{fwBuild ? "" : `This design has no firmware build to compare (${manifest?.design}).`}</span> : same ? <StatusMark status="pass" label="Same firmware build as this design" /> : <StatusMark status="warn" label={`Different build: the board has ${h.build}, this design has ${fwBuild}`} />)}
        {lag > 1500 && live && <StatusMark status="fail" label="The joint has gone quiet" />}</div>
      <button className="k-btn small" onClick={() => run(() => rig.disconnect())}>Disconnect</button>
    </section>
  );
}

function Safety({ rig, run }: { rig: Rig; run: (f: () => Promise<unknown>) => void }) {
  const live = rig.live, s = rig.session!, state = live?.state ?? 1;
  const armed = state === 2 || state === 4;
  const [clear, setClear] = useState(false), [hold, setHold] = useState(0);
  const timer = useRef(0), started = useRef(0);
  useEffect(() => { if (!armed) return; setClear(false); }, [armed]);
  const stop = useCallback(() => { run(() => s.disarm()); }, [s, run]);
  useEffect(() => { const f = (e: KeyboardEvent) => { if ((e.key === "Escape" || e.key === " ") && !(e.target as HTMLElement)?.closest("input,textarea,select,button:not(.hw-stop),summary,a")) { e.preventDefault(); stop(); } }; window.addEventListener("keydown", f); return () => window.removeEventListener("keydown", f); }, [stop]);
  const down = () => {
    if (!clear || armed) return;
    started.current = performance.now(); setHold(0.001);
    timer.current = window.setInterval(() => { const p = (performance.now() - started.current) / 1000; if (p >= 1) { clearInterval(timer.current); setHold(0); run(() => s.arm()); } else setHold(p); }, 30);
  };
  const up = () => { clearInterval(timer.current); setHold(0); };
  useEffect(() => () => clearInterval(timer.current), []);
  const faults = faultNames(live?.fault ?? 0, rig.hello?.faults);
  const say = state === 4 ? ["Identifying", "The motor moves by itself for about 45 seconds. Keep hands clear."] : armed ? ["Armed", "The motor holds its angle and moves when you tell it to. Keep hands clear."]
    : state === 5 ? ["Fault", `${faults.join(", ") || "The joint stopped itself"}. The motor is off. Clear it once the cause is gone.`] : ["Disarmed", "The motor is limp. Nothing will move."];
  return (
    <>
      {/* the one thing on this page that must never scroll away */}
      <section className="hw-bar" data-state={state === 5 ? "fault" : armed ? "armed" : "off"} aria-label="Safety">
        <Commentable entity="block:fw.safety" className="hw-say" as="div"><b role="status">{say[0]}</b><span>{say[1]}</span></Commentable>
        <button className="hw-stop" onClick={stop} disabled={state === 1 && !armed}>Disarm<small>space or escape</small></button>
      </section>
      {!armed && <div className="hw-ready">
        {state === 5 ? <button className="k-btn solid" onClick={() => run(() => s.clear())}>Clear the fault</button> : <>
          <label className="hw-check"><input type="checkbox" checked={clear} onChange={(e) => setClear(e.target.checked)} /><span>The arm and its payload are free to swing, and nobody is in reach.</span></label>
          <button className="hw-arm" disabled={!clear || state !== 1} onPointerDown={down} onPointerUp={up} onPointerLeave={up} onPointerCancel={up} onContextMenu={(e) => e.preventDefault()}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.repeat) down(); }} onKeyUp={up} style={{ ["--p" as string]: `${hold * 100}%` }}><span>{hold ? "Keep holding" : "Hold for a second to arm"}</span></button></>}
      </div>}
    </>
  );
}

function Move({ rig, run }: { rig: Rig; run: (f: () => Promise<unknown>) => void }) {
  const live = rig.live, s = rig.session!, armed = live?.state === 2;
  const lim = rig.hello?.limits ?? {}, thMax = Math.min(1.5, Math.abs(lim.th_max_rad ?? 1.5)), wMax = Math.min(3, lim.w_max ?? 3);
  const [th, setTh] = useState(0), [v, setV] = useState(0.8), [a, setA] = useState(4), [drop, setDrop] = useState(false);
  const go = (x: number) => { setTh(x); run(() => s.move(x, v, a)); };
  const slide = (label: string, text: string, min: number, max: number, step: number, x: number, set: (v: number) => void) => <label>{label} <b className="k-num">{text}</b><input className="k-range" type="range" min={min} max={max} step={step} value={x} style={{ ["--v" as string]: `${((x - min) / (max - min)) * 100}%` }} onChange={(e) => set(Number(e.target.value))} /></label>;
  return (
    <div className="hw-move">
      {slide("Go to", `${num(th)} rad (${num((th * 180) / Math.PI)}°)`, -thMax, thMax, 0.01, th, setTh)}
      {slide("Top speed", `${num(v)} rad/s`, 0.1, wMax, 0.05, v, setV)}
      {slide("Acceleration", `${num(a)} rad/s²`, 0.5, 20, 0.5, a, setA)}
      <button className="k-btn solid hw-go" disabled={!armed} onClick={() => go(th)}>Go to {num(th)} rad</button>
      <div className="hw-row">{[-0.5, 0, 0.5].map((x) => <button key={x} className="k-btn" disabled={!armed} onClick={() => go(x)}>{x === 0 ? "Hang down (0)" : `${x > 0 ? "+" : "−"}${Math.abs(x)} rad`}</button>)}<button className="k-btn" disabled={!armed || !live} onClick={() => go(live!.q)}>Hold here</button></div>
      {drop && armed ? <p className="hw-mind"><StatusMark status="warn" bare /><span>With no current the arm falls under its own weight.<span className="hw-row"><button className="k-btn small solid" onClick={() => { setDrop(false); run(() => s.idle()); }}>Let it fall</button><button className="k-btn small" onClick={() => setDrop(false)}>Keep holding</button></span></span></p>
        : <button className="k-btn" disabled={!armed} onClick={() => setDrop(true)}>Let go (zero current)</button>}
    </div>
  );
}

function Readouts({ rig }: { rig: Rig }) {
  const x = rig.live;
  if (!x) return <p className="k-note">Waiting for the first telemetry record.</p>;
  const f = faultNames(x.fault, rig.hello?.faults);
  return (
    <dl className="hw-read">
      <Commentable entity="block:fw.safety" look="inline" as="div"><dt>State</dt><dd>{STATE[x.state]}, {MODE[x.mode] ?? x.mode}</dd></Commentable>
      <div><dt>Output angle</dt><dd>{withUnit(x.q, "rad")}</dd></div>
      <div><dt>Speed</dt><dd>{withUnit(x.w_hat, "rad/s")}</dd></div>
      <div><dt>Motor current</dt><dd>{withUnit(x.iq, "A")}</dd></div>
      <Commentable entity="param:plant.T_w_max" look="inline" as="div"><dt>Winding temperature</dt><dd>{withUnit(x.tw, "degC")}</dd></Commentable>
      <div><dt>Housing temperature</dt><dd>{withUnit(x.th, "degC")}</dd></div>
      <div><dt>Supply</dt><dd>{withUnit(x.vbus, "V")}</dd></div>
      <div><dt>Limited by</dt><dd>{LIMIT[x.limit] || "nothing"}</dd></div>
      {x.ident > 0 && <div><dt>Identification</dt><dd>{IDENT_PHASE[x.ident]}</dd></div>}
      {f.length > 0 && <div><dt>Faults</dt><dd>{f.join(", ")}</dd></div>}
    </dl>
  );
}

function Recording({ rig }: { rig: Rig }) {
  const r = rig.rec, [, bump] = useState(0);
  const save = () => { const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([r.csv()], { type: "text/csv" })); a.download = `joint-log-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-")}${rig.virtual ? "-virtual" : ""}.csv`; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 4000); };
  return (
    <section className="k-section"><header><h2 className="k-h2">Record</h2><span className="k-note k-num">{r.rows.length ? `${plural(r.rows.length, "sample")}, ${num(r.seconds)} s` : "empty"}</span></header>
      <div className="hw-row">
        <button className="k-btn" onClick={() => { if (!r.on) r.clear(); r.on = !r.on; bump((n) => n + 1); }} aria-pressed={r.on}>{r.on ? "Stop recording" : "Start recording"}</button>
        <button className="k-btn" disabled={!r.rows.length} onClick={save}>Download as CSV</button>
        <button className="k-btn" disabled={r.rows.length < 400 || r.on || !rig.plant} title="Needs a recording of moving and pushing, a few seconds at least" onClick={() => void rig.fitRecording()}>Fit this recording</button>
      </div>
      <p className="k-note">One row per telemetry record: time, output and motor angle, speed, current, command, reference, temperatures, state and fault bits. {rig.virtual ? "This log comes from the virtual joint and says so in its file name." : ""}</p>
    </section>
  );
}
