/** The same plate in 3D: its parts lie on the bed as they are printed, then rise, turn over and land where they belong in the robot.
 *  Plates that are ticked as printed stay solid, so the robot fills up while the ticks do. */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Box3, BoxGeometry, BufferGeometry, Color, Float32BufferAttribute, LineBasicMaterial, LineSegments, Matrix4, Mesh, MeshBasicMaterial, Quaternion, SRGBColorSpace, Vector3 } from "three";
import { calm, JointStage, readToken, useLookKey, type JointScene, type PartNode, type Plates } from "../../kit";
import type { Piece, Sheet } from "./parts";

interface Mover { id: string; turn: Quaternion; bed: Vector3; home: Vector3; m: Matrix4; tall: boolean; starts: number }
const STRAIGHT = new Quaternion(), FLY = 3.2, HOLD = 0.9, PART = 0.5, FROM: [number, number, number] = [0.5, -1, 0.74];
const ease = (x: number) => { const t = Math.min(1, Math.max(0, x)); return t * t * t * (t * (6 * t - 15) + 10); };

/** Where a part lies on the bed, from its outline in the file and its own shape. The bed sits under the robot, front to front. */
function mover(p: Piece, n: PartNode, [W, H]: [number, number]): Mover {
  const turn = new Quaternion(...p.turn!), at = n.mesh.geometry.getAttribute("position"), v = new Vector3(), box = new Box3();
  for (let i = 0; i < at.count; i++) box.expandByPoint(v.fromBufferAttribute(at, i).applyQuaternion(turn));
  const mid = box.getCenter(new Vector3()), home = n.box.getCenter(new Vector3());
  const bed = home.clone().applyQuaternion(turn).add(new Vector3((p.box.x0 + p.box.x1) / 2 - W / 2 - mid.x, (p.box.y0 + p.box.y1) / 2 - H / 2 - mid.y, -box.min.z));
  return { id: p.id!, turn, bed, home, m: new Matrix4(), tall: p.tall > 100, starts: 0 };
}
/** The print bed: a flat sheet with 32 mm squares and the corner the nozzle cannot reach. */
function makeBed({ bed: [W, H], no_print: [w, h] }: Pick<Plates, "bed" | "no_print">) {
  const sheet = new Mesh(new BoxGeometry(W, H, 3), new MeshBasicMaterial({ toneMapped: false })); sheet.position.z = -1.7;
  const line = (p: number[], opacity: number) => { const l = new LineSegments(new BufferGeometry().setAttribute("position", new Float32BufferAttribute(p, 3)), new LineBasicMaterial({ transparent: true, opacity })); l.position.set(-W / 2, -H / 2, 0); return l; };
  const grid: number[] = [], edge = [0, 0, 0, W, 0, 0, W, 0, 0, W, H, 0, W, H, 0, 0, H, 0, 0, H, 0, 0, 0, 0, w, 0, 0, w, h, 0, w, h, 0, 0, h, 0];
  for (let i = 1; i < 8; i++) { const k = (i * W) / 8; grid.push(k, 0, 0, k, H, 0, 0, k, 0, W, k, 0); }
  for (let k = 5; k < w + h; k += 5) grid.push(Math.max(0, k - h), Math.min(h, k), 0, Math.min(w, k), Math.max(0, k - w), 0);
  return { sheet, lines: [line(grid, 0.32), line(edge, 0.9)] };
}

export function Flight({ s, b, done, picked, title, onPart }: { s: Sheet; b: Plates; done: string[]; picked: Piece | null; title: (p: Piece) => string; onPart: (id: string) => void }) {
  const [scene, setScene] = useState<JointScene | null>(null), [side, setSide] = useState<"bed" | "robot" | null>("bed"), look = useLookKey();
  const box = useRef<HTMLDivElement>(null), bar = useRef<HTMLInputElement>(null), tag = useRef<HTMLSpanElement>(null);
  const loaded = useCallback((q: JointScene) => { setScene(q); return () => setScene(null); }, []);
  const mine = useMemo(() => s.pieces.flatMap((p) => p.id ?? []), [s]), focus = useMemo(() => {
    // a finished shell must not hide the parts we are looking at: what has them inside stays glass
    const mid = scene ? mine.flatMap((id) => scene.nodes.get(id)?.box.getCenter(new Vector3()) ?? []) : [];
    return [...new Set([...mine, ...done.filter((id) => { const box = scene?.nodes.get(id)?.box; return !box || !mid.some((c) => box.containsPoint(c)); })])];
  }, [mine, done, scene]);
  const own = useMemo(() => new Set(mine), [mine]), chosen = picked?.id;
  const tones = useMemo(() => (id: string) => (id === chosen ? ("selected" as const) : own.has(id) ? ("affected" as const) : ("none" as const)), [chosen, own]);

  // the bed is ours: it comes and goes with the scene, and takes the colour of the writing
  const bed3 = useRef<ReturnType<typeof makeBed> | null>(null);
  useEffect(() => {
    if (!scene) return;
    const q = makeBed(b), all = [q.sheet, ...q.lines]; bed3.current = q; scene.extras.add(...all);
    return () => { scene.extras.remove(...all); for (const o of all) { o.geometry.dispose(); o.material.dispose(); } };
  }, [scene, b]);
  useEffect(() => {
    const q = bed3.current, dye = (c: Color, token: string) => c.setRGB(...readToken(token), SRGBColorSpace); if (!scene || !q) return;
    dye(q.sheet.material.color, "var(--sheet-down)"); for (const l of q.lines) dye(l.material.color, "var(--ink)"); scene.invalidate();
  }, [scene, b, look]);

  // one plate, one flight. Everything below runs outside React
  const run = useRef<{ to: (u: number) => void; fly: (goal: 0 | 1, wait?: number) => void } | null>(null);
  useEffect(() => {
    if (!scene) return;
    const ms = s.pieces.flatMap((p) => { const n = p.id && p.turn ? scene.nodes.get(p.id) : undefined; return n ? [mover(p, n, b.bed)] : []; }).sort((x, y) => x.home.z - y.home.z), by = new Map(ms.map((m) => [m.id, m]));
    ms.forEach((m, i) => { m.starts = ms.length > 1 ? (i / (ms.length - 1)) * (1 - PART) : 0; });
    const share = ms.length > 1 ? PART : 1, tall = Math.max(...s.pieces.map((p) => p.tall)), high = ms.some((m) => m.home.z > 260);
    const q = new Quaternion(), c = new Vector3(), T = new Matrix4(), at = new Vector3();
    /** a radius that shows this much to each side and up, whatever the shape of the picture */
    const fit = (w: number, h: number) => { const a = scene.canvas.clientWidth / Math.max(1, scene.canvas.clientHeight), free = 0.92; return Math.max(w / a, h / free) * Math.min(free, a); };
    let u = 0, goal: 0 | 1 = 0, wait = 0, ghosts: boolean | null = null, seen = false, first = true;
    const show = () => {
      let air = 0; // how far a tall part is on its way: half way it stands on its edge high above the bed
      for (const m of ms) {
        const k = ease((u - m.starts) / share); q.copy(m.turn).slerp(STRAIGHT, k); c.lerpVectors(m.bed, m.home, k); c.z += Math.sin(Math.PI * k) * 70; if (m.tall) air = Math.max(air, Math.sin(Math.PI * k));
        m.m.makeRotationFromQuaternion(q).setPosition(c).multiply(T.makeTranslation(-m.home.x, -m.home.y, -m.home.z));
      }
      const on = u > 0.012; if (on !== ghosts) { ghosts = on; scene.setVisible((id) => on || by.has(id)); }
      scene.moved();
      const k = ease(u * 1.15); at.set(0, 0, 18 + tall * 0.24).lerp(new Vector3(0, 0, high ? 236 : 102), k);
      const r = fit(182, 116 + tall * 0.42) * (1 - k) + fit(high ? 200 : 182, high ? 300 : 186) * k;
      scene.closeUp([at.x, at.y, at.z + 30 * air], r * (1 + 0.35 * air), first ? FROM : undefined); first = false;
      if (bar.current) { bar.current.value = String(Math.round(u * 100)); bar.current.style.setProperty("--v", `${u * 100}%`); }
    };
    const stop = () => { scene.onTick.delete(tick); };
    const tick = (dt: number) => {
      if (wait > 0) { wait -= dt; return; }
      u = goal ? Math.min(1, u + dt / FLY) : Math.max(0, u - dt / (FLY * 0.6)); show();
      if (u === goal) stop();
    };
    const go = () => { if (!seen || u === goal) return; setSide(goal ? "robot" : "bed"); if (calm()) { u = goal; show(); return; } scene.onTick.add(tick); scene.run(0); };
    run.current = {
      to: (x) => { stop(); u = x; goal = x > 0.5 ? 1 : 0; show(); setSide(x >= 1 ? "robot" : x <= 0 ? "bed" : null); },
      fly: (g, w = 0) => { goal = g; wait = w; setSide(g ? "robot" : "bed"); go(); },
    };
    scene.setMotion((id) => by.get(id)?.m ?? null); show();
    goal = 1; wait = HOLD; setSide("bed");
    // it starts when somebody can see most of it, and rests when it is nearly gone
    const eye = new IntersectionObserver((es) => { const r = es[es.length - 1].intersectionRatio; if (r >= 0.6) { seen = true; go(); } else if (r < 0.2) { seen = false; stop(); } }, { threshold: [0, 0.2, 0.6] }); eye.observe(box.current!);
    // a new width needs a new distance
    let w0 = scene.canvas.clientWidth; const ro = new ResizeObserver(() => { const w = scene.canvas.clientWidth; if (w && w !== w0) { w0 = w; show(); } }); ro.observe(box.current!);
    return () => { stop(); eye.disconnect(); ro.disconnect(); run.current = null; scene.setMotion(null); scene.setVisible(() => true); };
  }, [scene, s, b]);

  // the name rides on the part
  useEffect(() => {
    const el = tag.current; if (!scene || !el || !chosen) { if (el) el.hidden = true; return; }
    const n = scene.nodes.get(chosen); if (!n) { el.hidden = true; return; }
    const mid = n.box.getCenter(new Vector3()).toArray() as [number, number, number];
    const place = () => { const p = scene.project(mid, chosen), W = scene.canvas.clientWidth, H = scene.canvas.clientHeight; el.hidden = !n.shown; const w = el.offsetWidth; el.style.transform = `translate(${Math.round(Math.min(W - w - 6, Math.max(6, p.x - w / 2)))}px, ${Math.round(Math.min(H - 34, Math.max(6, p.y - 46)))}px)`; };
    scene.onDraw.add(place); place(); scene.invalidate();
    return () => { scene.onDraw.delete(place); el.hidden = true; };
  }, [scene, chosen]);

  return (
    <div className="pl-fly">
      <div className="pl-stage" ref={box}>
        <JointStage explode={0} focus={focus} tones={tones} controls={[]} extra={NOTHING} onLoaded={loaded} onPick={(h) => { if (h) onPart(h.id); }} padding={[0.04, 0.04]} label={`The parts of plate ${s.n} on the bed and in the robot`}>
          <span className="pl-name" ref={tag} hidden>{picked ? title(picked) : ""}</span>
        </JointStage>
      </div>
      <div className="pl-way">
        <button className="k-btn" aria-pressed={side === "bed"} onClick={() => run.current?.fly(0)}>On the bed</button>
        <input ref={bar} className="k-range" type="range" min={0} max={100} step={1} defaultValue={0} aria-label="From the bed into the robot" onChange={(e) => run.current?.to(Number(e.target.value) / 100)} />
        <button className="k-btn" aria-pressed={side === "robot"} onClick={() => run.current?.fly(1)}>In the robot</button>
      </div>
    </div>
  );
}
const NOTHING: never[] = [];
