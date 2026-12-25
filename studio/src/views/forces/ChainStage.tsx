/** The robot as a drawing you can see through, with the nine links solid and toned by how full they are. The lines show how the force runs from part to part;
 *  the moves are the robot's own, one weed long: screw in, pull out, wind off. React only says what to look at; every frame is written straight to the scene and the SVG. */
import { useCallback, useEffect, useImperativeHandle, useMemo, useRef, useState, type ReactNode, type Ref } from "react";
import { Box3, Vector3 } from "three";
import { calm, JointStage, Motion, readToken, screwed, seriesColor, StatusMark, useArtifact, useLookKey, useSelected, type JointScene, type MotionFile, type RobotData, type Status, type Values } from "../../kit";
import { BufferAttribute, BufferGeometry, LineBasicMaterial, LineSegments } from "three";
import { CHAIN, WAYS, type Link, type LinkId, type Way3 } from "./chain";

type P3 = [number, number, number];
/** a point that rides on a part: the part, and the point in the model as drawn */
interface Rider { id: string; at: P3 }
interface Shot { rider: Rider | null; at: P3; radius: number; from: P3 }
export interface StageHandle { /** lets this part of a pull run for as long as it is called, and a moment longer */ play: (w: Way3) => void }

const REF = 40, SOLID = [...CHAIN, "part:screws_1", "part:screws_2", "part:nuts_1", "part:nuts_2", "part:screw_motor"];
/** What is drawn around them as an outline. Boards, battery and the rest would only be lines on lines */
const AROUND = /^part:(shell|bumper|tyres|rims|foot$|side_|mast_top|cradle$|cap$|shoe|guide_[rl]$|guide_pins|upper_race|lift_motors|motor_gears|screw_gears|fins|thrust|top_bearings|face$|pupils)/;
const NEAR = /^part:(cradle$|cap$|shoe|foot$|mast_top|side_|motor_gear$)/;
const WHOLE: Shot = { rider: null, at: [0, 0, 70], radius: 124, from: [0.62, -1, 0.36] };
/** Winding off happens at the top of the tower: the camera looks higher there, so that the screw stands clear of the name in the corner */
const RAISED: Shot = { ...WHOLE, at: [0, 0, 112] }, wholeOf = (w: Way3) => (w === "push" ? RAISED : WHOLE);
/** from where each link is seen best, and how close */
const EYE: Record<LinkId, { from: P3; r: number }> = {
  gear: { from: [-0.35, -1, 1.15], r: 34 }, leaf: { from: [1, 0.1, 0.75], r: 34 }, shaft: { from: [0.7, -1, 0.3], r: 34 }, hole: { from: [0.25, -1, 0.05], r: 25 }, bolt: { from: [0.25, -1, 0.05], r: 40 },
  sleeve: { from: [-0.5, -1, 1.1], r: 24 }, pin: { from: [0.8, -1, 0.5], r: 34 }, rod: { from: [0.9, -1, 0.55], r: 30 }, bearing: { from: [0.8, -1, 0.35], r: 30 },
};
/** links on one side of something that turns: seen from the side they are on (first number) and from above or below (second) */
const FACE: Partial<Record<LinkId, [number, number]>> = { hole: [1, 0.12], bolt: [1, 0.1], leaf: [0.75, 1] };
const near360 = (to: number, from: number) => to + Math.round((from - to) / 360) * 360, mix = (a: number, b: number, t: number) => a + (b - a) * t, soft = (t: number) => t * t * (3 - 2 * t);

export function ChainStage({ D, link, way, tones, tag, onPick, onWhole, children, ref }: { D: RobotData; link: Link | undefined; way: Way3; tones: (id: string) => "fail" | "warn" | "pass" | "none"; tag: { link: LinkId; text: string; status: Status }; onPick: (part: string) => void; onWhole: () => void; children?: ReactNode; ref: Ref<StageHandle> }) {
  const { data: file } = useArtifact<MotionFile>("motion.json"), M = useMemo(() => (file ? new Motion(file) : null), [file]);
  const [scene, setScene] = useState<JointScene | null>(null), look = useLookKey();
  const svg = useRef<SVGSVGElement>(null), flag = useRef<HTMLDivElement>(null), box = useRef<HTMLDivElement>(null);
  const loaded = useCallback((s: JointScene) => { setScene(s); return () => setScene(null); }, []);
  const rig = useMemo(() => (scene && M ? build(scene, M, D) : null), [scene, M, D]);

  // ---- what moves, and for how long. One object for the life of the stage: frames read it, React only nudges it
  const live = useRef({ until: 0, way: "twist" as Way3, depth: REF, up: 0, off: 0, glide: null as null | { t: number; from: Values; to: Values }, shot: WHOLE, shotFrom: WHOLE, fly: 1, free: false, running: false });
  const play = useCallback((w: Way3, seconds = 1.6) => {
    if (!rig || !M) return;
    const q = live.current, now = performance.now(), start = () => {
      const from = { ...pose(M, q) };
      if (w === "twist") Object.assign(q, { depth: 6, up: 0, off: 0 }); else if (w === "pull") Object.assign(q, { depth: rig.deep, up: 0, off: 0 }); else Object.assign(q, { depth: rig.deep, up: rig.top + rig.deep, off: 0 });
      const to = pose(M, q);
      q.glide = { t: 0, from: { ...from, spin: near360(from.spin, to.spin) }, to };
    };
    // carry on where it stands when that makes sense, otherwise glide to where this step begins
    const going = w === "twist" ? q.up === 0 && q.depth < rig.deep - 1 : w === "pull" ? q.off === 0 && q.depth > 25 && q.up < rig.top + q.depth - 1 : q.up > rig.top && q.off < 1;
    if (calm()) { Object.assign(q, w === "twist" ? { depth: REF, up: 0, off: 0 } : w === "pull" ? { depth: rig.deep, up: 45, off: 0 } : { depth: rig.deep, up: rig.top + rig.deep, off: 0.5 }); M.set(pose(M, q)); q.way = w; rig.wake(); scene?.moved(); return; }
    if (q.way !== w || !going) start();
    q.way = w; q.until = now + seconds * 1000; rig.wake();
  }, [rig, M, scene]);
  useImperativeHandle(ref, () => ({ play }), [play]);

  useEffect(() => {
    if (!scene || !M || !rig) return;
    const q = live.current; let seen = true;
    const look = new IntersectionObserver(([e]) => { seen = e.isIntersecting; if (seen) rig.wake(); else stop(); }); look.observe(box.current!);
    // dark plastic prints as solid toner and would swallow its tone: a little light of its own lets the colour through
    for (const id of CHAIN) { const m = scene.nodes.get(id)?.mesh.material; if (m?.userData.stuff === "output") m.emissive.setScalar(0.16); }
    const aim = (k: Shot): P3 => (k.rider ? M.carry(k.rider.id, k.rider.at) : k.at);
    const camera = () => {
      const a = q.shotFrom, b = q.shot, t = soft(q.fly), p = aim(a), r = aim(b), at = p.map((v, i) => mix(v, r[i], t)) as P3, radius = mix(a.radius, b.radius, t);
      if (q.fly < 1) scene.closeUp(at, radius, a.from.map((v, i) => mix(v, b.from[i], t)) as P3); else if (!q.free && b.rider) scene.closeUp(at, radius);
    };
    const tick = (dt: number) => {
      const now = performance.now(); let moves = false;
      if (q.glide) { q.glide.t = Math.min(1, q.glide.t + dt / 0.55); const { t, from, to } = q.glide, v: Values = {}; for (const k in to) v[k] = mix(from[k] ?? to[k], to[k], soft(t)); M.set(v); if (t >= 1) q.glide = null; moves = true; }
      else if (now < q.until) {
        // slower than the real thing where the eye has to follow, faster where the way is long
        if (q.way === "twist") { q.depth = Math.min(rig.deep, q.depth + 9 * dt); if (q.depth >= rig.deep) q.until = 0; }
        else if (q.way === "pull") { q.up = Math.min(rig.top + q.depth, q.up + 34 * dt); if (q.up >= rig.top + q.depth) q.until = 0; }
        else { q.off = Math.min(1, q.off + dt / 5); if (q.off >= 1) q.until = 0; }
        M.set(pose(M, q)); moves = true;
      }
      if (q.fly < 1) { q.fly = Math.min(1, q.fly + dt / 0.75); camera(); } else if (moves) camera();
      if (moves) scene.moved();
      if (box.current) box.current.dataset.moving = String(moves);
      if (!moves && q.fly >= 1) stop();
    };
    const stop = () => { scene.onTick.delete(tick); q.running = false; };
    rig.wake = () => { if (q.running || !seen) return; q.running = true; scene.onTick.add(tick); scene.run(0); };
    rig.show = (k: Shot) => {
      const d = scene.camera.position.clone().sub(scene.controls.target).normalize();
      box.current!.dataset.free = "false"; q.shotFrom = { ...q.shot, from: d.toArray() as P3 }; q.shot = k; q.free = false; q.fly = calm() ? 1 : 0;
      if (calm()) scene.closeUp(aim(k), k.radius, k.from); else rig.wake();
    };
    /** where to stand for a link: some have to be looked for, because they turn with the screw */
    rig.stand = (l: Link): P3 => {
      const f = FACE[l.id], p = rig.links[l.id]; if (!f) return EYE[l.id].from;
      M.set(pose(M, l.way === "push" ? { depth: rig.deep, up: rig.top + rig.deep, off: 0 } : { depth: rig.deep, up: 0, off: 0 }));
      const a = new Vector3(...M.carry("part:cradle", rig.axis[0].at)), u = new Vector3(...M.carry("part:cradle", rig.axis[1].at)).sub(a).normalize(), out = new Vector3(...M.carry(p.id, p.at)).sub(a);
      out.addScaledVector(u, -out.dot(u)).normalize(); M.set(pose(M, q));
      return out.multiplyScalar(f[0]).addScaledVector(u, f[1]).toArray() as P3;
    };
    // whoever turns or pinches the picture has the camera; it is taken back only by the next choice
    const mine = () => { q.free = true; q.fly = 1; box.current!.dataset.free = "true"; }; scene.controls.addEventListener("start", mine);
    M.set(pose(M, q)); scene.setMotion(M.part); scene.extras.add(rig.turf);
    scene.closeUp(WHOLE.at, WHOLE.radius, WHOLE.from);
    return () => { look.disconnect(); stop(); scene.controls.removeEventListener("start", mine); scene.extras.remove(rig.turf); scene.setMotion(null); };
  }, [scene, M, rig]);
  useEffect(() => { if (rig) { rig.turf.material.color.setRGB(...(readToken("var(--ink)").map((v) => v / 255) as P3)); scene?.invalidate(); } }, [rig, look, scene]);

  // ---- fly to the link that was chosen, and let it work for a moment
  const first = useRef(true);
  useEffect(() => {
    if (!rig) return;
    if (first.current && !link) { first.current = false; return; }
    first.current = false;
    rig.show(link ? { rider: rig.links[link.id], at: [0, 0, 0], radius: EYE[link.id].r, from: rig.stand(link) } : wholeOf(way));
    if (link) play(link.way, 3.2);
  }, [rig, link?.id]);
  useEffect(() => { const q = live.current; if (rig && !link && !q.free && q.shot !== wholeOf(way)) rig.show(wholeOf(way)); }, [rig, way]);

  // ---- lines of force and the flag, on top of the picture
  useEffect(() => {
    if (!scene || !rig) return;
    const route = rig.routes[way], W = svg.current!;
    const draw = () => {
      W.querySelectorAll<SVGPathElement>("path[data-r]").forEach((el) => {
        const pts = route[Number(el.dataset.r)]; if (!pts) { el.setAttribute("d", ""); return; }
        el.setAttribute("d", pts.map((p, i) => { const s = scene.project(p.at, p.id); return `${i ? "L" : "M"}${s.x.toFixed(1)} ${s.y.toFixed(1)}`; }).join(""));
      });
      const el = flag.current, p = rig.links[tag.link], s = scene.project(p.at, p.id);
      if (!el) return;
      // the name stays in its corner, only the pointer moves
      const line = W.querySelector("line")!, x0 = Math.min(el.offsetLeft + el.offsetWidth - 12, Math.max(el.offsetLeft + 12, s.x)); line.setAttribute("x1", s.x.toFixed(1)); line.setAttribute("y1", s.y.toFixed(1)); line.setAttribute("x2", x0.toFixed(1)); line.setAttribute("y2", String(el.offsetTop + el.offsetHeight));
      const dot = W.querySelector("circle")!; dot.setAttribute("cx", s.x.toFixed(1)); dot.setAttribute("cy", s.y.toFixed(1));
    };
    scene.onDraw.add(draw); scene.invalidate();
    return () => { scene.onDraw.delete(draw); };
  }, [scene, rig, way, tag.link, tag.text]);

  // a part that is chosen anywhere on the page must not be missing in the picture
  const sel = useSelected();
  useEffect(() => { const solid = new Set([...SOLID, ...(link?.with ?? [])]); scene?.setVisible((id) => solid.has(id) || id === sel || (link ? NEAR : AROUND).test(id) || (way === "push" && id === "part:bin")); }, [scene, link, way, sel]);

  const focus = useMemo(() => (link ? [...link.parts, ...link.with] : SOLID), [link]);
  return (
    <div className="fo-stage" ref={box} data-near={link ? true : undefined} style={{ ["--way" as string]: seriesColor(WAYS[way].slot) }}>
      <JointStage explode={0} controls={["zoom"]} focus={focus} tones={tones} onLoaded={loaded} padding={[0.04, 0.04]} label="The robot, with the parts that carry the pull" onPick={(p) => { if (p) onPick(p.id); }}>
        {rig && <>
          <svg className="fo-lines" ref={svg} aria-hidden="true">
            <defs><marker id="fo-tip" viewBox="0 0 10 10" refX="6" refY="5" markerWidth="4" markerHeight="4" orient="auto"><path d="M0 0 10 5 0 10z" /></marker></defs>
            {[0, 1].map((i) => <g key={i}><path data-r={i} className="under" /><path data-r={i} className="way" markerEnd="url(#fo-tip)" /></g>)}
            <line /><circle r="4.5" />
          </svg>
          <button className="fo-whole" data-on={link ? true : undefined} onClick={() => { if (link) onWhole(); else rig.show(wholeOf(way)); }}>Whole robot</button>
          <div className="fo-flag" ref={flag}><StatusMark status={tag.status} bare /><span>{tag.text}</span></div>
        </>}
        {children}
      </JointStage>
    </div>
  );
}

/** joint values for a moment of the pull: screwed `depth` deep, then lifted by `up`, then wound off by a share `off` */
function pose(M: Motion, q: { depth: number; up: number; off: number }): Values {
  const s = screwed(M, q.depth), wound = screwed(M, 0).release, top = M.joints.get("lift")!.limits![1];
  const release = mix(s.release, wound, q.off);
  return { ...s, lift: Math.min(top, s.lift + q.up), release, spin: s.spin - (release - s.release) };
}
/** Everything that has to be measured on the model once: where the links are, where the lines run, how far things go. */
function build(scene: JointScene, M: Motion, D: RobotData) {
  M.set(screwed(M, REF));
  const boxes = new Map<string, Box3>(), v = new Vector3(), axis = M.file.marks;
  /** a part's box as it stands in the pose above; the box in the file belongs to the tipped screw */
  const boxOf = (id: string) => { let b = boxes.get(id); if (b) return b; b = new Box3(); const n = scene.nodes.get(id), p = n?.mesh.geometry.getAttribute("position"), m = M.part(id); if (p) for (let i = 0; i < p.count; i++) { v.fromBufferAttribute(p as BufferAttribute, i); if (m) v.applyMatrix4(m); b.expandByPoint(v); } boxes.set(id, b); return b; };
  const mid = (id: string): P3 => boxOf(id).getCenter(new Vector3()).toArray() as P3;
  const ride = (id: string, at: P3): Rider => { const m = M.part(id); return { id, at: m ? (new Vector3(...at).applyMatrix4(m.clone().invert()).toArray() as P3) : at }; };
  const g = D.params.gears, small = mid("part:motor_gear"), far = Math.hypot(small[0], small[1]), pitch = (g.screw_module * g.screw_large) / 2 / far, mesh: P3 = [small[0] * pitch, small[1] * pitch, small[2]];
  const shaft = boxOf("part:shaft"), bolt: P3 = [0, 0, mix(shaft.min.z, shaft.max.z, 0.17)], race = mid("part:lower_race"), disc = mid("part:disc"), leaf: P3 = [22.7, 12.6, disc[2] + 1];
  // the nut's pocket is the only thing cut that deep at this height: it says which way the bolt runs
  const pocket = new Vector3(), sp = scene.nodes.get("part:shaft")?.mesh.geometry.getAttribute("position"), sm = M.part("part:shaft");
  if (sp) for (let i = 0; i < sp.count; i++) { v.fromBufferAttribute(sp as BufferAttribute, i); if (sm) v.applyMatrix4(sm); const r = Math.hypot(v.x, v.y); if (Math.abs(v.z - bolt[2]) < 3.6 && r > 6.5 && r < 8.2) pocket.add(v); }
  const pr = D.params.shaft.outside_d / 2, pl = Math.hypot(pocket.x, pocket.y) || 1, hole: P3 = pl > 1 ? [(pocket.x / pl) * pr, (pocket.y / pl) * pr, bolt[2]] : [0, -pr, bolt[2]];
  const tip = -REF + 6, x = D.params.lift.screw_x, servo = mid("part:screw_motor"), sleeve = mid("part:sleeve");
  const side = (k: 1 | 2): Rider[] => { const s = k === 1 ? 1 : -1, pin = mid(`part:pivot_pins_${k}`), nut = mid(`part:nuts_${k}`), foot = mid(`part:rod_feet_${k}`);
    return [ride("part:coil", [0, 0, tip]), ride("part:shaft", bolt), ride("part:shaft", race), ride("part:cradle", [s * 21, 0, race[2] - 6]), ride("part:cradle", pin), ride(`part:nuts_${k}`, [s * x, 0, nut[2]]), ride(`part:rod_feet_${k}`, foot), ride("part:foot", [s * x, 0, 1])]; };
  const twist = [ride("part:screw_motor", servo), ride("part:screw_motor", [sleeve[0], sleeve[1], servo[2]]), ride("part:sleeve", sleeve), ride("part:cradle", mesh), ride("part:shaft", [0, 0, small[2]]), ride("part:shaft", bolt), ride("part:coil", [0, 0, tip])];
  const push = [...twist.slice(0, 6), ride("part:coil", [0, 0, disc[2] + 14]), ride("part:disc", disc), ride("part:disc", leaf)];
  const links: Record<LinkId, Rider> = { gear: ride("part:cradle", mesh), leaf: ride("part:disc", leaf), shaft: ride("part:shaft", mid("part:shaft")), hole: ride("part:shaft", hole), bolt: ride("part:shaft", hole), sleeve: ride("part:sleeve", sleeve),
    pin: ride("part:cradle", mid("part:pivot_pins_1")), rod: ride("part:rod_feet_1", mid("part:rod_feet_1")), bearing: ride("part:cradle", [race[0], race[1] - 14, race[2]]) };
  // the turf: two rings and a few strokes, so the eye knows what is under the ground
  const p: number[] = [], ring = (r: number, n: number, on: number) => { for (let i = 0; i < n; i++) { const a = (i / n) * 2 * Math.PI, b = ((i + on) / n) * 2 * Math.PI; p.push(Math.cos(a) * r, Math.sin(a) * r, 0, Math.cos(b) * r, Math.sin(b) * r, 0); } };
  ring(30, 28, 0.55); ring(132, 90, 0.6);
  const turf = new LineSegments(new BufferGeometry().setAttribute("position", new BufferAttribute(new Float32Array(p), 3)), new LineBasicMaterial({ transparent: true, opacity: 0.7 }));
  turf.raycast = () => {};
  return { links, axis: [ride("part:cradle", [0, 0, 0]), ride("part:cradle", [0, 0, 100])], stand: (l: Link): P3 => EYE[l.id].from, routes: { twist: [twist], pull: [side(1), side(2)], push: [push] } as Record<Way3, Rider[][]>, turf, deep: D.params.pull.to as number, top: M.joints.get("lift")!.limits![1] - axis.touch, wake: () => {}, show: (_: Shot) => {} };
}
