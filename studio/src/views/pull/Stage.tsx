/** The robot and its weed in 3D, and the buttons that play it. */
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { calm, JointStage, StatusMark, useLookKey, type JointScene, type Motion } from "../../kit";
import { Garden } from "./scene";
import { read, wayWord, type Act, type Choice, type End, type Rules, type Track } from "./act";
import type { Player } from "./player";

/** what stays solid: the screw and what turns it, the fins, the lead screws and the wheels. The rest turns to outlines */
const SOLID = ["coil", "shaft", "disc", "cap", "cradle", "screw_motor", "motor_gear", "sleeve", "lower_race", "upper_race", "nuts_1", "nuts_2", "pivot_pins_1", "pivot_pins_2", "guide_pins_1", "guide_pins_2", "shoe_l", "shoe_r", "fins_1", "fins_2", "fins_3", "fins_4", "screws_1", "screws_2",
  "tyres_1", "tyres_2", "tyres_3", "tyres_4", "rims_1", "rims_2", "rims_3", "rims_4"].map((p) => `part:${p}`);

/** places to look from: the cut in the ground, into the robot from its side while the weed goes into the bin, and both at once while the screw stands up over the weed */
type Three = [number, number, number];
interface Look { at: Three; r: number; from: Three }
const VIEWS: Record<"ground" | "bin" | "over" | "whole", Look> = { whole: { at: [0, 0, 84], r: 214, from: [0.42, -1, 0.24] }, ground: { at: [0, 0, -10], r: 146, from: [0.17, -1, 0.19] }, bin: { at: [0, 42, 112], r: 116, from: [1, -0.32, 0.42] }, over: { at: [0, 14, 88], r: 166, from: [0.8, -1, 0.26] } };
/** which of them a step of the whole job is seen from; all other steps happen in the ground */
const SEEN: Record<string, keyof typeof VIEWS> = { aim: "over", stand: "over", tip: "bin", open: "bin", off: "bin", pack: "bin", ready: "bin" };
const NO_TONE = () => "none" as const;
const INSIDE = [...SOLID.filter((id) => !/tyres|rims|fins/.test(id)), "part:paddle", "part:paddle_sector", "part:rear_door"];
const between = (a: Look, b: Look, t: number): Look => { const m = (p: Three, q: Three) => p.map((v, i) => v + (q[i] - v) * t) as Three; return { at: m(a.at, b.at), r: a.r + (b.r - a.r) * t, from: m(a.from, b.from) }; };

/** in a wide picture there is room beside the wheels, so it goes closer to the cut */
const aim = (s: JointScene, v: Look) => { const { clientWidth: w, clientHeight: h } = s.canvas, near = v.at[2] < 0 && h ? Math.min(1.22, Math.max(1, w / h / 1.1)) : 1; s.closeUp(v.at, v.r / near, v.from); };

type Ends = End & { job: End };
/** the whole job ends by the rules of the robot itself, often before the simulated pull does */
const endOf = (p: Player, e: Ends): End => (p.act?.mode === "job" ? e.job : e);
export const usePlayer = (p: Player) => useSyncExternalStore(p.subscribe, p.snapshot);
/** true from the moment on at which it is clear how this pull ends */
export const useTold = (p: Player) => useSyncExternalStore(p.hear, () => p.told);

export function PullStage({ player, M, choice, rules, status, ends, tones }: { player: Player; M: Motion; choice: Choice; rules: Rules; status: Track["verdict"] | null; ends: Ends | null; tones: (id: string) => "fail" | "none" }) {
  const [scene, setScene] = useState<JointScene | null>(null), [garden, setGarden] = useState<Garden | null>(null), [inside, setInside] = useState(true), look = useLookKey(), told = useTold(player);
  const box = useRef<HTMLDivElement>(null), say = useRef<HTMLParagraphElement>(null), tip = useRef<HTMLSpanElement>(null);
  usePlayer(player);
  const loaded = useCallback((s: JointScene) => {
    const g = new Garden(s, M, rules.depth); s.setMotion(M.part); g.openFoot(true);
    aim(s, VIEWS.ground); setScene(s); setGarden(g);
    return () => { M.base = null; s.setMotion(null); g.dispose(); setGarden(null); setScene(null); };
  }, [M, rules.depth]);

  // a moment: the parts, the weed, the caption and the depth beside the tip
  useEffect(() => {
    if (!garden || !scene) return;
    const show = () => {
      const m = player.now; if (!m) return;
      garden.pose(m, rules.pivot);
      if (say.current && say.current.textContent !== m.say) say.current.textContent = m.say;
      if (tip.current) { const d = Math.round(m.depth); tip.current.textContent = d >= 0 ? `${d} mm deep` : `${-d} mm above`; }
    };
    const label = () => {
      const m = player.now, el = tip.current; if (!m || !el) return;
      el.hidden = m.weed === "bin" || m.tipped === true;
      const q = scene.project(garden.place([24, 0, choice.bump - m.depth]));
      el.style.transform = `translate(${Math.round(Math.min(scene.canvas.clientWidth - el.offsetWidth - 6, q.x + 6))}px, ${Math.round(q.y - 12)}px)`;
    };
    garden.setGround({ slope: choice.slope, way: choice.way, bump: choice.bump, kpa: choice.soil, grass: choice.grass });
    garden.showLevel(choice.slope > 0 && choice.way === "across");
    player.on.add(show); scene.onDraw.add(label); show();
    return () => { player.on.delete(show); scene.onDraw.delete(label); };
  }, [garden, scene, player, choice, rules]);
  // the reader's own view wins: once somebody has turned the picture, it stays until they ask for the old one
  const place = useRef<{ now: Look; to: keyof typeof VIEWS; own: boolean }>({ now: VIEWS.ground, to: "ground", own: false });
  useEffect(() => {
    if (!scene) return;
    const p = place.current; p.own = false; p.to = inside ? "ground" : "whole"; p.now = VIEWS[p.to];
    const put = (v: Look) => { p.now = v; aim(scene, v); }, turned = () => { p.own = true; };
    let from = p.now, t = 1;
    const glide = (dt: number) => { t = Math.min(1, t + dt / 0.8); const e = t * t * (3 - 2 * t); if (!p.own) put(between(from, VIEWS[p.to], e)); if (t >= 1 || p.own) scene.onTick.delete(glide); };
    const watch = () => {
      const to = !inside ? "whole" : SEEN[player.now?.step ?? ""] ?? "ground"; if (to === p.to) return;
      p.to = to; scene.setFocus(!inside ? null : to === "ground" ? SOLID : INSIDE); if (p.own) return;
      if (player.playing && !calm()) { from = p.now; t = 0; scene.onTick.add(glide); scene.run(0); } else { scene.onTick.delete(glide); put(VIEWS[to]); }
    };
    scene.controls.addEventListener("start", turned); player.on.add(watch); put(p.now); watch();
    return () => { scene.controls.removeEventListener("start", turned); player.on.delete(watch); scene.onTick.delete(glide); };
  }, [scene, player, inside]);
  const reset = () => { const p = place.current, v = VIEWS[p.to]; p.own = false; p.now = v; if (scene) aim(scene, v); };
  useEffect(() => { garden?.look(); }, [garden, look]);
  useEffect(() => { garden?.openFoot(inside); }, [garden, inside]);
  // the loop runs only while something is playing
  useEffect(() => {
    if (!scene || !player.playing) return;
    const f = (dt: number) => player.tick(dt); scene.onTick.add(f); scene.run(0);
    return () => { scene.onTick.delete(f); };
  }, [scene, player, player.playing]);
  // out of sight it stops; the first time it comes into sight it plays once, unless somebody was faster
  const met = useRef(false);
  useEffect(() => {
    if (!garden || !box.current) return;
    const io = new IntersectionObserver(([e]) => { if (!e.isIntersecting) player.pause(); else if (!met.current && player.act) { met.current = true; if (!calm() && player.fresh) player.play(); } }, { threshold: 0.35 });
    io.observe(box.current); return () => io.disconnect();
  }, [garden, player]);

  return (
    <div className="pu-stage" ref={box}>
      <JointStage explode={0} controls={[]} extra={[]} focus={inside ? SOLID : null} padding={[0.02, 0.02]} label="The robot pulling a dandelion, with the ground cut open" onLoaded={loaded} tones={told ? tones : NO_TONE} />
      <p className="pu-say" ref={say} aria-hidden="true" />
      <span className="pu-tip" ref={tip} hidden />
      {choice.slope > 0 && <Incline c={choice} />}
      {status && ends && told && <span className="pu-flag"><StatusMark status={status === "out" ? "pass" : "fail"} label={endOf(player, ends).head} /></span>}
      <span className="pu-tools"><button aria-pressed={!inside} onClick={() => setInside(!inside)}>{inside ? "Whole robot" : "Look inside"}</button><button onClick={reset}>Reset view</button></span>
    </div>
  );
}

/** Under the picture on a narrow sheet, where it stays in sight with it: the numbers of this moment, and in one line how it ends and why, once that is clear. */
export function Strip({ player, k, ends }: { player: Player; k: Track; ends: Ends }) {
  usePlayer(player);
  const box = useRef<HTMLDivElement>(null), told = useTold(player);
  useEffect(() => {
    const show = () => {
      const m = player.now, el = box.current; if (!m || !el) return;
      const [pull, twist] = m.u != null ? [read(k.line.pull, m.u), read(k.line.twist, m.u)] : [null, null], put = (q: string, v: string) => { const e = el.querySelector(`[data-n="${q}"]`)!; if (e.textContent !== v) e.textContent = v; };
      const deep = Math.round(m.depth); put("depth", `${Math.abs(deep)}`); put("where", deep < 0 ? "above" : "deep"); put("pull", pull == null ? "–" : `${Math.abs(Math.round(pull))}`); put("way", pull != null && pull <= -0.5 ? "push" : "pull"); put("twist", twist == null ? "–" : twist.toFixed(1));
    };
    show(); return player.hear(show);
  }, [player, k]);
  return (
    <div className="pu-strip" ref={box} aria-hidden="true">
      <p className="pu-live"><span><b data-n="depth" /> mm <i data-n="where" /></span><span><b data-n="pull" /> N <i data-n="way" /></span><span><b data-n="twist" /> Nm twist</span></p>
      <p className="pu-short">{told ? <><StatusMark status={k.verdict === "out" ? "pass" : "fail"} bare /><span>{endOf(player, ends).short}</span></> : <span>The result shows here as soon as it is clear.</span>}</p>
    </div>
  );
}

const Icon = ({ on }: { on: boolean }) => <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"><path d={on ? "M3 2h4v12H3zM9 2h4v12H9z" : "M3 1.500 14 8 3 14.500z"} fill="currentColor" /></svg>;

/** The slope from the side, because the big picture looks at the nose: which way it goes down, at its true angle. */
function Incline({ c }: { c: Choice }) {
  const a = c.way === "up" ? -c.slope : c.slope;
  return (
    <svg className="pu-incline" viewBox="0 0 104 66" role="img" aria-label={`${c.slope} degrees, ${wayWord[c.way]}`}>
      <path d="M8 58H96" stroke="currentColor" strokeWidth="1.5" strokeDasharray="4 3" />
      <g transform={`rotate(${a} 52 40)`}><path d="M2 46H102" stroke="currentColor" strokeWidth="3" />
        {c.way === "across" ? <><path d="M34 12h36v24H34z" fill="none" stroke="currentColor" strokeWidth="2.5" /><path d="M27 28h8v18h-8zM69 28h8v18h-8z" fill="currentColor" /><path d="M44 20v5M60 20v5" stroke="currentColor" strokeWidth="3" /></>
          : <><path d="M28 12h40l8 10v14H28z" fill="none" stroke="currentColor" strokeWidth="2.5" /><circle cx="36" cy="37" r="9" fill="currentColor" /><circle cx="67" cy="37" r="9" fill="currentColor" /><path d="M68 20v4" stroke="currentColor" strokeWidth="3" /></>}
      </g>
    </svg>
  );
}

/** A moment worth stopping at, over the scrubber. What happens there it says only when the clock has got there. */
function Flag({ player, f, end }: { player: Player; f: Act["flags"][number]; end: number }) {
  const there = useSyncExternalStore(player.hear, () => player.t >= f.t - 1e-3);
  return <button style={{ left: `${(f.t / end) * 100}%` }} data-end={f.t / end > 0.55 || undefined} onClick={() => { player.pause(); player.seek(f.t); }}>{there ? f.say : "here it is decided"}</button>;
}

/** Two big buttons and a scrubber. The flags over the scrubber belong to what is on. */
export function Transport({ player, pull, job }: { player: Player; pull: () => void; job: () => void }) {
  usePlayer(player);
  const range = useRef<HTMLInputElement>(null), clock = useRef<HTMLOutputElement>(null), mode = player.act?.mode ?? "pull", on = player.playing, end = player.act?.length ?? 1;
  useEffect(() => {
    const put = () => { const r = range.current; if (!r || !player.act) return; const f = player.t / player.act.length; r.value = String(f * 1000); r.style.setProperty("--v", `${f * 100}%`); r.setAttribute("aria-valuetext", player.now?.say ?? ""); if (clock.current) clock.current.textContent = `${player.t.toFixed(1)} s`; };
    player.on.add(put); put(); return () => { player.on.delete(put); };
  }, [player, player.act]);
  return (
    <div className="pu-transport">
      <div className="pu-play">
        <button className={`k-btn ${mode === "pull" ? "solid" : ""}`} onClick={pull}><Icon on={on && mode === "pull"} />{on && mode === "pull" ? "Pause" : "Play this pull"}</button>
        <button className={`k-btn ${mode === "job" ? "solid" : ""}`} onClick={job}><Icon on={on && mode === "job"} />{on && mode === "job" ? "Pause" : "The whole job"}</button>
      </div>
      <div className="pu-scrub">
        <div className="pu-flags">{(player.act?.flags ?? []).map((f) => <Flag key={f.say} player={player} f={f} end={end} />)}</div>
        <input ref={range} className="k-range pu-range" type="range" min={0} max={1000} step={1} defaultValue={0} aria-label="Moment of the pull" onChange={(e) => { player.pause(); player.seek((Number(e.target.value) / 1000) * (player.act?.length ?? 0)); }} />
        <output ref={clock} className="k-note k-num" />
      </div>
    </div>
  );
}
