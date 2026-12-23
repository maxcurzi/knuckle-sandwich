import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Commentable, num, plural, Scope, StatusMark, useArtifact, useDesign, withUnit } from "../../kit";
import type { PlantFile } from "../../core";
import { IdentPanel } from "./Ident";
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
      {virtual && <div className="hw-virtual" role="note"><b>VIRTUAL JOINT</b> No hardware is connected. The physics runs in this tab, and the controller is a simple one written for this page, not your firmware. Everything on screen is a simulation.</div>}
      <Status rig={rig} virtual={virtual} fwBuild={fw?.build_id} onError={setErr} run={run} />
      {err && <p className="hw-err" role="alert">{err}</p>}
      <Safety rig={rig} run={run} />
      <Move rig={rig} run={run} />
      <section className="k-section"><header><h2 className="k-h2">Live</h2><span className="k-note k-num">{live ? `${Math.round(rig.tNow * 10) / 10} s of joint time` : "waiting for telemetry"}</span></header>
        <Readouts rig={rig} />
        <Scope entity="plot:hardware.angle" title="Output angle" sub={rig.sim ? "Grey: the physics model restarted from the measured state every quarter second and fed the current the joint actually used. Where it leaves the line, the model is wrong." : undefined} unit="rad" buffer={rig.scope} window={8}
          series={ANGLE} height={220} />
        <Scope entity="plot:hardware.current" title="Motor current" unit="A" buffer={rig.current} window={8} series={CURRENT} height={150} />
      </section>
      <Recording rig={rig} />
      <IdentPanel rig={rig} virtual={virtual} run={run} />
    </div>
  );
}

function Connect({ plant, busy, err, onUsb, onVirtual }: { plant: PlantFile | null; busy: boolean; err: string; onUsb: () => void; onVirtual: () => void }) {
  const ok = serialSupported();
  return (
    <div className="page hw">
      <p className="k-lead">Plug the joint into this computer and talk to it from here: arm it, move it, record what it does, and let the studio work out its friction from the measurements. Nothing moves until you say so.</p>
      <div className="hw-choices">
        <section className="hw-choice">
          <h2 className="k-h2">The real joint</h2>
          <p>Connect over USB. The browser asks which serial device to use.</p>
          <button className="k-btn solid" onClick={onUsb} disabled={!ok || busy}>Connect the joint</button>
          {!ok && <p className="hw-err">This browser cannot talk to USB devices. Use Chrome or Edge on a computer, on a secure address (https, or localhost).</p>}
        </section>
        <section className="hw-choice">
          <h2 className="k-h2">The virtual joint</h2>
          <p>No hardware needed. The same screen, the same commands, the physics model of this design in the browser. Its friction is a little different from the design's numbers on purpose, so identification has something to find.</p>
          <button className="k-btn" onClick={onVirtual} disabled={!plant || busy}>Use the virtual joint</button>
          {!plant && <p className="k-note">This design has no plant model yet (plant.json). The plant step makes it.</p>}
        </section>
      </div>
      {err && <p className="hw-err" role="alert">{err}</p>}
      <section className="k-section"><header><h2 className="k-h2">What will happen</h2></header>
        <ol className="hw-steps">
          <li><b>Hello.</b> The page asks the joint who it is. It must speak protocol 1 and report its firmware build, which is compared with the build of this design.</li>
          <li><b>Disarmed.</b> The joint boots with its motor limp and stays that way. Telemetry starts at 250 values a second and draws live below.</li>
          <li><b>Arm.</b> You tick that the arm is clear, then hold the arm button for a second. Arming means "hold the angle you are at". Nothing jumps.</li>
          <li><b>Move.</b> Pick an angle, a top speed and an acceleration. The joint's own profile does the rest, inside its own current and temperature limits.</li>
          <li><b>Disarm.</b> The big button, the space bar and the escape key all cut the current at once. Leaving this page or pulling the cable disarms too.</li>
          <li><b>Identify.</b> The joint runs a 45 second routine of ramps, speed steps and a gentle shake. The studio replays the measured current through the physics model and adjusts friction until the two agree, and you watch the numbers move from the design's guess to the measurement.</li>
        </ol>
        <p className="k-note">Never run the joint with a hand, a cable or a loose payload in the swing. The arm moves about 0.6 rad either side of where it starts during identification.</p>
      </section>
    </div>
  );
}

function Status({ rig, virtual, fwBuild, run }: { rig: Rig; virtual: boolean; fwBuild?: string; onError: (s: string) => void; run: (f: () => Promise<unknown>) => void }) {
  const { manifest } = useDesign();
  const h = rig.hello!, live = rig.live, st = live ? STATE[live.state] ?? "?" : "waiting";
  const same = virtual ? null : fwBuild ? h.build === fwBuild : null;
  const lag = rig.session!.lastAt ? performance.now() - rig.session!.lastAt : Infinity;
  return (
    <section className="hw-status">
      <div className="hw-id"><b className="hw-name">{h.joint}</b><span className="k-note">firmware {h.fw}, build <code>{h.build}</code>, protocol {h.proto}{rig.session!.badFrames ? `, ${plural(rig.session!.badFrames, "damaged frame")} ignored` : ""}</span>
        {!virtual && (same === null ? <span className="k-note">{fwBuild ? "" : `This design has no firmware build to compare (${manifest?.design}).`}</span> : same ? <StatusMark status="pass" label="Same firmware build as this design" /> : <StatusMark status="warn" label={`Different build: the board has ${h.build}, this design has ${fwBuild}`} />)}
        {lag > 1500 && live && <StatusMark status="fail" label="No telemetry for a moment" />}</div>
      <div className="hw-state" data-state={st}><span className="hw-dot" /> {st}</div>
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
  useEffect(() => { const f = (e: KeyboardEvent) => { if ((e.key === "Escape" || e.key === " ") && !(e.target as HTMLElement)?.closest("input,textarea,select,button:not(.hw-stop)")) { e.preventDefault(); stop(); } }; window.addEventListener("keydown", f); return () => window.removeEventListener("keydown", f); }, [stop]);
  const down = () => {
    if (!clear || armed) return;
    started.current = performance.now(); setHold(0.001);
    timer.current = window.setInterval(() => { const p = (performance.now() - started.current) / 1000; if (p >= 1) { clearInterval(timer.current); setHold(0); run(() => s.arm()); } else setHold(p); }, 30);
  };
  const up = () => { clearInterval(timer.current); setHold(0); };
  useEffect(() => () => clearInterval(timer.current), []);
  const faults = faultNames(live?.fault ?? 0, rig.hello?.faults);
  return (
    <section className={`hw-safety ${armed ? "armed" : ""} ${state === 5 ? "faulted" : ""}`} aria-label="Safety">
      <Commentable entity="block:fw.safety" className="hw-banner" as="div">
        {armed ? <><b className="hw-big">{state === 4 ? "IDENTIFYING" : "ARMED"}</b><span>{state === 4 ? "The motor is moving by itself for about 45 seconds." : "The motor holds its angle and will move when you tell it to."} Keep hands clear.</span></>
          : state === 5 ? <><b className="hw-big">FAULT</b><span>{faults.join(", ") || "The joint stopped itself."}. The motor is off. Clear it once the cause is gone.</span></>
            : <><b className="hw-big">DISARMED</b><span>The motor is limp. Nothing will move.</span></>}
      </Commentable>
      <div className="hw-safe-row">
        {state === 5 && <button className="k-btn" onClick={() => run(() => s.clear())}>Clear the fault</button>}
        {!armed && state !== 5 && <>
          <label className="hw-check"><input type="checkbox" checked={clear} onChange={(e) => setClear(e.target.checked)} /> The arm and payload are free to swing and nobody is in reach.</label>
          <button className="k-btn solid hw-arm" disabled={!clear || state !== 1} onPointerDown={down} onPointerUp={up} onPointerLeave={up} onPointerCancel={up}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.repeat) down(); }} onKeyUp={up} style={{ ["--p" as string]: `${hold * 100}%` }}>{hold ? "Keep holding…" : "Hold to arm"}</button>
        </>}
        <button className="k-btn hw-stop" onClick={stop} disabled={state === 1 && !armed}>DISARM <small>space or escape</small></button>
      </div>
    </section>
  );
}

function Move({ rig, run }: { rig: Rig; run: (f: () => Promise<unknown>) => void }) {
  const live = rig.live, s = rig.session!, armed = live?.state === 2;
  const lim = rig.hello?.limits ?? {}, thMax = Math.min(1.5, Math.abs(lim.th_max_rad ?? 1.5)), wMax = Math.min(3, lim.w_max ?? 3);
  const [th, setTh] = useState(0), [v, setV] = useState(0.8), [a, setA] = useState(4);
  const go = (x: number) => { setTh(x); run(() => s.move(x, v, a)); };
  return (
    <section className="k-section"><header><h2 className="k-h2">Move</h2><span className="k-note">{armed ? `Now at ${num(live!.q)} rad, going to ${num(live!.th_ref)} rad` : "Arm the joint first."}</span></header>
      <div className="hw-move">
        <label>Target angle <b className="k-num">{num(th)} rad ({num((th * 180) / Math.PI)}°)</b><input className="k-range" type="range" min={-thMax} max={thMax} step={0.01} value={th} style={{ ["--v" as string]: `${((th + thMax) / (2 * thMax)) * 100}%` }} onChange={(e) => setTh(Number(e.target.value))} /></label>
        <label>Top speed <b className="k-num">{num(v)} rad/s</b><input className="k-range" type="range" min={0.1} max={wMax} step={0.05} value={v} style={{ ["--v" as string]: `${((v - 0.1) / (wMax - 0.1)) * 100}%` }} onChange={(e) => setV(Number(e.target.value))} /></label>
        <label>Acceleration <b className="k-num">{num(a)} rad/s²</b><input className="k-range" type="range" min={0.5} max={20} step={0.5} value={a} style={{ ["--v" as string]: `${((a - 0.5) / 19.5) * 100}%` }} onChange={(e) => setA(Number(e.target.value))} /></label>
      </div>
      <div className="hw-safe-row"><button className="k-btn solid" disabled={!armed} onClick={() => go(th)}>Go to {num(th)} rad</button>
        {[-0.5, 0, 0.5].map((x) => <button key={x} className="k-btn" disabled={!armed} onClick={() => go(x)}>{x === 0 ? "Hanging (0)" : `${x > 0 ? "+" : ""}${x}`}</button>)}
        <button className="k-btn" disabled={!armed || !live} onClick={() => go(live!.q)}>Hold here</button>
        <button className="k-btn" disabled={!armed} onClick={() => { if (confirm("Zero current: the arm will fall under its own weight. Go on?")) run(() => s.idle()); }}>Let go (zero current)</button></div>
    </section>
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
      <div className="hw-safe-row">
        <button className="k-btn" onClick={() => { if (!r.on) r.clear(); r.on = !r.on; bump((n) => n + 1); }} aria-pressed={r.on}>{r.on ? "Stop recording" : "Start recording"}</button>
        <button className="k-btn" disabled={!r.rows.length} onClick={save}>Download as CSV</button>
        <button className="k-btn" disabled={r.rows.length < 400 || r.on || !rig.plant} title="Needs a recording of moving and pushing, a few seconds at least" onClick={() => void rig.fitRecording()}>Fit this recording</button>
      </div>
      <p className="k-note">One row per telemetry record: time, output and motor angle, speed, current, command, reference, temperatures, state and fault bits. {rig.virtual ? "This log comes from the virtual joint and says so in its file name." : ""}</p>
    </section>
  );
}
