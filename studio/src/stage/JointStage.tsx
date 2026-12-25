/** The model as a React component. Loads the variant's model, wires it to selection and comments, and draws the usual controls.
 *  For anything it does not cover, take the JointScene from `onReady` and drive it directly. */
import { useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";
import type { DesignPoint, Kinematics, Layout, Part, Thread } from "../data/types";
import { fileUrl, hasFile, useArtifact, useDesign, useStore, useThreads } from "../data/store";
import { num, withUnit } from "../data/format";
import { hoverEntity, select, useEntity, useHovered, useKnockOn, useSelected } from "../pair/entity";
import { whenStill } from "../skins/engine/stillness";
import { calm as lookCalm, inkOf, useLook } from "../skins/look";
import { isRig, KIND, layersNamed } from "../data/layers";
import { JointScene, type Pick } from "./JointScene";
import type { Tint } from "./materials";
import { readKinematics } from "./kinematics";
import { Drive } from "./drive";
import "./stage.css";

export interface ExtraModel {
  /** artefact name, e.g. "wires.glb" */
  file: string;
  /** move with this part when the joint comes apart */
  follow?: string;
}
export type StageControl = "explode" | "section" | "xray" | "spin" | "zoom";
export interface JointStageProps {
  /** another variant than the one on screen */
  variant?: string;
  /** more GLB files next to assembly.glb; missing ones are skipped. Default: the carrier's wires */
  extra?: ExtraModel[];
  /** starting values; the built-in controls change them from there. "auto" pulls the joint apart as far as looks good */
  explode?: number | "auto"; section?: number | null; xray?: boolean; spinning?: boolean;
  /** start assembled and come apart once, when the model has loaded */
  intro?: boolean;
  /** controls to show; [] hides the strip. "spin" turns the gears of a joint, and gives every driver of an open design its slider */
  controls?: StageControl[];
  /** only these ids stay solid, the rest becomes an outline */
  focus?: string[] | null;
  /** also show the bench rig (test arm, cradle, payload cup) when the model has it */
  rig?: boolean;
  /** draw the arm and payload from the requirements */
  load?: boolean;
  /** let the plain wheel zoom: only when the stage fills the view */
  wheel?: boolean;
  /** free space at top and bottom as a share of the height, then how far to push the joint to the right as a share of the width; by default the controls get theirs */
  padding?: [number, number] | [number, number, number];
  onReady?: (s: JointScene) => void | (() => void);
  /** the same, but once the model is in the scene: for close-ups and for anything that measures parts. Keep it in useCallback */
  onLoaded?: (s: JointScene) => void | (() => void);
  onPick?: (p: Pick | null) => void;
  className?: string; style?: CSSProperties; label?: string;
  /** lay the parts on scissor-cut paper with a hard shadow. For a stage that sits on the ground, not on a sheet */
  cut?: boolean;
  /** the way the overview shows it: one crooked slice per layer, the failing layer lit */
  hero?: boolean;
  /** in one piece until somebody taps it, then as far apart as `explode` says; a button does the same both ways */
  whole?: boolean;
  /** parts that glow through the model while it is in one piece, with their strength from 0 to 1 */
  glow?: Map<string, number>;
  /** tells the page whether the model is in one piece or apart */
  onApart?: (apart: boolean) => void;
  /** parts that have something to say, on top of selection and hover. Default: parts of failing checks */
  tones?: (id: string) => Tint;
  /** drawn over the canvas */
  children?: ReactNode;
}
const WIRES: ExtraModel[] = [{ file: "wires.glb", follow: "part:carrier" }];
const ALL: StageControl[] = ["explode", "section", "xray", "spin", "zoom"];
const NOTHING: Part[] = [];
/** a whole model stays on one sheet of paper until its parts have come this far apart; before that, slices would cover each other wrongly */
const CUT_FROM = 0.3;
const dropped = new WeakSet<JointScene>(), turned = new WeakSet<JointScene>();
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

export function JointStage(p: JointStageProps) {
  const { variant, extra = WIRES, controls = ALL, focus = null, load, rig, wheel, padding, onReady, onPick, className = "", style, label = `The ${KIND.noun} in 3D`, children, cut, hero, tones, whole, glow, onApart } = p;
  const here = useDesign();
  const v = variant ?? here.variantId;
  const manifest = useStore((s) => s.manifests[`${here.design}/${v}`]);
  const has = hasFile(manifest, "assembly.glb");
  const asm = useArtifact<{ parts: Part[] }>("assembly.json", variant), layout = useArtifact<Layout>("layout.json", variant);
  const mech = useArtifact<{ kinematics?: Kinematics }>("mechanics.json", variant), size = useArtifact<DesignPoint>("sizing.json", variant);
  const box = useRef<HTMLDivElement>(null), holder = useRef<HTMLDivElement>(null);
  const [stage, setStage] = useState<JointScene | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "none" | string>("loading");
  const [explode, setExplode] = useState(typeof p.explode === "number" && !whole ? p.explode : 0), [section, setSection] = useState<number | null>(p.section ?? null), [xray, setXray] = useState(!!p.xray), [spin, setSpin] = useState(!!p.spinning);
  const wish = useRef(explode), opened = useRef(false), [loads, setLoads] = useState(0);
  wish.current = explode;
  useEffect(() => { if (typeof p.explode === "number" && !whole) setExplode(p.explode); }, [p.explode]);
  useEffect(() => { if (p.section !== undefined) setSection(p.section); }, [p.section]);
  useEffect(() => { if (p.xray != null) setXray(p.xray); }, [p.xray]);
  useEffect(() => { if (p.spinning != null) setSpin(p.spinning); }, [p.spinning]);

  // one WebGL context per mounted stage
  useEffect(() => {
    let stop = () => {};
    const off = whenStill(() => { stop = start(); });
    return () => { off(); stop(); };
  }, []);
  const start = () => {
    // the page may have been left while this waited for its turn
    if (!holder.current || !box.current) return () => {};
    // the scene brings its canvas along, not React: it is handed on from page to page with all the graphics chip knows
    let s: JointScene;
    try { s = new JointScene(); } catch { setState("This browser could not start 3D graphics. Everything else still works."); return () => {}; }
    holder.current.append(s.canvas); setStage(s);
    const ro = new ResizeObserver(() => { const b = box.current; if (b) s.resize(b.clientWidth, b.clientHeight); });
    ro.observe(box.current);
    s.resize(box.current.clientWidth, box.current.clientHeight);
    return () => { ro.disconnect(); s.dispose(); setStage(null); };
  };
  const look = useLook(), lie = look.skin.hero;
  useEffect(() => { stage?.setLook(inkOf(look), look.theme, look.quiet); }, [stage, look.skin, look.theme, look.quiet]);
  // cutting it open or looking through needs the joint in one piece
  // the parts of an open design leave in any direction, so there are no slices to cut: each heap of parts lies on paper of its own
  const sliced = !!hero && section == null && !xray && KIND.id !== "open";
  useEffect(() => { if (hero) stage?.cropArm(true); }, [stage, hero]);
  useEffect(() => { stage?.setSlices(sliced ? { crooked: look.quiet ? 0 : lie.crooked, gap: lie.gap, from: whole ? CUT_FROM : 0 } : null); stage?.setCut(!!cut || !!hero); }, [stage, sliced, hero, cut, lie, look.quiet, whole]);
  useEffect(() => { if (!stage || !onReady) return; const off = onReady(stage); return typeof off === "function" ? off : undefined; }, [stage]);

  const free = manifest?.kind === "open", parts = free ? manifest.parts : asm.data?.parts ?? NOTHING;
  const settled = !asm.loading && !layout.loading;
  useEffect(() => {
    if (!stage || !manifest || !settled) return;
    if (!has) { setState("none"); return; }
    let gone = false;
    setState((s) => (s === "ready" ? s : "loading"));
    const url = fileUrl(manifest, "assembly.glb");
    stage.setExplode(p.intro && !calm() ? 0 : explode, true);
    stage.setModel(url, parts, layout.data, { name: "assembly", rig, free }).then(async () => {
      for (const x of extra) if (!gone && hasFile(manifest, x.file)) await stage.setModel(fileUrl(manifest, x.file), parts, layout.data, { follow: x.follow, name: x.file }).catch(() => {});
      if (gone) return;
      // the person may have moved the slider while the model was loading: read it now, not when the load began
      const want = p.explode === "auto" && !whole && !opened.current ? stage.autoExplode() : wish.current;
      opened.current = true;
      setExplode(want); setState("ready"); setLoads((n) => n + 1); stage.setExplode(want, calm());
      // the arm points away from the reader, up behind the joint
      if (hero && !turned.has(stage)) { turned.add(stage); const k = readKinematics(mech.data, size.data, layout.data); stage.setAngles((k?.ratio ?? 1) * 3.42 * (k?.direction ?? 1), 3.42); }

      if (hero && p.intro && !whole && !lookCalm() && !dropped.has(stage)) { dropped.add(stage); stage.land(["cap", "bay", "board", "motor", "reducer", "output", "load"]); }
    }).catch((e) => { if (!gone) setState(`The 3D model could not be read: ${e instanceof Error ? e.message : e}`); });
    return () => { gone = true; };
  }, [stage, manifest, settled, has, rig]);
  // what a design can move: a crank, a motor. The sliders and the clock write into it, React only hears about it now and then
  const drive = useMemo(() => (free && manifest.drivers.length ? new Drive(parts, manifest.drivers) : null), [free, manifest, parts]);
  useEffect(() => {
    if (!stage || !free) return;
    stage.setMotion(drive?.part ?? null);
    // where the moving parts get to, sampled once, so that nothing swings out of the picture
    stage.setSweep(drive ? drive.levers.flatMap((l) => Array.from({ length: 8 }, (_, i) => { const d = new Drive(parts, manifest!.drivers); d.set(l.key, (l.turns * (i + 1)) / 8); return d.part; })) : null);
    return () => { stage.setSweep(null); stage.setMotion(null); };
  }, [stage, drive, free]);
  const kin = useMemo(() => readKinematics(mech.data, size.data, layout.data), [mech.data, size.data, layout.data]);
  useEffect(() => { stage?.setKinematics(kin); }, [stage, kin]);
  useEffect(() => { if (state === "ready") stage?.setExplode(explode, calm()); }, [stage, explode]);
  useEffect(() => { stage?.setSection(section); }, [stage, section]);
  useEffect(() => { stage?.setXray(xray); }, [stage, xray]);
  useEffect(() => { stage?.setFocus(focus); }, [stage, focus?.join("|"), state]);
  useEffect(() => { stage?.enableWheel(!!wheel); }, [stage, wheel]);
  useEffect(() => { if (!stage || !loads || !p.onLoaded) return; const off = p.onLoaded(stage); return typeof off === "function" ? off : undefined; }, [stage, loads, p.onLoaded]);
  const pad0 = padding?.[0] ?? 0.04, pad1 = padding?.[1] ?? (controls.length ? 0.19 : 0.04);
  useEffect(() => { stage?.setPadding(pad0, pad1, padding?.[2]); }, [stage, pad0, pad1, padding?.[2]]);
  const req = manifest?.intent.requirements;
  useEffect(() => { stage?.setLoad(KIND.stage.arm && (load || (hero && state === "ready" && ![...stage.nodes.keys()].some(isRig))) && req ? { length_mm: req.arm_length_m * 1000, payload_kg: req.payload_kg } : null); }, [stage, load, req, state]);
  useEffect(() => {
    if (!stage || !spin || !kin) return;
    // slow enough to follow a tooth with the eye: one output turn in eight seconds
    const speed = ((2 * Math.PI) / 8) * kin.ratio, f = (dt: number) => stage.setAngles(stage.motor + speed * dt);
    stage.onTick.add(f); stage.run(0);
    return () => { stage.onTick.delete(f); };
  }, [stage, spin, kin]);

  const running = useRunning(drive, stage, !!p.spinning), moves = !!drive?.levers.length && controls.includes("spin"), cutTo = free && stage ? stage.reach : KIND.stage.cut;
  // ---- in one piece or apart
  const inOne = !!whole && explode < 0.02, shine = useRef<HTMLDivElement>(null);
  const apart = () => stage && setExplode(typeof p.explode === "number" && p.explode > 0 ? p.explode : stage.autoExplode() || 1);
  const split = whole && stage && state === "ready" ? { say: inOne ? "Take it apart" : "Put it together", go: () => { if (inOne) apart(); else setExplode(0); } } : null;
  useEffect(() => { if (whole && state === "ready") onApart?.(!inOne); }, [whole, inOne, state, onApart]);
  useEffect(() => { if (stage && glow && shine.current) stage.setGlow(glow, [...shine.current.querySelectorAll("canvas")]); }, [stage, glow, state]);

  // ---- selection, hover, knock-on
  const sel = useSelected(), hover = useHovered(), knock = useKnockOn();
  useEffect(() => { if (hero && state === "ready") stage?.setVisible((id) => (sliced ? !/bench_stand|screws_stand/.test(id) : !isRig(id))); }, [stage, hero, sliced, state]);
  const failing = useMemo(() => {
    const ids = new Set<string>(), layers = new Set<string>();
    for (const c of manifest?.checks ?? []) if (c.status === "fail") { for (const e of c.entities) if (/^(part|module|wire):/.test(e)) ids.add(e); for (const l of layersNamed(c)) layers.add(l); }
    return { ids, layers };
  }, [manifest]);
  // a robot has something failing in nearly every layer: whole layers in red would say nothing
  const wholeLayer = !!hero && !whole && lie.lit === "layer";
  useEffect(() => {
    if (!stage) return;
    // pointing at a slab lights its slice, pointing at a part lights the part
    if (hero && !free) stage.pull(hover?.startsWith("layer:") ? (hover.slice(6) as never) : null);
    // on a layer's own page the slab that opened it is still under the pointer: there it lights nothing
    const over = hero && hover?.startsWith("layer:") ? new Set(stage.partsIn(hover.slice(6) as never)) : null;
    stage.setTint((id) => {
      if (id === sel) return "selected";
      // what fails stays red whatever points at it: the pointer already has its own sign, the drawer that slides out and the name beside the hand
      const t = tones?.(id) ?? (glow ? (!inOne && glow.has(id) ? "fail" : null) : failing.ids.has(id) || (wholeLayer && failing.layers.has(stage.nodes.get(id)?.slice ?? "")) ? "fail" : null);
      if (t === "fail") return t;
      if (id === hover || over?.has(id)) return "hover";
      if (knock.has(id)) return "affected";
      return t || "none";
    });
  }, [stage, sel, hover, knock, state, failing, wholeLayer, tones, glow, inOne]);
  // somebody talks about a part that sits inside: show it, and say that it is inside
  const inside = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    if (!stage || state !== "ready") return;
    stage.setPeek(sel && stage.nodes.has(sel) ? sel : null);
    const f = () => { const el = inside.current, b = stage.peeked; if (!el) return; el.hidden = !b; if (b) el.style.transform = `translate(${Math.round(Math.max(4, Math.min(stage.canvas.clientWidth - 150, (b.x0 + b.x1) / 2 - 60)))}px, ${Math.round(Math.min(stage.canvas.clientHeight - 34, b.y1 + 12))}px)`; };
    stage.onDraw.add(f); f();
    return () => { stage.onDraw.delete(f); };
  }, [stage, sel, state]);
  const down = useRef<[number, number] | null>(null), wait = useRef(0);
  const [tip, setTip] = useState<{ id: string; x: number; y: number } | null>(null);
  const at = (e: { clientX: number; clientY: number }) => { const r = holder.current!.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top] as const; };

  return (
    <div className={`stage ${className}`} style={style} ref={box} role="group" aria-label={label}>
      <div className="stage-cv" ref={holder} role="img" aria-label={`${label}. Drag to turn it, click ${inOne ? "it to take it apart" : "a part to talk about it"}.`}
        onPointerDown={(e) => { down.current = [e.clientX, e.clientY]; }}
        onPointerMove={(e) => {
          if (e.pointerType === "touch" || e.buttons || !stage) { setTip(null); return; }
          const now = performance.now(); if (now - wait.current < 40) return; wait.current = now;
          const [x, y] = at(e), h = stage.pick(x, y);
          setTip(h && !inOne ? { id: h.id, x, y } : null); hoverEntity(inOne ? null : h?.id ?? null);
        }}
        onPointerLeave={() => { setTip(null); hoverEntity(null); }}
        onPointerUp={(e) => {
          const d = down.current; down.current = null;
          if (!d || !stage || Math.hypot(e.clientX - d[0], e.clientY - d[1]) > 5) return;
          const h = stage.pick(...at(e));
          onPick?.(h);
          if (h && inOne) apart(); else if (h) select(h.id, { point: h.point });
        }} />
      {glow && <div className="stage-glow" ref={shine} aria-hidden="true"><canvas /><canvas /></div>}
      {stage && state === "ready" && <StagePins stage={stage} />}
      <span className="stage-inside" ref={inside} hidden>Sits inside, shown on top</span>
      {tip && !down.current && <PartTip {...tip} />}
      {children}
      {moves && state === "ready" && <PlayRow drive={drive!} {...running} />}
      {split && <button className="stage-apart" onClick={split.go}>{split.say}</button>}
      {state !== "ready" && <div className="stage-say" role="status">{state === "loading" ? `Loading the ${KIND.noun}…` : state === "none" ? "The 3D model has not been built for this variant yet." : state}</div>}
      {controls.length > 0 && stage && state === "ready" && (
        <div className="stage-ctl" data-moves={moves || undefined}>
          {controls.includes("explode") && <label className="ctl-wide ctl-pull"><span>Pull apart</span><Slider value={explode} min={0} max={1} step={0.01} onChange={setExplode} label="Pull apart" /></label>}
          <div className="ctl-row">
            {split && <button className="ctl-split" onClick={split.go}>{split.say}</button>}
            {controls.includes("section") && <button aria-pressed={section != null} onClick={() => setSection(section == null ? 0 : null)}>Cut open</button>}
            {controls.includes("xray") && (!free || stage.shells.size > 0) && <button aria-pressed={xray} onClick={() => setXray(!xray)}>See through</button>}
            {controls.includes("spin") && kin && <button aria-pressed={spin} onClick={() => setSpin(!spin)}>{spin ? "Stop gears" : "Turn gears"}</button>}
            {controls.includes("zoom") && <span className="ctl-zoom"><button aria-label="Closer" onClick={() => stage.zoomBy(1.25)}>+</button><button aria-label="Further away" onClick={() => stage.zoomBy(0.8)}>−</button><button onClick={() => stage.resetView()}>Reset</button></span>}
          </div>
          {section != null && <label className="ctl-wide"><span>Cut at</span><Slider value={section} min={-cutTo} max={cutTo} step={free ? cutTo / 50 : 0.5} onChange={setSection} label={`Where to cut, mm from the ${free ? "middle" : "axis"}`} /><output>{section > 0 ? "+" : section < 0 ? "−" : ""}{free ? num(Math.abs(section)) : Math.abs(section)} mm</output></label>}
          {moves && <Levers drive={drive!} stage={stage} {...running} />}
        </div>
      )}
    </div>
  );
}
export function Slider({ value, min, max, step, onChange, label }: { value: number; min: number; max: number; step: number; onChange: (v: number) => void; label: string }) {
  return <input className="k-range" type="range" aria-label={label} min={min} max={max} step={step} value={value} style={{ ["--v" as string]: `${((value - min) / (max - min)) * 100}%` }} onChange={(e) => onChange(Number(e.target.value))} />;
}

/** Which drivers run, and the clock behind them. It lives in the stage, so that the strip, and the buttons a small screen has instead of it, show the same. */
interface Running { on: string[]; run: (key: string, yes: boolean) => void }
function useRunning(drive: Drive | null, stage: JointScene | null, auto: boolean): Running {
  const [on, setOn] = useState<string[]>([]);
  useEffect(() => { setOn(auto && drive?.levers.length ? [drive.levers[0].key] : []); }, [drive, auto]);
  useEffect(() => {
    if (!on.length || !drive || !stage) return;
    const way: Record<string, number> = {};
    const f = (dt: number) => {
      for (const l of drive.levers) if (on.includes(l.key)) {
        way[l.key] ??= 1;
        let at = drive.at[l.key] + (way[l.key] * dt * l.shown) / 60;
        // a movement that does not come back by itself goes there and back
        if (!l.round) { if (at >= l.turns) { at = l.turns; way[l.key] = -1; } else if (at <= 0) { at = 0; way[l.key] = 1; } }
        drive.set(l.key, at);
      }
      stage.moved();
    };
    stage.onTick.add(f); stage.run(0);
    return () => { stage.onTick.delete(f); };
  }, [on, drive, stage]);
  return { on, run: (k, yes) => setOn((x) => (yes ? [...new Set([...x, k])] : x.filter((y) => y !== k))) };
}
const PlayIcon = ({ on }: { on: boolean }) => <svg viewBox="0 0 12 12" width="12" height="12" aria-hidden="true" fill="currentColor">{on ? <path d="M1 1h4v10H1zM7 1h4v10H7z" /> : <path d="M2 0 12 6 2 12z" />}</svg>;
/** A play button for each thing that moves, for a screen that has no room for the strip of controls. */
const PlayRow = ({ drive, on, run }: { drive: Drive } & Running) => <div className="stage-moves" role="group" aria-label="What to move">{drive.levers.slice(0, 4).map((l) => <button key={l.key} aria-pressed={on.includes(l.key)} aria-label={`${on.includes(l.key) ? "Stop" : "Run"}: ${l.title}`} onClick={() => run(l.key, !on.includes(l.key))}><PlayIcon on={on.includes(l.key)} /><span>{l.title}</span></button>)}</div>;
/** What a design can move. One driver has its name on the play button; of several, one is on the slider and the others wait as chips, still running if they were started. */
function Levers({ drive, stage, on, run }: { drive: Drive; stage: JointScene } & Running) {
  const L = drive.levers, [at, setAt] = useState(L[0].key), l = L.find((x) => x.key === at) ?? L[0], going = on.includes(l.key), slider = useRef<HTMLInputElement>(null), out = useRef<HTMLOutputElement>(null);
  // the clock runs in the scene; the slider is moved by hand, not by React
  useEffect(() => {
    const show = () => {
      const x = drive.at[l.key], v = l.round ? ((x % l.turns) + l.turns) % l.turns : x;
      if (slider.current) { slider.current.value = String(v); slider.current.style.setProperty("--v", `${(v / l.turns) * 100}%`); }
      if (out.current) out.current.textContent = l.turns <= 1 ? `${Math.round(v * 360)}°` : `${v.toFixed(v < 10 ? 1 : 0)} turns`;
    };
    drive.heard.add(show); show();
    return () => { drive.heard.delete(show); };
  }, [l, drive]);
  return (
    <div className="ctl-levers">
      {L.length > 1 && <div className="ctl-row" role="group" aria-label="What to move">{L.map((x) => <button key={x.key} aria-pressed={x === l} data-on={on.includes(x.key) || undefined} onClick={() => setAt(x.key)}>{x.title}</button>)}</div>}
      <div className="ctl-wide ctl-lever" title={l.slowed ? `Shown at ${num(l.shown)} turns a minute so that you can see it. It really makes ${num(Math.abs(l.rpm))}.` : undefined}>
        <button aria-pressed={going} onClick={() => run(l.key, !going)} aria-label={`${going ? "Stop" : "Run"}: ${l.title}`}><PlayIcon on={going} /><span>{L.length === 1 ? l.title : going ? "Stop" : "Run"}</span></button>
        <input ref={slider} className="k-range" type="range" aria-label={l.title} min={0} max={l.turns} step={l.turns / 360} defaultValue={0} onChange={(e) => { run(l.key, false); drive.set(l.key, Number(e.target.value)); stage.moved(); }} />
        <output ref={out} />
      </div>
    </div>
  );
}

function PartTip({ id, x, y }: { id: string; x: number; y: number }) {
  const e = useEntity(id);
  return <div className="stage-tip" style={{ left: x, top: y }}><b>{e.title}</b>{e.entity?.value != null && <span>{withUnit(e.entity.value, e.entity.unit)}</span>}</div>;
}

/** Comment pins that ride on their parts. Positions are written straight to the DOM after each drawn frame. */
function StagePins({ stage }: { stage: JointScene }) {
  const threads = useThreads(), sel = useSelected(), anchor = useStore((s) => s.anchor);
  const pins = useMemo(() => {
    const out: { key: string; id: string; p: [number, number, number]; n?: number; t?: Thread }[] = threads.filter((t) => t.anchor.point && t.status !== "resolved" && stage.nodes.has(t.entity)).map((t) => ({ key: t.id, id: t.entity, p: t.anchor.point!, n: t.messages.length, t }));
    if (sel && anchor.point && stage.nodes.has(sel) && !out.some((o) => o.id === sel && o.p.every((c, i) => c === anchor.point![i]))) out.push({ key: "new", id: sel, p: anchor.point });
    return out;
  }, [threads, sel, anchor, stage]);
  const refs = useRef(new Map<string, HTMLButtonElement>());
  useEffect(() => {
    let n = 0;
    const place = () => {
      const check = n++ % 6 === 0;
      for (const q of pins) {
        const el = refs.current.get(q.key); if (!el) continue;
        const { x, y } = stage.project(q.p, q.id);
        el.style.transform = `translate(${x}px, ${y}px) translate(-50%, calc(-100% - 7px))`;
        if (check) el.dataset.hidden = String(stage.hidden(q.p, q.id));
      }
    };
    stage.onDraw.add(place); place();
    return () => { stage.onDraw.delete(place); };
  }, [stage, pins]);
  return <>{pins.map((q) => <button key={q.key} ref={(el) => { if (el) refs.current.set(q.key, el); else refs.current.delete(q.key); }} className={`pin pin3 ${q.t ? "" : "live"}`} onClick={() => select(q.id, { point: q.p })} aria-label={q.t ? `Comment on ${q.id}` : "New comment here"}>{q.n ?? "+"}</button>)}</>;
}
