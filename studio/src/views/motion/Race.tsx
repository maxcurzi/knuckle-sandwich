/** Write a control law and race it. Everybody gets the same joints, the same sensors, the same shoves and the same rules. */
import { useEffect, useMemo, useRef, useState } from "react";
import { LinePlot, notify, num, seriesColor } from "../../kit";
import { Row, Seg } from "./bits";
import type { Firmware } from "./law";
import type { Ranges, Values } from "./loop";
import { jointKinds, LAP_HZ, points, RULES, SCENARIOS, type JointKind, type Lap, type Scenario } from "./scenarios";
import { keepLaw, Post, setRig, START_LAW, useRig, type Twin, type Who } from "./twin";
import type { DriverSpec, FromTwin } from "./twin.worker";

const LAWS: { name: string; src: string }[] = [
  { name: "PD and gravity", src: START_LAW },
  { name: "Computed torque", src: `// Say what the arm needs, then correct what is left. Every number comes from the data sheet p.
function control(s, ref, mem, p) {
  const J = p.J_out + p.arm_J + p.payload_m * p.arm_l ** 2 + p.J_rotor * p.ratio ** 2;
  const G = (p.arm_m / 2 + p.payload_m) * p.arm_l * p.g;
  const e = ref.q - s.q, de = ref.w - s.w;
  mem.sum = Math.max(-0.6, Math.min(0.6, (mem.sum ?? 0) + 250 * e * 1e-3));
  const friction = (p.tc_out + p.tc_rotor * p.ratio) * Math.tanh(ref.w / 0.05);
  const torque = J * (ref.a + 60 * de + 1600 * e) + G * Math.sin(ref.q) + friction + mem.sum;
  return torque / (p.Kt * p.ratio);
}` },
  { name: "Bang-bang", src: `// Full current toward the target. Fast, hot and loud: look at the buzz column.
function control(s, ref, mem, p) {
  const ahead = ref.q - (s.q + 0.03 * s.w);
  return ahead > 0.002 ? 4 : ahead < -0.002 ? -4 : 0;
}` },
  { name: "Swing-up", src: `// Pump energy until the arm nearly reaches the top, then catch it. Needs the swing-up race.
function control(s, ref, mem, p) {
  const m = mem.m ?? (mem.m = 1.2);                          // the payload is a guess: nobody tells you
  const G = (p.arm_m / 2 + m) * p.arm_l * p.g;
  const J = p.J_out + p.arm_J + m * p.arm_l ** 2 + p.J_rotor * p.ratio ** 2;
  const e = Math.atan2(Math.sin(s.q - Math.PI), Math.cos(s.q - Math.PI)), k = p.Kt * p.ratio;
  if (Math.abs(e) < 0.5 && Math.abs(s.w) < 5) return (-26 * e - 1.8 * s.w + G * Math.sin(s.q)) / k;
  const missing = G * 1.1 - (0.5 * J * s.w * s.w - G * Math.cos(s.q));
  const push = Math.abs(s.w) > 0.8 ? Math.sign(s.w) : Math.sin(s.q) > 0.1 ? -1 : 1;
  return Math.max(-p.i_cont, Math.min(p.i_cont, 3 * push * missing));
}` },
];
export interface Rider { id: Who; name: string; driver: DriverSpec | null; why?: string }

export function Race({ twin, fw, values, rand, riders, swing }: { twin: Twin; fw: Firmware | null; values: Values; rand: Ranges; riders: Rider[]; swing: [number, number] | null }) {
  const law = useRig((s) => s.law), lawError = useRig((s) => s.lawError), who = useRig((s) => s.who);
  const [track, setTrack] = useState(SCENARIOS[0].id), sc = SCENARIOS.find((s) => s.id === track)!;
  const [state, setState] = useState<"idle" | "running" | string>("idle");
  const [res, setRes] = useState<{ sc: Scenario; joints: JointKind[]; laps: Record<string, Lap[]>; errors: Record<string, string>; ms: number } | null>(null);
  const [joint, setJoint] = useState("typical");
  const post = useRef<Post | null>(null), hear = useRef<(m: FromTwin) => void>(() => {}), timer = useRef(0);
  const open = () => new Post(twin.plant, fw, (m) => hear.current(m), (m) => { clearTimeout(timer.current); setState(m); });
  useEffect(() => { post.current = open(); return () => { clearTimeout(timer.current); post.current?.stop(); }; }, [twin, fw]);
  const field = riders.filter((r) => r.driver && r.id !== "off");
  const race = () => {
    const joints = jointKinds(values, rand, swing, sc.job);
    setState("running");
    hear.current = (m) => {
      if (m.type === "error") { clearTimeout(timer.current); setState(m.message); return; }
      if (m.type !== "race") return;
      clearTimeout(timer.current); setState("idle"); setRes({ sc, joints, laps: m.laps, errors: m.errors, ms: m.ms });
      if (m.errors.code) setRig({ lawError: m.errors.code });
    };
    timer.current = window.setTimeout(() => { post.current?.stop(); post.current = open(); setState("idle"); setRig({ lawError: "The race did not finish within 20 s. Is there an endless loop?" }); }, 20_000);
    post.current?.send({ type: "race", id: 1, scenario: sc, joints, who: [...field.map((r) => ({ id: r.id, driver: r.driver! })), { id: "code", driver: { kind: "code", src: law } }] });
  };
  const names = useMemo(() => new Map<string, string>([...riders.map((r) => [r.id, r.name] as const), ["code", "Your law"]]), [riders]);
  return (
    <div className="mo-race">
      <div className="mo-code">
        <div className="mo-row"><span className="k-h3">Your law</span><div className="k-seg" role="group" aria-label="Start from">{LAWS.map((l) => <button key={l.name} type="button" aria-pressed={law === l.src} onClick={() => { if (LAWS.some((x) => x.src === law) || law === START_LAW || confirm("Replace what you wrote?")) keepLaw(l.src); }}>{l.name}</button>)}</div></div>
        <Editor value={law} onChange={keepLaw} />
        {lawError && <p className="mo-lawerr" role="alert">{lawError}</p>}
        <div className="mo-row">
          <button className="k-btn small" aria-pressed={who === "code"} onClick={() => { setRig({ who: "code", flying: law, lawError: "" }); notify("Your law drives the live joint"); document.getElementById("mo-top")?.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }); }}>Drive the live joint with it</button>
          <span className="k-note">Runs in this browser only. Your law gets the sensor readings, not the truth, and the firmware's current limit.</span>
        </div>
      </div>
      <div className="mo-track">
        <Seg label="Race" value={track} onPick={setTrack} of={SCENARIOS.map((s) => ({ id: s.id, name: s.title, off: s.job === "swing" && !swing ? "Needs the learn stage: it chooses the payload" : undefined }))} />
        <p className="k-prose">{sc.says}</p>
        <button className="k-btn solid mo-go" disabled={state === "running"} onClick={race}>{state === "running" ? "Racing…" : field.length ? `Race your law against ${field.length}` : "Run your law"}</button>
        {state !== "idle" && state !== "running" && <p className="mo-lawerr" role="alert">{state}</p>}
        <p className="k-note">{RULES[sc.job === "swing" ? "swing" : "go"]} Three joints, average counts.</p>
      </div>
      {res && <Result res={res} names={names} joint={joint} setJoint={setJoint} />}
    </div>
  );
}

/** the pipeline's id of a controller; a law written here has none, so the race itself is what you talk about */
const idOf = (who: string, sc: Scenario) => (who === "cascade" ? "block:ctrl.vel_loop" : who === "learned" || who === "classic" ? `block:${who === "learned" ? "policy" : "classic"}.${sc.job === "swing" ? "swingup" : "track"}` : `plot:live.race_${sc.id}`);
const SLOT: Record<string, number> = { code: 1, cascade: 0, learned: 2, classic: 3 };
function Result({ res, names, joint, setJoint }: { res: { sc: Scenario; joints: JointKind[]; laps: Record<string, Lap[]>; errors: Record<string, string>; ms: number }; names: Map<string, string>; joint: string; setJoint: (j: string) => void }) {
  const { sc, joints, laps } = res, j = Math.max(0, joints.findIndex((k) => k.id === joint));
  const rows = Object.entries(laps).map(([id, ls]) => { const ps = ls.map((l) => points(l, sc.job)), mean = (f: (p: (typeof ps)[number]) => number) => ps.reduce((a, p) => a + f(p), 0) / ps.length; return { id, name: names.get(id) ?? id, ls, error: mean((p) => p.error), heat: mean((p) => p.heat), buzz: mean((p) => p.buzz), total: mean((p) => p.total) }; }).sort((a, b) => a.total - b.total);
  const first = rows[0], mine = rows.findIndex((r) => r.id === "code");
  const n = rows[0]?.ls[j].q.length ?? 0, t = useMemo(() => Array.from({ length: n }, (_, i) => i / LAP_HZ), [n]);
  if (!first) return <p className="k-note mo-wide">Nobody finished.</p>;
  // a lap that lost the target would flatten everybody else: its line ends where it left
  const err = (l: Lap) => { let gone = false; return Array.from(l.q, (q, i) => ((gone ||= Math.abs(q - l.ref[i]) > 0.35) ? NaN : (q - l.ref[i]) * 1e3)); };
  return (
    <div className="mo-wide mo-result">
      <h3 className="mo-win">{rows.length === 1 && mine === 0 ? "Your law, alone on the track" : mine === 0 ? "Your law wins" : `${first.name} wins`}{mine > 0 && <small>your law comes in {["", "second", "third", "fourth"][mine] ?? `number ${mine + 1}`}, {num(rows[mine].total - first.total)} points behind</small>}</h3>
      <Dials rows={rows} j={j} />
      <div className="k-scroll k-scrollbar">
        <table className="k-table">
          <thead><tr><th>Points, fewest win</th><th className="n">{sc.job === "swing" ? "Time to stand" : "Error"}</th><th className="n">Heat</th><th className="n">Buzz</th><th className="n">Total</th>{joints.map((k) => <th key={k.id} className="n">{sc.job === "swing" ? `${k.title}, stands after` : `${k.title}, rms`}</th>)}</tr></thead>
          <tbody>{rows.map((r) => <Row key={r.id} entity={idOf(r.id, sc)} className={r.id === "code" ? "me" : ""}><td><i className="mo-chip" style={{ background: seriesColor(SLOT[r.id] ?? 5) }} />{r.name}</td><td className="n">{num(r.error)}</td><td className="n">{num(r.heat)}</td><td className="n">{num(r.buzz)}</td><td className="n"><b>{num(r.total)}</b></td>
            {r.ls.map((l, i) => <td key={i} className="n">{l.fault ? `fault: ${l.fault}` : sc.job === "swing" ? (l.stand == null ? "never" : `${num(l.stand)} s`) : l.ok ? `${num(l.rms * 1e3)} mrad` : "lost it"}</td>)}</Row>)}
            {Object.entries(res.errors).map(([id, e]) => <tr key={id}><td>{names.get(id)}</td><td colSpan={4 + joints.length}>Did not start: {e}</td></tr>)}</tbody>
        </table>
      </div>
      <Seg label="Joint" value={joints[j].id} onPick={setJoint} of={joints.map((k) => ({ id: k.id, name: k.title }))} />
      <LinePlot entity={`plot:live.race_${sc.id}`} title={sc.job === "swing" ? "Angle on the way up" : "Distance from the target"} sub={`${joints[j].title} joint. ${num(res.ms / 1000)} s of computing for ${rows.length * joints.length} laps of ${sc.seconds} s`} height={230} x={t} xAxis={{ label: "Time", unit: "s" }} yAxis={sc.job === "swing" ? { label: "Angle", unit: "rad" } : { label: "Error", unit: "mrad" }}
        series={rows.map((r) => ({ name: r.name, y: sc.job === "swing" ? r.ls[j].q : err(r.ls[j]), slot: SLOT[r.id] ?? 5 }))} />
    </div>
  );
}
/** The laps again, side by side, in real time. */
function Dials({ rows, j }: { rows: { id: string; name: string; ls: Lap[] }[]; j: number }) {
  const cv = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const c = cv.current!, g = c.getContext("2d")!, calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
    let raf = 0; const t0 = performance.now(), n = rows[0].ls[j].q.length;
    const css = (k: string) => getComputedStyle(c).getPropertyValue(k).trim();
    const draw = (now: number) => {
      const dpr = Math.min(2, devicePixelRatio || 1), w = c.clientWidth, h = c.clientHeight;
      if (c.width !== Math.round(w * dpr)) { c.width = Math.round(w * dpr); c.height = Math.round(h * dpr); }
      g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, w, h);
      const k = calm ? n - 1 : ((now - t0) / 1000) * LAP_HZ % (n + LAP_HZ), a = Math.min(n - 1, Math.floor(k)), b = Math.min(n - 1, a + 1), f = Math.min(1, k - a), cell = w / rows.length, R = Math.min(cell * 0.4, h * 0.4);
      rows.forEach((r, i) => {
        const l = r.ls[j], q = l.q[a] + (l.q[b] - l.q[a]) * f, ref = l.ref[a] + (l.ref[b] - l.ref[a]) * f, x = cell * (i + 0.5), y = h * 0.46;
        g.strokeStyle = css("--rule-strong"); g.lineWidth = 1; g.beginPath(); g.arc(x, y, R, 0, 7); g.stroke();
        g.strokeStyle = css("--ink"); g.setLineDash([6, 4]); g.beginPath(); g.moveTo(x, y); g.lineTo(x + R * Math.sin(ref), y + R * Math.cos(ref)); g.stroke(); g.setLineDash([]);
        const tip = [x + R * 0.86 * Math.sin(q), y + R * 0.86 * Math.cos(q)];
        g.strokeStyle = g.fillStyle = css(`--s${(SLOT[r.id] ?? 5) + 1}`); g.lineWidth = 7; g.beginPath(); g.moveTo(x, y); g.lineTo(tip[0], tip[1]); g.stroke(); g.fillRect(tip[0] - 8, tip[1] - 8, 16, 16);
        g.fillStyle = css("--ink"); g.beginPath(); g.arc(x, y, 6, 0, 7); g.fill(); g.font = "650 13px Archivo, sans-serif"; g.textAlign = "center"; g.fillText(r.name, x, h - 8, cell - 6);
      });
      if (!calm) raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [rows, j]);
  return <canvas ref={cv} className="mo-dials" role="img" aria-label="The laps of all controllers side by side, played in real time" />;
}
function Editor({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const nums = useRef<HTMLPreElement>(null), n = value.split("\n").length;
  return (
    <div className="mo-editor">
      <pre ref={nums} aria-hidden="true">{Array.from({ length: n }, (_, i) => i + 1).join("\n")}</pre>
      <textarea value={value} spellCheck={false} autoCapitalize="off" autoCorrect="off" wrap="off" aria-label="Control law in JavaScript. Escape, then Tab leaves the box." rows={Math.min(18, Math.max(12, n + 1))} onChange={(e) => onChange(e.target.value)} onScroll={(e) => { if (nums.current) nums.current.scrollTop = e.currentTarget.scrollTop; }}
        onKeyDown={(e) => {
          if (e.key === "Escape") { e.currentTarget.dataset.out = "1"; e.stopPropagation(); return; }
          if (e.key === "Tab" && !e.shiftKey && !e.currentTarget.dataset.out) { e.preventDefault(); const t = e.currentTarget, a = t.selectionStart; t.setRangeText("  ", a, t.selectionEnd, "end"); onChange(t.value); }
          delete e.currentTarget.dataset.out;
        }} />
    </div>
  );
}
