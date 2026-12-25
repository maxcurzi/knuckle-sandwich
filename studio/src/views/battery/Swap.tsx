/** The battery is a drawer in the robot's nose. Press the button and the real model does the swap, step by step. */
import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { calm, EntityLink, hasFile, JointStage, Motion, Plate, useArtifact, useDesign, type JointScene, type MotionFile, type Shopping, type StageControl } from "../../kit";

/** say: the whole step, in the list; now: the same in a few words, under the picture. out: how far the drawer stands out at the end of the step, as a share of its
 *  way. at: the thing to use, the place on that part as shares of its box, and where its name stands, in px from there */
interface Step { say: string; now: string; out: number; at: { part: string; name: string; on: [number, number, number]; to: [number, number] } }
const STOP: Step["at"] = { part: "part:stop", name: "red button", on: [0.5, 0.5, 1], to: [16, -26] };
const STEPS: Step[] = [
  { say: "Stand the robot right in front of its dock. Push the red button in: the motors have no power now.", now: "Push the red button in", out: 0, at: STOP },
  { say: "Pull the red tongue. The battery slides out of the nose, no tools needed.", now: "Pull the red tongue", out: 1, at: { part: "part:tongue", name: "red tongue", on: [0.5, 0, 0.5], to: [-34, 40] } },
  { say: "Push the next battery in until the two spring catches hold it.", now: "Push the next battery in", out: 0, at: { part: "part:battery_case", name: "next battery", on: [0.12, 0, 0.3], to: [-34, 40] } },
  { say: "Push the robot back onto the dock. Let the red button out again.", now: "Robot onto the dock, red button out", out: 0, at: STOP },
  { say: "Press the green button. It goes on where it stopped only if its list of lanes and weeds was saved before the swap.", now: "Press the green button", out: 0, at: { part: "part:start", name: "green button", on: [0.5, 0.5, 1], to: [14, -30] } }];
const ZOOM: StageControl[] = ["zoom"];
// the battery keeps what the studio gives it, so it stays red while one of its checks fails; what fails elsewhere in the robot is not the matter here
const tones = (id: string) => (id === "part:battery" ? undefined : "none") as "none";
/** ms: how long the drawer glides, and how long a step stays when it plays */
const GLIDE = 1100, HOLD = 2400;
const ease = (t: number) => t * t * (3 - 2 * t);

export const Swap = memo(function Swap() {
  const { manifest } = useDesign(), { data: file } = useArtifact<MotionFile>("motion.json"), M = useMemo(() => file && new Motion(file), [file]);
  const [stage, setStage] = useState<JointScene | null>(null), [step, setStep] = useState(-1), [playing, setPlaying] = useState(false);
  const out = useRef(0), way = M?.joints.get("swap")?.limits?.[1] ?? 0;
  const put = useCallback((f: number) => { if (!stage || !M) return; out.current = f; M.set({ swap: f * way }); stage.moved(); }, [stage, M, way]);
  useEffect(() => { if (!stage || !M) return; M.set({ swap: out.current * way }); stage.setMotion(M.part); return () => stage.setMotion(null); }, [stage, M, way]);
  // glide to where the step wants the drawer and stop drawing; when it plays, the next step follows after a while
  useEffect(() => {
    if (!stage || !M || step < 0) return;
    const q = STEPS[step], from = out.current, t0 = performance.now();
    const next = playing ? setTimeout(() => (step + 1 < STEPS.length ? setStep(step + 1) : setPlaying(false)), HOLD) : 0;
    const glide = () => { const x = Math.min(1, (performance.now() - t0) / GLIDE); put(from + (q.out - from) * ease(x)); if (x >= 1) stage.onTick.delete(glide); };
    if (calm()) put(q.out); else if (from !== q.out) { stage.onTick.add(glide); stage.run(0); }
    return () => { clearTimeout(next); stage.onTick.delete(glide); };
  }, [stage, M, step, playing, put]);
  const near = useCallback((s: JointScene) => { s.closeUp([0, -92, 130], 178, [0.62, -1, 0.5]); }, []);
  // the name of the thing to use rides along with it, on a short line
  const tag = useRef<HTMLSpanElement>(null), line = useRef<SVGPathElement>(null);
  useEffect(() => {
    const at = STEPS[step]?.at; if (!stage || !at) return;
    const place = () => {
      const el = tag.current, box = stage.nodes.get(at.part)?.box; if (!el || !box) return;
      const [x, y, z] = at.on, p = stage.project([box.min.x + (box.max.x - box.min.x) * x, box.min.y + (box.max.y - box.min.y) * y, box.min.z + (box.max.z - box.min.z) * z], at.part);
      const wide = el.offsetWidth, tall = el.offsetHeight, x1 = p.x + at.to[0], y1 = Math.max(tall / 2 + 4, p.y + at.to[1]), left = Math.max(4, Math.min(stage.canvas.clientWidth - wide - 4, at.to[0] < 0 ? x1 - wide : x1));
      el.style.transform = `translate(${Math.round(left)}px, ${Math.round(y1 - tall / 2)}px)`; el.style.visibility = "visible";
      line.current?.setAttribute("d", `M${p.x.toFixed(1)} ${p.y.toFixed(1)}L${x1.toFixed(1)} ${y1.toFixed(1)}`);
    };
    stage.onDraw.add(place); place();
    return () => { stage.onDraw.delete(place); };
  }, [stage, step]);
  const { data: shop } = useArtifact<Shopping>(hasFile(manifest, "shopping.json") ? "shopping.json" : "robot.json"), unpriced = !!shop?.not_priced?.includes("charger");
  return (
    <section className="k-section"><header><h2 className="k-h2">Swapping the battery</h2><span className="k-note">Or let it charge on the dock by itself</span></header>
      <div className="bt-swap">
        <div className="bt-show">
          <div className="bt-stage"><JointStage controls={ZOOM} padding={[0.03, 0.13]} onReady={(s) => { setStage(s); return () => setStage(null); }} onLoaded={near} tones={tones} label="The robot with its battery drawer in the nose">
            {step >= 0 && <><svg className="bt-lead" aria-hidden="true"><path ref={line} /></svg><span className="bt-tag" ref={tag}>{STEPS[step].at.name}</span></>}
          </JointStage></div>
          <p className="bt-step" role="status">{step < 0 ? <span>{STEPS.length} steps, no tools. Watch them all, or tap one.</span> : <><b>{step + 1} of {STEPS.length}</b><span>{STEPS[step].now}</span></>}</p>
        </div>
        <div className="bt-steps">
          <button className="k-btn solid" disabled={!stage || !M} onClick={() => { if (playing) { setPlaying(false); return; } setStep(-1); setPlaying(true); requestAnimationFrame(() => setStep(0)); }}>{playing ? "Stop" : "Swap the battery"}</button>
          <ol>{STEPS.map((q, i) => <li key={i}><button aria-pressed={step === i} onClick={() => { setPlaying(false); setStep(i); }}><b>{i + 1}</b><span>{q.say}</span></button></li>)}</ol>
          <p className="k-note">Do this at the dock. Without power the robot forgets which way it faces, and the dock is the only place it can start from.</p>
        </div>
      </div>
      <div className="bt-charge">
        <div><h3 className="k-h3">Charging on the dock</h3><p>The robot drives home by itself before the battery is empty. On the dock two sprung contacts touch the <EntityLink id="part:bands_1">metal strips</EntityLink> on the battery. If the battery voltage does not rise, it backs out and tries again a few times, then calls for help.</p></div>
        <div><h3 className="k-h3">Charging on its own</h3><p>A battery on the shelf charges through the same two strips. With a second one the robot does not have to wait. {unpriced ? "The charger is not in the price list yet, and this page has no figure for how long a charge takes." : "This page has no figure for how long a charge takes."}</p></div>
        <Plate role="note" seed="battery fire" as="aside"><h3 className="k-h3">Take care</h3><p>These are three lithium cells, and they can burn. Have the pack welded by a battery shop, and charge it where a fire could not spread.</p></Plate>
      </div>
    </section>
  );
});
