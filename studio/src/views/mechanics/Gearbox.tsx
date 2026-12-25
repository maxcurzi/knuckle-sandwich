/** The gearbox close up: real tooth shapes in real kinematics, with the lines the forces run along and every pair of teeth that carries right now. */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { calm, Commentable, JointStage, num, readKinematics, Slider, withUnit, type DesignPoint, type JointScene, type Layout } from "../../kit";
import { contacts, type Contact } from "./contact";
import { pairsText, planetaryMeshes } from "./lib";

/** What turns and meshes. The plates that hold it would hide it, so they stay out until somebody asks. */
const TEETH = /^part:(sun|planet_\d|planet_bearings|ring|output_pins|disc|eccentric|roller|shaft|nose)/, PLATES = /^part:(planet_carrier|pin_plate)/;
type Look = "axis" | "angled" | "ride";

export function Gearbox({ size, mech, layout }: { size: DesignPoint; mech: Parameters<typeof readKinematics>[0]; layout: Layout | undefined }) {
  const kin = useMemo(() => readKinematics(mech, size, layout), [mech, size, layout]);
  const [scene, setScene] = useState<JointScene | null>(null), [touch, setTouch] = useState<Contact | null>(null);
  const [playing, setPlaying] = useState(() => !calm()), [rpm, setRpm] = useState(4), [dir, setDir] = useState(1), [view, setView] = useState<Look>("axis"), [plates, setPlates] = useState(false);
  const read = useRef<HTMLSpanElement>(null), marks = useRef<SVGSVGElement>(null), pips = useRef<HTMLDivElement>(null);
  const meshes = useMemo(() => (size.reducer_type === "planetary" ? planetaryMeshes(size.reducer) : []), [size]);
  const sign = kin ? kin.direction ?? (kin.type === "planetary" ? 1 : -1) : 1, n = kin?.planet_axes_mm?.length ?? 0;
  const band = layout?.z?.gears ?? layout?.z?.reducer, zTop = band?.[1] ?? 80, zMid = band ? (band[0] + band[1]) / 2 : 70;
  const R = kin?.type === "planetary" && kin.zr && kin.zs && kin.planet_axes_mm ? (Math.hypot(...kin.planet_axes_mm[0]) * 2 * kin.zr) / (kin.zs + kin.zp!) / 2 : 36;

  const loaded = useCallback((s: JointScene) => { setScene(s); setTouch(kin ? contacts(s, kin, size.reducer, zTop) : null); return () => { setScene(null); setTouch(null); }; }, [kin, size, zTop]);
  useEffect(() => { scene?.setVisible((id) => TEETH.test(id) || (plates && PLATES.test(id))); }, [scene, plates]);
  useEffect(() => { if (!scene || view === "ride") return; scene.closeUp([0, 0, zMid], R * (view === "axis" ? 1.13 : 1.2), view === "axis" ? [0, -0.0001, 1] : [0.5, -1, 0.95]); }, [scene, view, R, zMid]);
  // the camera rides on the first planet, looking at the spot where sun and planet touch
  useEffect(() => {
    if (!scene || !touch || view !== "ride") return;
    const follow = () => { const p = touch.at(scene.motor, scene.output, 1)[0].pitch; scene.closeUp([p[0], p[1], touch.z], R * 0.2); };
    scene.closeUp([0, 0, touch.z], R * 0.2, [0, -0.0001, 1]); follow();
    scene.onTick.add(follow); return () => { scene.onTick.delete(follow); };
  }, [scene, touch, view, R]);
  // the motion: exact kinematics from mechanics.json, advanced by the clock. Riding along goes slowly enough to follow one contact
  useEffect(() => {
    if (!scene || !kin || !playing) return;
    const w = dir * (((view === "ride" ? rpm / 8 : rpm) * 2 * Math.PI) / 60) * kin.ratio * sign, f = (dt: number) => scene.setAngles(scene.motor + w * Math.min(dt, 0.1));
    scene.onTick.add(f); scene.run(0);
    return () => { scene.onTick.delete(f); };
  }, [scene, kin, playing, rpm, dir, sign, view]);
  // readout and marks follow every drawn frame, straight into the DOM
  useEffect(() => {
    if (!scene || !kin) return;
    const deg = (r: number) => (((r * 180) / Math.PI) % 360 + 360) % 360;
    const draw = () => {
      if (read.current) read.current.textContent = `Motor at ${Math.round(deg(scene.motor))}°, output at ${Math.round(deg(scene.output))}°`;
      const svg = marks.current; if (!svg) return;
      if (touch) {
        const px = (p: [number, number]) => scene.project([p[0], p[1], touch.z]);
        touch.at(scene.motor, scene.output, dir * sign).forEach((t, i) => (["sun", "ring"] as const).forEach((k) => {
          const g = svg.querySelector<SVGGElement>(`[data-m="${k}${i}"]`); if (!g) return;
          const [a, b] = t[k].ends.map(px), dots = g.querySelectorAll("circle");
          g.querySelectorAll("line").forEach((l) => { l.setAttribute("x1", a.x.toFixed(1)); l.setAttribute("y1", a.y.toFixed(1)); l.setAttribute("x2", b.x.toFixed(1)); l.setAttribute("y2", b.y.toFixed(1)); });
          dots.forEach((c, j) => { const q = t[k].points[j] && px(t[k].points[j]); c.style.display = q ? "" : "none"; if (q) { c.setAttribute("cx", q.x.toFixed(1)); c.setAttribute("cy", q.y.toFixed(1)); } });
          const cell = pips.current?.querySelector<HTMLElement>(`[data-p="${k}${i}"]`), count = String(t[k].points.length); if (cell && cell.dataset.n !== count) cell.dataset.n = count;
        }));
        // names, for whoever rides along and sees only a few teeth
        const p = touch.at(scene.motor, scene.output, 1)[0].pitch, C = kin.planet_axes_mm ? Math.hypot(...kin.planet_axes_mm[0]) : 1, r0 = Math.hypot(...p);
        svg.querySelectorAll<SVGTextElement>("text").forEach((el, i) => { const f = (i ? r0 + (C - r0) * 0.27 : r0 * 0.45) / r0, q = px([p[0] * f, p[1] * f]); el.setAttribute("x", q.x.toFixed(1)); el.setAttribute("y", q.y.toFixed(1)); });
      } else if (kin.type === "cycloidal" && kin.e_mm != null) (kin.disc_phase_rad ?? [0]).forEach((ph, i) => {
        const a = ph + scene.motor, el = svg.querySelectorAll("circle")[i], q = scene.project([kin.e_mm! * 6 * Math.cos(a), kin.e_mm! * 6 * Math.sin(a), zMid]);
        el?.setAttribute("cx", q.x.toFixed(1)); el?.setAttribute("cy", q.y.toFixed(1));
      });
    };
    scene.onDraw.add(draw); draw();
    return () => { scene.onDraw.delete(draw); };
  }, [scene, kin, touch, dir, sign, zMid, view]);
  const r = size.reducer, count = (i: number, k: string) => <td key={k} className={`me-pips ${k}`} data-p={`${k}${i}`}><i /><i /><i /></td>;
  return (
    <div className="me-gear">
      <div className="me-stage" data-ride={view === "ride" || undefined}>
        <JointStage explode={0} controls={["zoom"]} label="The gearbox, turning" onLoaded={loaded} padding={[0.02, 0.02]}>
          <svg className="me-marks" ref={marks} aria-hidden="true">
            <defs>{["sun", "ring"].map((k) => <marker key={k} id={`me-${k}`} className={k} viewBox="0 0 10 10" refX="4" refY="5" markerWidth="4.2" markerHeight="4.2" orient="auto"><path d="M0 0 10 5 0 10z" /></marker>)}</defs>
            {view === "ride" && <><text>Sun</text><text>Planet 1</text></>}
            {touch && Array.from({ length: n }, (_, i) => ["sun", "ring"].map((k) => <g key={k + i} data-m={`${k}${i}`} className={k}><line className="hl" /><line markerEnd={`url(#me-${k})`} /><circle r="5.5" /><circle r="5.5" /><circle r="5.5" /></g>))}
            {!touch && kin?.type === "cycloidal" && (kin.disc_phase_rad ?? [0]).map((_, i) => <circle key={i} r="6" className="ecc" />)}
          </svg>
        </JointStage>
      </div>
      <div className="me-ctl">
        <div className="k-seg" role="group" aria-label="View"><button aria-pressed={view === "axis"} onClick={() => setView("axis")}>Along the axis</button><button aria-pressed={view === "angled"} onClick={() => setView("angled")}>Angled</button>{touch && <button aria-pressed={view === "ride"} onClick={() => setView("ride")}>Ride on a tooth</button>}</div>
        <div className="me-row">
          <button className="k-btn small" onClick={() => setPlaying((v) => !v)} aria-pressed={playing}>{playing ? "Pause" : "Turn"}</button>
          <button className="k-btn small" onClick={() => setDir((d) => -d)} title="Turn the other way: the other side of every tooth carries">Reverse</button>
          <button className="k-btn small" aria-pressed={plates} onClick={() => setPlates((v) => !v)}>{plates ? "Hide the carrier" : "Show the carrier"}</button>
        </div>
        <label className="me-slide"><span>Output speed <b className="k-num">{num(view === "ride" ? rpm / 8 : rpm)} rev/min</b>{view === "ride" && <span className="k-note"> an eighth, so you can follow it</span>}</span><Slider label="Output speed" min={1} max={30} step={1} value={rpm} onChange={setRpm} /></label>
        {!playing && kin && <label className="me-slide"><span>Position of the output</span><Slider label="Output angle" min={0} max={360} step={0.5} value={(((scene?.output ?? 0) * 180) / Math.PI + 360) % 360} onChange={(d) => scene?.setAngles(((d * Math.PI) / 180) * kin.ratio * sign)} /></label>}
        <span className="k-note k-num" ref={read} aria-live="off" />
        {touch && <div className="me-now" ref={pips}><table className="k-table"><thead><tr><th>Teeth in contact now</th>{Array.from({ length: n }, (_, i) => <th key={i}>Planet {i + 1}</th>)}</tr></thead>
          <tbody><tr><td><i className="me-key sun" />Sun and planet</td>{Array.from({ length: n }, (_, i) => count(i, "sun"))}</tr><tr><td><i className="me-key ring" />Planet and ring</td>{Array.from({ length: n }, (_, i) => count(i, "ring"))}</tr></tbody></table>
          <p className="k-note">Each arrow is a line of action: the push from tooth to tooth runs along it. A dot is one pair of teeth touching, and so is a block in this table.</p></div>}
        {meshes.length > 0 ? meshes.map((m) => (
          <Commentable key={m.name} entity="param:reducer.pa_deg" className="me-mesh"><b>{m.name}</b><span className="k-num">Contact ratio {num(m.epsilon)}{m.epsilonBeta > 0 ? ` + ${num(m.epsilonBeta)} from the slanted teeth` : ""}</span><span className="k-note">{pairsText(m.epsilon)}</span></Commentable>
        )) : kin?.type === "cycloidal" ? (
          <p className="k-prose">The disc has {r.N} lobes against {r.n_pins} ring pins. The pins on the side the eccentric pushes towards carry the load, about <b>{Math.floor(Number(r.n_pins) / 2)} of {r.n_pins}</b> at any moment, shared by {r.n_discs} discs{Number(r.n_discs) > 1 ? " set 180° apart" : ""}. The dots mark where the eccentric pushes.</p>
        ) : <p className="k-note">No gear data.</p>}
        <p className="k-note">Worked out in your browser from the tooth numbers ({size.reducer_type === "planetary" ? `${r.zs}, ${r.zp} and ${r.zr} teeth, module ${num(Number(r.module))}, ${num(Number(r.pa_deg))}° pressure angle, ${withUnit(Number(r.face_mm), "mm")} wide` : `${r.N} lobes, ${withUnit(Number(r.disc_mm), "mm")} thick`}) and the tooth position in the 3D model. This assumes perfect parts that do not bend. A printed gear with clearance touches a little less.</p>
      </div>
    </div>
  );
}
