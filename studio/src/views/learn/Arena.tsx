/** The arena: every joint you see is learning right now. */
import { useEffect, useMemo, useRef, useState } from "react";
import { calm, Commentable, go, LinePlot, num, Plate, seriesColor, StatusMark, useEntity } from "../../kit";
import type { PlantFile, Task } from "../../core";
import { whenStill } from "../../skins/engine/stillness";
import { bring, Fast, inkFor, Origin, Seg, sheetOf } from "../motion/bits";
import { useFresh } from "../motion/fresh";
import { Field, type Watched } from "./field";
import { enter, leave, useSchool, type Level, type School } from "./school";
import type { LearnFile } from "./types";

const set = useSchool.setState;
const big = (n: number) => Math.round(n).toLocaleString("en-GB");

export function Arena({ plant, learn }: { plant: PlantFile; learn?: LearnFile }) {
  const [school, setSchool] = useState<School | null>(null), [field, setField] = useState<Field | null>(null), [broken, setBroken] = useState("");
  const s = useSchool(), cv = useRef<HTMLCanvasElement>(null), box = useRef<HTMLDivElement>(null), live = useRef<School | null>(null);
  useEffect(() => {
    const { school: sc, fresh } = enter(plant); live.current = sc; setSchool(sc);
    // it starts by itself: that is the point of this page. Not for people who asked for less movement, or for quiet
    if (fresh && !calm()) void sc.start();
    return () => { live.current = null; leave(sc); setSchool(null); };
  }, [plant]);
  useEffect(() => {
    let f: Field | null = null, ro: ResizeObserver | null = null;
    const off = whenStill(() => {
    try { f = new Field(cv.current!, () => live.current, () => useSchool.getState().task, () => [useSchool.getState().classes, useSchool.getState().envs]); } catch { setBroken("This browser could not start 3D graphics. The training below still runs."); return; }
    ro = new ResizeObserver(() => box.current && f?.resize(box.current.clientWidth, box.current.clientHeight));
    ro.observe(box.current!); setField(f);
    });
    return () => { off(); ro?.disconnect(); f?.dispose(); setField(null); };
  }, []);
  // no work for a tab nobody looks at, unless they come back
  useEffect(() => { let was = false; const f = () => { const sc = live.current; if (!sc) return; if (document.hidden) { was = useSchool.getState().phase === "running"; if (was) sc.pause(true); } else if (was) sc.pause(false); }; document.addEventListener("visibilitychange", f); return () => document.removeEventListener("visibilitychange", f); }, []);
  useEffect(() => { if (field) field.hold = s.phase === "paused"; }, [field, s.phase]);

  const again = (over: Partial<{ task: Task; level: Level; seed: number }> = {}) => { set(over); field?.watch(null); void school?.start(); };
  const total = s.classes * s.envs, sum = (f: (c: School["classes"][number]) => number) => school?.classes.reduce((a, c) => a + f(c), 0) ?? 0;
  const e = useEntity(`block:policy.${s.task}`);
  return (
    <section className="ar" aria-label="Thousands of joints learning">
      <div className="ar-field" ref={box} onPointerMove={(ev) => { if (!field || ev.pointerType === "touch") return; const r = ev.currentTarget.getBoundingClientRect(); field.look = { x: ((ev.clientX - r.left) / r.width) * 2 - 1, y: 1 - ((ev.clientY - r.top) / r.height) * 2 }; }}
        onPointerLeave={() => { if (field) field.look = { x: 0, y: 0 }; }} onClick={(ev) => { if (!field || (ev.target as Element).closest("button,.ar-loupe")) return; const r = ev.currentTarget.getBoundingClientRect(), w = field.nearest(ev.clientX - r.left, ev.clientY - r.top); if (w) field.watch(w); }}>
        <canvas ref={cv} role="img" aria-label={`${big(total)} simulated joints, each swinging as its controller learns`} />
        <div className="ar-say">
          <Origin live />
          <Commentable as="p" className="ar-big" entity={`plot:live.arena_${s.task}`}><Fast every={90} read={() => (field?.shown ? big(field.doing) : "0")} /> <small>of {big(total)} {s.task === "swingup" ? "standing" : "on target"}</small></Commentable>
          <p className="ar-sub"><Fast every={200} read={() => { const c = school?.classes ?? [], sec = Math.max(0, ...c.map((x) => x.seconds)); return sec ? `${sec.toFixed(0)} s of training, ${big(sum((x) => x.samples))} decisions, ${num(sum((x) => x.speed) / 1e6)} million a second` : s.phase === "failed" ? "" : s.phase === "idle" ? "They hang still until you start the training" : "Lining up"; }} /></p>
          {s.back && s.phase !== "idle" && <p className="ar-sub">It waited while you were away and goes on where it stopped.</p>}
        </div>
        {field && school && <Labels field={field} n={s.classes} school={school} tick={s.tick} />}
        {field && school && s.phase !== "idle" && <Loupe field={field} school={school} task={s.task} />}
        {(broken || s.phase === "failed") && <div className="mo-banner" role="alert"><b>{broken || "The training stopped."}</b><span>{s.error}</span></div>}
      </div>
      <div className="ar-desk">
        <button className="k-btn solid" onClick={() => (s.phase === "idle" ? again() : school?.pause(s.phase !== "paused"))} disabled={s.phase === "starting"}>{s.phase === "idle" ? "Start training" : s.phase === "paused" ? "Go on" : s.phase === "starting" ? "Starting" : "Pause"}</button>
        <button className="k-btn" onClick={() => again()}>Forget everything</button>
        <button className="k-btn" onClick={() => again({ seed: s.seed + s.classes })} title="Other random numbers: another first guess, other joints">Other luck</button>
        <Seg<Task> label="Task" value={s.task} onPick={(task) => again({ task })} of={[{ id: "swingup", name: "Swing it up" }, { id: "track", name: "Follow a target" }]} />
        <Seg<Level> label="How different the joints are" value={s.level} onPick={(level) => again({ level })} of={[{ id: "easy", name: "All the same" }, { id: "printed", name: "As printed" }, { id: "rough", name: "Badly printed" }]} />
      </div>
      <p className="k-prose ar-what">{s.task === "swingup" ? "The weight is too heavy to lift with the continuous current, so the joint has to discover swinging. " : "Every joint chases its own moving target, the short mark on its circle. "}
        {s.classes === 1 ? `${big(s.envs)} joints share one small network` : `${s.classes} classes of ${big(s.envs)} joints, one small network per class, same lesson, different random numbers`}. {s.level === "easy" ? "All joints are identical apart from the load." : s.level === "printed" ? "Each joint has its own friction, play, stiffness, motor and load, drawn from the ranges in the plant data." : "Friction, play and stiffness spread almost twice as far as we expect from the printer."} Nobody shows them how.{s.task === "swingup" ? " Every 6 seconds a joint is swapped for a new one somewhere on the circle, so some are always on their way up." : ""}
        {" "}<button className="k-link" onClick={() => e.select()}>Talk about the learned controller</button></p>
      {school && <Curves school={school} learn={learn} task={s.task} level={s.level} tick={s.tick} />}
      {school && <Graduate plant={plant} school={school} task={s.task} tick={s.tick} level={s.level} />}
    </section>
  );
}

function Labels({ field, n, school, tick }: { field: Field; n: number; school: School; tick: number }) {
  const asked = useEntity("check:learn.swingup_success").check?.limit ?? null;
  const refs = useRef<(HTMLSpanElement | null)[]>([]), ring = useRef<HTMLElement>(null);
  useEffect(() => { const f = () => { for (let i = 0; i < n; i++) { const el = refs.current[i], b = field.block(i); if (el && b) { el.style.transform = `translate(${b.x}px, 0)`; el.style.width = `${b.w}px`; } }
    const p = field.watched && field.spot(field.watched), r = ring.current; if (r) r.hidden = !p; if (p && r) { const d = Math.max(20, p.r * 2.7); r.style.transform = `translate(${p.x - d / 2}px, ${p.y - d / 2}px)`; r.style.width = r.style.height = `${d}px`; } }; field.onFrame.add(f); return () => { field.onFrame.delete(f); }; }, [field, n]);
  void tick;
  return <div className="ar-labels" aria-hidden="true"><i className="ar-ring" ref={ring} hidden />{Array.from({ length: n }, (_, i) => { const c = school.classes[i], x = c?.exams.at(-1), made = useSchool.getState().task === "swingup" && asked != null && !!x && x.success * 100 >= asked; return <span key={i} ref={(el) => { refs.current[i] = el; }}><i style={{ background: seriesColor(i) }} /><b>Class {i + 1}</b> <em>{x ? (useSchool.getState().task === "swingup" ? `${Math.round(x.success * 100)}%` : `${num(x.rms_median * 1e3)} mrad`) : ""}</em>{made && <StatusMark status="pass" bare />}</span>; })}</div>;
}

/** One joint under the magnifier. Click any other to look at that one. */
function Loupe({ field, school, task }: { field: Field; school: School; task: Task }) {
  const cv = useRef<HTMLCanvasElement>(null), [who, setWho] = useState<Watched | null>(null);
  useEffect(() => {
    const c = cv.current!, trace: number[] = [];
    let raf = 0, seen: Watched | null = null;
    const draw = () => {
      raf = requestAnimationFrame(draw);
      const cls = school.classes[0]; if (!cls) return;
      if (!field.watched || field.watched.joint >= cls.envs || field.watched.cls >= school.classes.length) field.watch({ cls: school.classes.length > 2 ? 1 : 0, joint: 3 + Math.floor(cls.envs * 0.02) });
      const w = field.watched!; if (w !== seen) { seen = w; trace.length = 0; setWho(w); }
      if (!c.clientWidth) return;
      const [g, W, H] = sheetOf(c), ink = inkFor(c), [a, t] = field.read(w), R = Math.min(W, H - 40) * 0.42, x = W / 2, y = R + 12;
      if (!field.hold) { trace.push(task === "swingup" ? -Math.cos(a) : Math.atan2(Math.sin(a - t), Math.cos(a - t)) * 4); if (trace.length > 240) trace.shift(); }
      g.strokeStyle = ink.is("rule-strong"); g.lineWidth = 1; g.beginPath(); g.arc(x, y, R, 0, 7); g.stroke();
      g.strokeStyle = ink.is("ink"); g.lineWidth = 1.5; g.setLineDash([5, 4]); g.beginPath(); g.moveTo(x, y); g.lineTo(x + R * Math.sin(t), y + R * Math.cos(t)); g.stroke(); g.setLineDash([]);
      const tx = x + R * 0.84 * Math.sin(a), ty = y + R * 0.84 * Math.cos(a);
      g.strokeStyle = g.fillStyle = ink.is("pink"); g.lineWidth = 7; g.beginPath(); g.moveTo(x, y); g.lineTo(tx, ty); g.stroke(); g.fillRect(tx - 9, ty - 9, 18, 18);
      g.fillStyle = ink.is("ink"); g.beginPath(); g.arc(x, y, 6, 0, 7); g.fill();
      const y0 = H - 14, amp = 11; g.strokeStyle = ink.is("rule"); g.lineWidth = 1; g.beginPath(); g.moveTo(8, y0 - (task === "swingup" ? amp : 0)); g.lineTo(W - 8, y0 - (task === "swingup" ? amp : 0)); g.stroke();
      g.strokeStyle = ink.is("ink"); g.lineWidth = 1.75; g.beginPath(); trace.forEach((v, i) => { const X = 8 + ((W - 16) * i) / 239, Y = y0 - Math.max(-1, Math.min(1, v)) * amp; if (i) g.lineTo(X, Y); else g.moveTo(X, Y); }); g.stroke();
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [field, school, task]);
  return <Plate role="sheet" hold={false} seed="loupe" className="ar-loupe"><b>{who ? `Joint ${who.joint + 1}, class ${who.cls + 1}` : "One joint"}</b><canvas ref={cv} aria-hidden="true" /><span>{task === "swingup" ? "Line at the top: upright" : "Error, ×4"}</span></Plate>;
}

function Curves({ school, learn, task, level, tick }: { school: School; learn?: LearnFile; task: Task; level: Level; tick: number }) {
  const asked = useEntity("check:learn.swingup_success").check?.limit;
  const d = useMemo(() => {
    const cs = school.classes, up = task === "swingup", val = (e: { success: number; rms_median: number }) => (up ? e.success * 100 : e.rms_median * 1e3);
    if (!cs.some((c) => c.exams.length > 1)) return null;
    // the classes report at their own moments: one shared axis, straight lines between what each of them reported
    const grid = (all: { samples: number }[][], most: number) => { const g = [...new Set(all.flat().map((p) => p.samples))].sort((x, y) => x - y), k = Math.max(1, Math.floor(g.length / most)); return g.filter((_, i) => i % k === 0 || i === g.length - 1); };
    const on = <T extends { samples: number }>(g: number[], ps: T[], f: (p: T) => number) => { let i = 0; return g.map((x) => { while (i < ps.length && ps[i].samples < x) i++; if (i >= ps.length) return NaN; if (ps[i].samples === x) return f(ps[i]); if (!i) return NaN; const p = ps[i - 1], q = ps[i]; return f(p) + ((f(q) - f(p)) * (x - p.samples)) / (q.samples - p.samples); }); };
    const gx = grid(cs.map((c) => c.exams), 400), gr = grid(cs.map((c) => c.reward), 400), native = learn?.tasks[task]?.curve;
    return {
      x: gx.map((v) => v / 1e6), exams: [...(native?.length && level === "printed" ? [{ name: `The build, one class of ${big(learn!.tasks[task]!.training.envs)}`, y: on(gx, native, val), quiet: true }] : []), ...cs.map((c, i) => ({ name: `Class ${i + 1}`, y: on(gx, c.exams, val), slot: i }))],
      rx: gr.map((v) => v / 1e6), reward: cs.map((c, i) => ({ name: `Class ${i + 1}`, y: on(gr, c.reward, (p) => p.reward), slot: i })),
    };
  }, [school, tick, task, level, learn]);
  return (
    <div className="ar-curves">
      {d ? <>
        <LinePlot entity={`plot:learn.${task}`} title={task === "swingup" ? "Exam: share that swings up and stays" : "Exam: typical error"} sub="256 fixed joints the class never practised on, no random exploration" height={220} x={d.x} xAxis={{ label: "Practice per class", unit: "million decisions" }}
          yAxis={task === "swingup" ? { unit: "%", domain: [0, 100] } : { label: "Median rms error", unit: "mrad", log: true }} series={d.exams} marks={task === "swingup" && asked != null ? [{ y: asked, label: `at least ${num(asked)}%` }] : undefined} />
        <LinePlot entity={`plot:live.reward_${task}`} title="Reward while practising" sub="Average per decision, with random exploration. This is all the feedback they get" height={220} x={d.rx} xAxis={{ label: "Practice per class", unit: "million decisions" }} yAxis={{}} series={d.reward} />
      </> : <p className="k-note ar-wait">The curves appear after the first two exams, a few seconds into the training.</p>}
    </div>
  );
}

function Graduate({ plant, school, task, tick, level }: { plant: PlantFile; school: School; task: Task; tick: number; level: Level }) {
  void tick;
  const b = school.best(), good = !!b && (task === "swingup" ? b.exam.success > 0.5 : b.exam.rms_median < 0.05);
  const keep = () => b && useFresh.setState({ fresh: { plant, policy: b.policy, task, success: b.exam.success, samples: b.exam.samples, seconds: b.cls.seconds, seed: b.cls.seed } });
  return (
    <Plate role="dark" seed="graduate" className="ar-grad">
      <p>{b ? <><Commentable as="span" look="inline" entity={`plot:learn.${task}`}><b className="k-num">{task === "swingup" ? `${Math.round(b.exam.success * 100)}%` : `${num(b.exam.rms_median * 1e3)} mrad`}</b></Commentable><span>is the best exam so far, by class {b.cls.id + 1} after {num(b.exam.samples / 1e6)} million decisions{level !== "printed" ? ", on joints of the chosen difficulty" : ""}.</span></> : <span>Nobody has sat an exam yet.</span>}</p>
      <div className="mo-row">
        <button className="k-btn solid" disabled={!good} title={good ? undefined : "Wait until a class has learned something worth flying"} onClick={() => { keep(); useFresh.setState({ send: true }); go({ view: "motion" }); }}>Put it in the live joint</button>
        <button className="k-btn" disabled={!good} title={good ? undefined : "Wait until a class has learned something"} onClick={() => { keep(); school.pause(true); bring("ar-exam"); }}>Send it to the exam below</button>
      </div>
    </Plate>
  );
}
