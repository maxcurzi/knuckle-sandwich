/** The real parts, moved by the physics, with the drawing on top: target, hand, joint torque, angle. Grab the weight and throw it. */
import { useCallback, useEffect, useRef, useState, type PointerEvent as PE, type ReactNode } from "react";
import { calm, JointStage, num, outputAngle, readKinematics, useArtifact, type DesignPoint, type JointScene, type Kinematics, type Layout } from "../../kit";
import { Arm } from "./arm";
import { inkFor, mrad, sheetOf, type Ink } from "./bits";
import { setRig, useRig, type Twin } from "./twin";

const HALF = Math.PI / 2, TAU = 2 * Math.PI;
type P2 = { x: number; y: number };
/** Points in the plane of the arm. Angle 0 hangs down (-y), pi stands upright, as everywhere else. */
class Plane {
  z = 60;
  constructor(readonly s: JointScene, readonly L: number) {}
  at(angle: number, r: number): P2 { return this.s.project([r * Math.sin(angle), -r * Math.cos(angle), this.z]); }
  /** pointer position on the canvas to an angle */
  angle(x: number, y: number, box: { w: number; h: number }): number | null {
    const c = this.s.camera, far = c.position.clone().set((x / box.w) * 2 - 1, 1 - (y / box.h) * 2, 0.5).unproject(c).sub(c.position);
    if (Math.abs(far.z) < 1e-9) return null;
    const k = (this.z - c.position.z) / far.z;
    return k < 0 ? null : Math.atan2(c.position.x + far.x * k, -(c.position.y + far.y * k));
  }
}
const closest = (a: number, to: number) => a + TAU * Math.round((to - a) / TAU);

export function TwinStage({ twin, armMm, children }: { twin: Twin; armMm: number; children?: ReactNode }) {
  const canvas = useRef<HTMLCanvasElement>(null), box = useRef<HTMLDivElement>(null);
  const weight = useRef<HTMLButtonElement>(null), flag = useRef<HTMLButtonElement>(null);
  const plane = useRef<Plane | null>(null), scene = useRef<JointScene | null>(null);
  const drag = useRef<{ what: "arm" | "target"; angle: number; at: P2 } | null>(null);
  const [held, setHeld] = useState(false);
  const job = useRig((s) => s.job);
  const kg = useRig((s) => s.payload) ?? twin.plant.params.payload_m.value;
  const shown = useRef(kg); shown.current = kg;
  // a cycloidal output turns against its motor
  const mech = useArtifact<{ kinematics?: Kinematics }>("mechanics.json"), size = useArtifact<DesignPoint>("sizing.json"), layout = useArtifact<Layout>("layout.json");
  const kin = readKinematics(mech.data, size.data, layout.data), turns = useRef(1);
  turns.current = kin ? Math.sign(outputAngle(kin, 1)) : 1;

  const ready = useCallback((s: JointScene) => {
    scene.current = s;
    // gravity points down the page: the axis is level, so the arm swings in a standing plane and "up" is +y of the joint
    s.camera.up.set(0, 1, 0);
    const q = s.controls as unknown as { _quat?: { setFromUnitVectors(a: unknown, b: unknown): void; clone(): { invert(): unknown } }; _quatInverse?: unknown };
    if (q._quat) { q._quat.setFromUnitVectors(s.camera.up, s.camera.up.clone().set(0, 1, 0)); q._quatInverse = q._quat.clone().invert(); }
    const aim = () => { s.camera.position.copy(s.controls.target).add(s.camera.up.clone().set(0.42, 0.24, 1).multiplyScalar(500)); s.frame(); };
    const pl = (plane.current = new Plane(s, armMm)), arm = new Arm(s, armMm);
    aim();
    let n = 0;
    const tick = () => {
      if (n++ % 6 === 0 && arm.check(shown.current)) aim();
      pl.z = arm.z;
      const f = twin.frame;
      if (f) { s.setAngles(f.state[1] * turns.current, f.state[3]); arm.turn(f.state[3]); }
    };
    s.onTick.add(tick); s.run(0);
    const draw = () => paint(canvas.current, s, pl, twin, drag.current, weight.current, flag.current);
    s.onDraw.add(draw);
    return () => { s.onTick.delete(tick); s.onDraw.delete(draw); arm.dispose(); plane.current = null; scene.current = null; };
  }, [twin, armMm]);

  // ---- pointer: the weight and the arm belong to the hand, the flag sets the target, everything else turns the view
  const local = (e: { clientX: number; clientY: number }) => { const r = box.current!.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top, w: r.width, h: r.height }; };
  const move = (e: PE) => {
    const d = drag.current, pl = plane.current; if (!d || !pl) return;
    const p = local(e), a = pl.angle(p.x, p.y, p); if (a == null) return;
    d.at = p; d.angle = closest(a, d.angle);
    if (d.what === "arm") twin.send({ type: "hand", angle: d.angle }); else setRig({ target: Math.round(Math.atan2(Math.sin(a), Math.cos(a)) * 100) / 100 });
  };
  const start = (what: "arm" | "target", e: PE) => {
    const pl = plane.current; if (!pl || !twin.frame) return;
    e.preventDefault(); e.stopPropagation();
    box.current!.setPointerCapture(e.pointerId);
    const p = local(e), a = pl.angle(p.x, p.y, p) ?? 0;
    drag.current = { what, angle: closest(a, twin.frame.state[3]), at: p };
    if (what === "arm") { setHeld(true); setRig({ paused: false }); }
    move(e);
  };
  const end = () => { if (!drag.current) return; if (drag.current.what === "arm") twin.send({ type: "hand", angle: null }); drag.current = null; setHeld(false); };
  const onArm = (e: PE) => {
    const pl = plane.current, f = twin.frame; if (!pl || !f) return false;
    const p = local(e), a = pl.at(f.state[3], 0), b = pl.at(f.state[3], armMm), dx = b.x - a.x, dy = b.y - a.y, u = ((p.x - a.x) * dx + (p.y - a.y) * dy) / (dx * dx + dy * dy || 1);
    return u > 0.3 && u < 1.15 && Math.hypot(p.x - a.x - u * dx, p.y - a.y - u * dy) < 18;
  };
  useEffect(() => () => twin.send({ type: "hand", angle: null }), [twin]);
  const nudge = (dir: number) => twin.send({ type: "shove", tau: dir * 0.8, seconds: 0.12 });

  return (
    <div className="mo-stage" data-held={held || undefined} ref={box} onPointerMove={move} onPointerUp={end} onPointerCancel={end} onLostPointerCapture={end}
      onPointerDownCapture={(e) => { if (e.pointerType !== "touch" && !(e.target as Element).closest("button") && onArm(e)) start("arm", e); }}>
      <JointStage controls={[]} rig onReady={ready} padding={[0.02, 0.02]} label="The joint, moved by the simulation" style={{ height: "100%" }}>
        <canvas className="mo-ink" ref={canvas} aria-hidden="true" />
        <button ref={weight} className="mo-grip" aria-label="The weight. Drag it, or push it with the left and right arrow keys." onPointerDown={(e) => start("arm", e)}
          onKeyDown={(e) => { if (e.key === "ArrowLeft") { e.preventDefault(); nudge(-1); } if (e.key === "ArrowRight") { e.preventDefault(); nudge(1); } }} />
        <button ref={flag} className="mo-flag" hidden={job === "swing"} aria-label="The target. Drag it around the circle, or use the arrow keys." onPointerDown={(e) => start("target", e)}
          onKeyDown={(e) => { const d = e.key === "ArrowRight" || e.key === "ArrowUp" ? 0.05 : e.key === "ArrowLeft" || e.key === "ArrowDown" ? -0.05 : 0; if (d) { e.preventDefault(); setRig((s) => ({ target: Math.round((s.target + d) * 100) / 100 })); } }}><svg viewBox="0 0 18 18" aria-hidden="true"><path d="M9 18 0 0h18z" /></svg></button>
        {children}
      </JointStage>
    </div>
  );
}

// ------------------------------------------------------------------ ink
/** Outline of the arm at angle a, in the plane it swings in: one flash of a stroboscope. */
function flash(pl: Plane, a: number, weight: number): P2[] {
  const L = pl.L, s = Math.sin(a), c = Math.cos(a), at = (along: number, side: number) => pl.s.project([along * s + side * c, -along * c + side * s, pl.z]), out: P2[] = [];
  out.push(at(L * 0.3, 17), at(L - weight, 14)); for (let k = 0; k <= 10; k++) { const b = Math.PI * 0.78 - (k / 10) * Math.PI * 1.56; out.push(at(L + weight * Math.cos(b), weight * Math.sin(b))); } out.push(at(L - weight, -14), at(L * 0.3, -17));
  return out;
}
const FLASH = 0.04, SHOTS = 26;
function paint(cv: HTMLCanvasElement | null, s: JointScene, pl: Plane, twin: Twin, d: { what: string; angle: number; at: P2 } | null, weight: HTMLElement | null, flag: HTMLElement | null) {
  const f = twin.frame;
  if (!cv || !f) return;
  const [g, w, h] = sheetOf(cv), c = inkFor(cv);
  if (!s.nodes.size) return;
  const L = pl.L, q = f.state[3], R = L * 1.17, { job, speed, payload } = useRig.getState();
  const line = (pts: P2[], close = false) => { g.beginPath(); pts.forEach((p, i) => (i ? g.lineTo(p.x, p.y) : g.moveTo(p.x, p.y))); if (close) g.closePath(); g.stroke(); };
  const arc = (a: number, b: number, r: number, n = Math.max(2, Math.ceil(Math.abs(b - a) * 14))) => Array.from({ length: n + 1 }, (_, i) => pl.at(a + ((b - a) * i) / n, r));
  const head = (tip: P2, from: P2, size = 9) => { const t = Math.atan2(tip.y - from.y, tip.x - from.x); g.beginPath(); g.moveTo(tip.x, tip.y); g.lineTo(tip.x - size * Math.cos(t - 0.42), tip.y - size * Math.sin(t - 0.42)); g.lineTo(tip.x - size * Math.cos(t + 0.42), tip.y - size * Math.sin(t + 0.42)); g.closePath(); g.fill(); };
  // protractor
  g.strokeStyle = c.is("rule-strong"); g.lineWidth = 1; line(arc(0, TAU, R, 96), true);
  g.fillStyle = c.is("ink-2"); g.font = c.font(600, 13); g.textAlign = "center"; g.textBaseline = "middle";
  for (let i = 0; i < 24; i++) { const a = (i * TAU) / 24, big = i % 6 === 0; g.lineWidth = big ? 2 : 1; line([pl.at(a, R), pl.at(a, R + (big ? 11 : 5))]); if (big) { const p = pl.at(a, R + 25); g.fillText(["0°", "90°", "180°", "−90°"][i / 6], p.x, p.y); } }
  // where it should be
  const ref = f.ref, target = job === "follow" ? ref : job === "swing" ? Math.PI : useRig.getState().target;
  g.strokeStyle = c.is("ink"); g.lineWidth = 1.5; g.setLineDash([12, 4, 2, 4]);
  line([pl.at(target, L * 0.3), pl.at(target, R)]); g.setLineDash([]);
  // the last second of the weight's path, and the arm caught by a flash every 40 ms: the wider the gaps, the faster it went
  const b = twin.scopes.angle, from = b.find(b.last - 1.1 * Math.max(1, speed)), trail: P2[] = [];
  for (let i = from; i < b.n; i += 3) trail.push(pl.at(b.y[1][b.at(i)], L));
  g.strokeStyle = c.is("ink-2"); g.lineWidth = 2; if (trail.length > 1) line(trail);
  if (speed <= 1 && !calm()) {
    const kg = payload ?? twin.plant.params.payload_m.value, r = Math.max(9, 10 * Math.cbrt((Math.max(kg, 0.004) * 1000) / 7.85 / TAU)), t0 = Math.floor(b.last / FLASH) * FLASH;
    let last = q, n = 0; g.strokeStyle = c.is("ink"); g.lineWidth = 1.25;
    // the photograph of the last move stays a while after the arm has come to rest, then fades
    for (let k = 0; k < 90 && n < SHOTS; k++) {
      const i = b.find(t0 - k * FLASH); if (i <= 0) break;
      const a = b.y[1][b.at(i)]; if (Math.abs(a - last) < 0.045) continue;
      last = a; g.globalAlpha = 0.62 * (1 - n++ / SHOTS) * Math.min(1, 1.25 * (1 - k / 90)); line(flash(pl, a, r));
    }
    g.globalAlpha = 1;
  }
  // angle, as on a drawing
  const turn = Math.abs(q) > TAU ? q % TAU : q;
  if (Math.abs(turn) > 0.06) { g.strokeStyle = g.fillStyle = c.is("ink-3"); g.lineWidth = 1.25; const r = L * 0.62, pts = arc(0, turn, r); line(pts); head(pts.at(-1)!, pts.at(-2)!, 8); line([pl.at(0, L * 0.4), pl.at(0, L * 0.68)]); }
  // what the joint pushes with: longer is stronger
  const tau = f.state[9], top = twin.plant.params.i_peak.value * twin.plant.params.Kt.value * twin.plant.params.ratio.value;
  if (Math.abs(tau) > 0.02 * top) { g.strokeStyle = g.fillStyle = c.is("s1"); g.lineWidth = 6; const span = (tau / top) * 3.6 + Math.sign(tau) * 0.16, pts = arc(q, q + span, L * 0.42); line(pts.slice(0, -1)); head(pts.at(-1)!, pts[Math.max(0, pts.length - 3)], 18); }
  // a push from outside that no hand makes: a race's shove or a scene's
  const tip = pl.at(q, L);
  if (d?.what !== "arm" && Math.abs(f.hand) > 0.02) { const pts = arc(q - Math.sign(f.hand) * 0.5, q - Math.sign(f.hand) * 0.12, L); g.strokeStyle = g.fillStyle = c.is("s2"); g.lineWidth = 6; line(pts.slice(0, -1)); head(pts.at(-1)!, pts[Math.max(0, pts.length - 3)], 18); }
  // the hand
  if (d?.what === "arm") {
    const N = Math.abs(f.hand) / (L / 1000);
    g.strokeStyle = g.fillStyle = c.is("s2"); g.lineWidth = 3; line([tip, d.at]); if (Math.hypot(tip.x - d.at.x, tip.y - d.at.y) > 14) head(d.at, tip, 12);
    label(g, `${num(N)} N`, d.at.x, d.at.y - 24, c);
  }
  // how far off, in the unit the limits are written in: only when it is close enough to matter
  const off = Math.atan2(Math.sin(q - target), Math.cos(q - target));
  if (job !== "swing" && !d && Math.abs(off) < 0.12) { const p = pl.at(target, R + 27); label(g, `${off > 0.00005 ? "+" : ""}${mrad(off, 1)}`, Math.min(w - 52, Math.max(52, p.x)), Math.min(h - 16, Math.max(16, p.y + 16)), c); }
  const put = (el: HTMLElement | null, p: P2) => { if (el) el.style.transform = `translate(${p.x}px, ${p.y}px) translate(-50%, -50%)`; };
  put(weight, tip); put(flag, pl.at(target, R));
  if (flag) flag.style.setProperty("--turn", `${Math.atan2(pl.at(target, R).y - pl.at(target, 0).y, pl.at(target, R).x - pl.at(target, 0).x) + HALF}rad`);
}
function label(g: CanvasRenderingContext2D, t: string, x: number, y: number, c: Ink) {
  g.font = c.font(750, 14); g.textAlign = "center"; g.textBaseline = "middle";
  const w = g.measureText(t).width + 14; g.fillStyle = c.is("ink"); g.fillRect(x - w / 2, y - 12, w, 24); g.fillStyle = c.is("sheet"); g.fillText(t, x, y + 0.5);
}
