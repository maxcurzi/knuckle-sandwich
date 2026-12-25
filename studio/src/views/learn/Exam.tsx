/** The sober half: the network from the build against a classical controller that was tuned just as hard, on joints neither has met. */
import { useEffect, useRef, useState } from "react";
import { Commentable, hasFile, LinePlot, num, Scatter, useArtifact, useDesign, useEntity, type ScatterPoint } from "../../kit";
import type { Controller, PlantFile, PolicyFile, Task } from "../../core";
import { Head, Origin, Row, Seg } from "../motion/bits";
import { useFresh } from "../motion/fresh";
import { sharedCore } from "../motion/twin";
import type { ExamAsk, ExamSay, Sheet } from "./exam.worker";
import { useSchool } from "./school";
import type { LearnFile, Marks, TaskReport } from "./types";

const pc = (x: number) => { const v = x * 100; return `${v >= 99.95 || v < 0.05 ? v.toFixed(0) : v.toFixed(1)}%`; };
const mrad = (x: number) => `${num(x * 1e3)} mrad`;

export function Report({ learn, plant }: { learn: LearnFile; plant: PlantFile }) {
  const [task, setTask] = useState<Task>(useSchool.getState().task), r = learn.tasks[task];
  const all = useFresh((s) => s.fresh), fresh = all?.plant === plant ? all : null;
  useEffect(() => { if (fresh) setTask(fresh.task); }, [fresh]);
  if (!r) return null;
  const p = r.exam.policy, c = r.exam.classic, up = task === "swingup", h = r.exam.head_to_head;
  // one sentence that follows from the numbers, whoever they favour
  const line = up
    ? p.success > c.success ? "The network fails less often, but the classic stands stiller." : "The classic is the better choice here."
    : p.rms_median < c.rms_median ? "The network follows more closely." : "The classic follows more closely. Use it for tracking.";
  return (
    <section className="k-section" id="ar-exam">
      <Head title="Network and classic in the same exam"><Seg<Task> label="Task" value={task} onPick={setTask} of={(["swingup", "track"] as Task[]).filter((t) => learn.tasks[t]).map((t) => ({ id: t, name: t === "swingup" ? "Swing it up" : "Follow a target" }))} /></Head>
      <div className="ar-exam">
        <div className="ar-exam-l">
          <p className="mo-win">{line}</p>
          <p className="k-prose">{r.exam.exam_episodes.toLocaleString("en-GB")} joints that were never used for training, tuning or choosing, simulated in fine steps. Both controllers get exactly the same ones.{!up && asks(r)}{up ? ` Only the network manages ${h.only_policy} of them, only the classic ${h.only_classic}, nobody ${h.neither}.` : ` The network is more accurate on ${pc(h.policy_more_accurate)} of them.`}</p>
          <Marksheet r={r} task={task} p={p} c={c} />
          <p className="k-note">Classic: {learn.method.classical[task]}, eight gains found by search on the same reward and the same kind of joints in {num(r.classic_tuning_s)} s. Network: trained for {num(r.training.seconds)} s on {r.training.envs.toLocaleString("en-GB")} joints and {r.training.threads} threads, {num(r.training.samples / 1e6)} million decisions.</p>
        </div>
        <Runs r={r} up={up} />
      </div>
      <Worst r={r} up={up} />
      <Again key={task} task={task} r={r} plant={plant} />
    </section>
  );
}
/** What the tracking exam asks for, counted from the build's own table. */
function asks(r: TaskReport) {
  const k = r.exam.by_kind; if (!k?.length) return "";
  const all = k.reduce((a, x) => a + x.episodes, 0), share = (f: (n: string) => boolean) => Math.round((k.filter((x) => f(x.kind)).reduce((a, x) => a + x.episodes, 0) / all) * 100);
  return ` ${share((n) => n.startsWith("one move"))}% make one smooth move, the others follow waves, and ${share((n) => !/no push/.test(n))}% get pushed on the way.`;
}
function Marksheet({ r, task, p, c }: { r: TaskReport; task: Task; p: Marks; c: Marks }) {
  const up = task === "swingup", n = useEntity(`block:policy.${task}`), k = useEntity(`block:classic.${task}`);
  const rows: [string, (m: Marks) => string, (m: Marks) => number, boolean][] = [
    ...(up ? [["Swings up and stays", (m: Marks) => `${pc(m.success)}`, (m: Marks) => m.success, true], ["Failures", (m: Marks) => `${m.failures} of ${r.exam.exam_episodes.toLocaleString("en-GB")}`, (m: Marks) => m.failures, false], ["Time to stand, typical", (m: Marks) => (m.settle_median_s == null ? "–" : `${num(m.settle_median_s)} s`), (m: Marks) => m.settle_median_s ?? 99, false], ["Time to stand, slowest", (m: Marks) => (m.settle_worst_s == null ? "–" : `${num(m.settle_worst_s)} s`), (m: Marks) => m.settle_worst_s ?? 99, false]] as typeof rows : [["Kept hold of the target", (m: Marks) => pc(m.success), (m: Marks) => m.success, true]] as typeof rows),
    [up ? "Lean when standing, typical" : "Error, typical", (m) => mrad(m.rms_median), (m) => m.rms_median, false], ["One joint in twenty is worse than", (m) => mrad(m.rms_p95), (m) => m.rms_p95, false],
    [up ? "Worst joint" : "Error, worst joint", (m) => mrad(m.rms_worst), (m) => m.rms_worst, false], ...(!up ? [["Largest slip at any moment", (m: Marks) => mrad(m.peak_worst), (m: Marks) => m.peak_worst, false]] as typeof rows : []),
    ["Rms current", (m) => `${num(m.rms_iq)} A`, (m) => m.rms_iq, false], [`Buzz: current change every ${num(1000 / r.rate_hz)} ms`, (m) => `${num(m.current_jerk)} A`, (m) => m.current_jerk, false],
  ];
  return (
    <table className="k-table ar-marks">
      <thead><tr><th /><th className="n"><button className="fig-name" data-selected={n.selected || undefined} onClick={() => n.select()}><b>Network</b></button></th><th className="n"><button className="fig-name" data-selected={k.selected || undefined} onClick={() => k.select()}><b>Classic</b></button></th></tr></thead>
      <tbody>{rows.map(([name, show, val, more]) => { const a = val(p), b = val(c), w = a === b ? 0 : a > b === more ? 1 : 2; return <Row key={name} entity={/^Swings|^Failures/.test(name) ? "check:learn.swingup_success" : name === "Error, typical" ? "check:learn.track_rms" : `block:policy.${task}`}><td>{name}</td><td className="n" data-win={w === 1 || undefined}>{show(p)}</td><td className="n" data-win={w === 2 || undefined}>{show(c)}</td></Row>; })}</tbody>
    </table>
  );
}
function Runs({ r, up }: { r: TaskReport; up: boolean }) {
  const [k, setK] = useState(0), t = r.traces[k]; if (!t) return null;
  // a run that went up on the other side is mirrored, so both start at 0 and end at 180
  const off = (who: "policy" | "classic") => (up ? t.runs[who].q.map((v) => (v * ((t.runs[who].goal ?? 1) < 0 ? -1 : 1) * 180) / Math.PI) : t.runs[who].q.map((v, i) => (v - t.ref[i]) * 1e3));
  const on = t.push_nm?.findIndex((v) => v !== 0) ?? -1, gone = on < 0 ? -1 : t.push_nm!.findIndex((v, i) => i > on && v === 0), push = on < 0 ? undefined : [{ x: t.t[on], label: `${num(t.push_nm![on])} Nm push` }, ...(gone > 0 ? [{ x: t.t[gone], label: "gone" }] : [])];
  return (
    <div className="ar-exam-r">
      <Seg label="Which joint" value={String(k)} onPick={(v) => setK(Number(v))} of={r.traces.map((x, i) => ({ id: String(i), name: x.joint.charAt(0).toUpperCase() + x.joint.slice(1) }))} />
      <LinePlot entity={`plot:learn.${up ? "swingup" : "track"}_run`} title={up ? "Angle on the way up" : "Distance from the target"} sub={`${num(t.payload_kg)} kg, ${num(t.friction_nm)} Nm gear friction, ${num(t.play_deg)}° play`} height={230} x={t.t} xAxis={{ label: "Time", unit: "s" }} yAxis={up ? { label: "Angle", unit: "deg" } : { label: "Error", unit: "mrad" }}
        series={[{ name: "Network", y: off("policy"), slot: 0 }, { name: "Classic", y: off("classic"), slot: 1 }]} marks={up ? [{ y: 180, label: "upright" }] : push} />
      <LinePlot entity={`plot:learn.${up ? "swingup" : "track"}_current`} title="Current it asked for" height={170} x={t.t} xAxis={{ label: "Time", unit: "s" }} yAxis={{ unit: "A" }} series={[{ name: "Network", y: t.runs.policy.iq, slot: 0 }, { name: "Classic", y: t.runs.classic.iq, slot: 1 }]} marks={push?.map((m) => ({ x: m.x }))} />
    </div>
  );
}
function Worst({ r, up }: { r: TaskReport; up: boolean }) {
  const show = (rows: TaskReport["hardest_for_policy"], who: string, id: string) => (
    <Commentable entity={id} className="ar-hard">
      <h3 className="k-h3">Hardest for the {who}</h3>
      <div className="k-scroll"><table className="k-table"><thead><tr><th>Result</th><th className="n">Load</th><th className="n">Friction</th><th className="n">Play</th><th className="n">Lost in gears</th></tr></thead>
        <tbody>{rows.slice(0, 4).map((h, i) => <tr key={i}><td className="ar-nw">{h.success ? mrad(h.rms_err) : <><b>Failed</b><small className="k-note ar-block">{num(h.rms_err)} rad off</small></>}</td><td className="n">{num(h.gravity_nm)} Nm</td><td className="n">{num(h.friction_nm)} Nm</td><td className="n">{num(h.play_deg)}°</td><td className="n">{pc(h.load_loss)}</td></tr>)}</tbody></table></div>
    </Commentable>
  );
  return (
    <div className="ar-worst">
      {show(r.hardest_for_policy, "network", `block:policy.${up ? "swingup" : "track"}`)}
      {show(r.hardest_for_classic, "classic", `block:classic.${up ? "swingup" : "track"}`)}
      <Commentable entity="param:plant.tc_out" className="ar-hard">
        <h3 className="k-h3">{up ? "Success against gear friction" : "Typical error against gear friction"}</h3>
        <div className="k-scroll"><table className="k-table"><thead><tr><th>Friction, a quarter of the joints each</th><th className="n">Network</th><th className="n">Classic</th></tr></thead>
          <tbody>{r.by_friction.map((b, i) => <tr key={i}><td>{num(b.friction_nm[0])} to {num(b.friction_nm[1])} Nm</td><td className="n">{up ? pc(b.policy_success) : mrad(b.policy_rms)}</td><td className="n">{up ? pc(b.classic_success) : mrad(b.classic_rms)}</td></tr>)}</tbody></table></div>
      </Commentable>
    </div>
  );
}

/** Do not take our word for it: the same exam, in the reader's own browser. */
function Again({ task, r, plant }: { task: Task; r: TaskReport; plant: PlantFile }) {
  const { manifest } = useDesign(), file = `policy_${task}.json`, has = hasFile(manifest, file), pol = useArtifact<PolicyFile>(has ? file : "plant.json");
  const fresh = useFresh((s) => s.fresh), mine = fresh?.task === task && fresh.plant === plant ? fresh : null;
  const [sheets, setSheets] = useState<Record<string, Sheet>>({}), [busy, setBusy] = useState(""), [error, setError] = useState(""), [mode, setMode] = useState<"quick" | "full">("quick"), [ran, setRan] = useState<"quick" | "full">("quick");
  const w = useRef<Worker | null>(null), here = useRef(true), [clock, setClock] = useState(0);
  useEffect(() => { here.current = true; return () => { here.current = false; w.current?.terminate(); }; }, []);
  useEffect(() => { if (!busy) return; const t0 = Date.now(), i = setInterval(() => setClock((Date.now() - t0) / 1000), 200); return () => clearInterval(i); }, [!!busy]);
  const run = async () => {
    const who: [string, Controller][] = [...(mine ? [["yours", mine.policy] as [string, Controller]] : []), ...(has && pol.data ? [["network", pol.data] as [string, Controller]] : []), ["classic", { gains: r.classic_gains_raw }]];
    setSheets({}); setError(""); setClock(0); setRan(mode); setBusy(who[0][0]);
    let wk: Worker | null = null;
    try {
      const core = await sharedCore();
      if (!here.current) return;
      const run = (wk = w.current = new Worker(new URL("./exam.worker.ts", import.meta.url), { type: "module" }));
      for (const [i, [id, ctrl]] of who.entries()) {
        setBusy(id);
        const say = await new Promise<ExamSay>((ok, no) => { run.onmessage = (e: MessageEvent<ExamSay>) => ok(e.data); run.onerror = (e) => no(new Error(e.message)); run.postMessage({ id: i, module: core.module, plant, task, ctrl, episodes: mode === "full" ? r.exam.exam_episodes : 1024, seed: mode === "full" ? 99 : 20261223, fine: mode === "full" } satisfies ExamAsk); });
        if ("error" in say) throw new Error(say.error);
        setSheets((s) => ({ ...s, [id]: say.sheet }));
      }
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { wk?.terminate(); setBusy(""); }
  };
  const name: Record<string, string> = { yours: "Yours, just trained", network: "Network from the build", classic: "Classic" }, up = task === "swingup";
  const a = sheets.yours ?? sheets.network, b = sheets.classic, aName = sheets.yours ? "yours" : "the network";
  const same = ran === "full" && sheets.network && Math.round(sheets.network.success * r.exam.exam_episodes) === Math.round(r.exam.policy.success * r.exam.exam_episodes);
  return (
    <div className="ar-again">
      <div className="ar-again-l">
        <div className="mo-head"><h3 className="k-h3">Run the exam yourself</h3><Origin live /></div>
        <p className="k-prose">It runs in this browser{mine ? ", with the policy you just trained" : ""}. The full one uses the same joints and the same fine steps as the build's exam, so it must give the same numbers.</p>
        <div className="mo-row"><Seg label="Which exam" value={mode} onPick={setMode} of={[{ id: "quick", name: "1,024 new joints, seconds" }, { id: "full", name: `The build's ${r.exam.exam_episodes.toLocaleString("en-GB")}, a minute or two` }]} /></div>
        <button className="k-btn solid" disabled={!!busy} onClick={run}>{busy ? `Examining: ${name[busy]?.toLowerCase()}, ${num(clock)} s` : mine ? "Examine all three" : "Examine both"}</button>
        {error && <p className="mo-lawerr" role="alert">{error}</p>}
        {Object.keys(sheets).length > 0 && <div className="k-scroll"><table className="k-table"><thead><tr><th>Worked out here</th>{up && <th className="n">Swings up</th>}<th className="n">Typical error</th><th className="n">1 in 20 worse than</th><th className="n">Worst</th></tr></thead>
          <tbody>{Object.entries(sheets).map(([id, s]) => <Row key={id} entity={id === "classic" ? `block:classic.${task}` : id === "network" ? `block:policy.${task}` : `plot:live.exam_${task}`}><td>{id === "yours" ? <b>{name[id]}</b> : name[id]}</td>{up && <td className="n"><b>{pc(s.success)}</b></td>}<td className="n">{mrad(s.median)}</td><td className="n">{mrad(s.p95)}</td><td className="n">{mrad(s.worst)}</td></Row>)}</tbody></table></div>}
        {ran === "full" && sheets.network && !same && <p className="mo-lawerr">Not the same as the build: {Math.round(sheets.network.success * r.exam.exam_episodes)} joints pass here, {Math.round(r.exam.policy.success * r.exam.exam_episodes)} there. The physics core in this studio is not the one this version was built with. Build the learn step again.</p>}
        {same && <p className="k-note">Same result as the build: {Math.round(r.exam.policy.success * r.exam.exam_episodes)} of {r.exam.exam_episodes} joints pass, typical error {mrad(sheets.network.median)} here and {mrad(r.exam.policy.rms_median)} there.</p>}
      </div>
      {a && b && <Scatter entity={`plot:live.exam_${task}`} title={`Every joint: ${aName} against the classic`} sub={`One dot per joint. High: ${aName === "yours" ? "yours" : "the network"} is far off. Right: the classic is far off. Hollow: one of them failed`} height={340} xAxis={{ label: "Error of the classic", unit: "mrad", log: true }} yAxis={{ label: `Error of ${aName}`, unit: "mrad", log: true }} groups={up ? undefined : ["Left alone", "Pushed from outside"]} points={dots(a, b)} />}
    </div>
  );
}
function dots(a: Sheet, b: Sheet): ScatterPoint[] {
  const n = Math.min(a.rms.length, b.rms.length), step = Math.max(1, Math.floor(n / 700)), out: ScatterPoint[] = [];
  for (let i = 0; i < n; i++) { const bad = !a.ok[i] || !b.ok[i]; if (i % step && !bad) continue; const k = a.kinds[i]; out.push({ name: `Joint ${i + 1}`, group: k && k.push_nm !== 0 ? 1 : 0, x: Math.max(0.1, b.rms[i] * 1e3), y: Math.max(0.1, a.rms[i] * 1e3), out: bad, more: [...(k ? [{ name: "asked for", text: `${k.move ? `one move of ${num(k.move_rad)} rad` : "waves"}${k.push_nm ? `, ${num(k.push_nm)} Nm push` : ""}` }] : []), { name: "load", text: `${num(a.gravity[i])} Nm` }, { name: "friction", text: `${num(a.friction[i])} Nm` }, { name: "play", text: `${num((a.play[i] * 180) / Math.PI)}°` }] }); }
  return out;
}
