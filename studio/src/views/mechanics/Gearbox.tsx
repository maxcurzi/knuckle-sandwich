/** The gearbox close-up: real tooth shapes turning in real kinematics, contact points marked, stress colours on demand. */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Commentable, fileUrl, JointStage, num, readKinematics, Slider, useArtifact, useDesign, withUnit, type DesignPoint, type JointScene, type Layout, type Part } from "../../kit";
import { planetaryMeshes, pairsText, rot, turboCss } from "./lib";
import type { StressFile } from "./types";

const REDUCER = /^part:(sun|planet|ring|disc|eccentric|roller|shaft|nose)/;
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

export function Gearbox({ size, mech, layout }: { size: DesignPoint; mech: Parameters<typeof readKinematics>[0]; layout: Layout | undefined }) {
  const { manifest } = useDesign();
  const asm = useArtifact<{ parts: Part[] }>("assembly.json").data;
  const stress = useArtifact<StressFile>("stress.json").data;
  const kin = useMemo(() => readKinematics(mech, size, layout), [mech, size, layout]);
  const [scene, setScene] = useState<JointScene | null>(null);
  const [playing, setPlaying] = useState(() => !calm()), [rpm, setRpm] = useState(6), [dir, setDir] = useState(1), [ov, setOv] = useState<string | null>(null), [view, setView] = useState<"axis" | "angled">("axis");
  const read = useRef<HTMLSpanElement>(null), marks = useRef<SVGSVGElement>(null);
  const ids = useMemo(() => (asm?.parts ?? []).filter((p) => REDUCER.test(p.id)).map((p) => p.id), [asm]);
  const legends = Object.entries(stress?.legends ?? {}).filter(([, l]) => l.file && manifest && Object.keys(manifest.files).some((f) => f === l.file || f.endsWith(`/${l.file}`)));
  const meshes = useMemo(() => (size.reducer_type === "planetary" ? planetaryMeshes(size.reducer) : []), [size]);
  const sign = kin ? kin.direction ?? (kin.type === "planetary" ? 1 : -1) : 1;
  const ready = useCallback((s: JointScene) => { setScene(s); return () => setScene(null); }, []);

  useEffect(() => { if (scene) scene.aim(view === "axis" ? "top" : "drawing"); }, [scene, view]);
  // the motion: exact kinematics from mechanics.json, advanced by the clock
  useEffect(() => {
    if (!scene || !kin || !playing) return;
    const w = dir * ((rpm * 2 * Math.PI) / 60) * kin.ratio * sign;
    const f = (dt: number) => scene.setAngles(scene.motor + w * Math.min(dt, 0.1));
    scene.onTick.add(f); scene.run(0);
    return () => { scene.onTick.delete(f); };
  }, [scene, kin, playing, rpm, dir, sign]);
  // readout and contact markers follow every drawn frame, straight into the DOM
  useEffect(() => {
    if (!scene || !kin) return;
    const z = layout?.z?.gears ? (layout.z.gears[0] + layout.z.gears[1]) / 2 : layout?.z?.reducer ? (layout.z.reducer[0] + layout.z.reducer[1]) / 2 : 70;
    const draw = () => {
      const deg = (r: number) => (((r * 180) / Math.PI) % 360 + 360) % 360;
      if (read.current) read.current.textContent = `Motor ${num(deg(scene.motor))}°, output ${num(deg(scene.output))}°`;
      const svg = marks.current; if (!svg) return;
      const g = (n: string) => svg.querySelectorAll<SVGElement>(`[data-m="${n}"]`);
      if (kin.type === "planetary" && kin.planet_axes_mm && kin.zs && kin.zp) {
        const C = Math.hypot(...kin.planet_axes_mm[0]), rp = (kin.zp / (kin.zs + kin.zp)) * C, rs = C - rp;
        kin.planet_axes_mm.forEach((ax, i) => {
          const p = rot(ax, scene.output);
          for (const [name, k] of [["sp", rs / C], ["pr", (C + rp) / C]] as const) {
            const el = g(name)[i]; if (!el) continue;
            const q = scene.project([p[0] * k, p[1] * k, z]);
            el.setAttribute("cx", q.x.toFixed(1)); el.setAttribute("cy", q.y.toFixed(1));
          }
        });
      } else if (kin.type === "cycloidal" && kin.e_mm != null) {
        (kin.disc_phase_rad ?? [0]).forEach((ph, i) => {
          const a = ph + scene.motor, el = g("ecc")[i]; if (!el) return;
          const q = scene.project([kin.e_mm! * 6 * Math.cos(a), kin.e_mm! * 6 * Math.sin(a), z]);
          el.setAttribute("cx", q.x.toFixed(1)); el.setAttribute("cy", q.y.toFixed(1));
        });
      }
    };
    scene.onDraw.add(draw); draw();
    return () => { scene.onDraw.delete(draw); };
  }, [scene, kin, layout]);
  // stress colours replace the plain part while they are on
  useEffect(() => {
    if (!scene || !manifest || !asm) return;
    let gone = false;
    const restore = () => scene.setModel(fileUrl(manifest, "assembly.glb"), asm.parts, layout, { name: "assembly" });
    if (ov && stress?.legends[ov]) scene.setModel(fileUrl(manifest, stress.legends[ov].file), asm.parts, layout, { name: "stress", follow: ov.startsWith("part:") ? ov : undefined }).catch(() => { if (!gone) setOv(null); });
    return () => { gone = true; if (ov) void restore(); };
  }, [scene, ov, manifest, asm, stress, layout]);
  const focus = useMemo(() => [...ids, ...(ov?.startsWith("part:") ? [ov] : [])], [ids, ov]);
  const L = ov ? stress?.legends[ov] : null;
  const r = size.reducer;
  return (
    <div className="me-gear">
      <div className="me-stage">
        <JointStage explode={0} focus={focus} controls={["section", "zoom"]} label="The gearbox, turning" onReady={ready} padding={[0.04, 0.12]}>
          {kin && <svg className="me-marks" ref={marks} aria-hidden="true">
            {kin.type === "planetary" && kin.planet_axes_mm?.map((_, i) => <g key={i}><circle data-m="sp" r="6" /><circle data-m="pr" r="6" /></g>)}
            {kin.type === "cycloidal" && (kin.disc_phase_rad ?? [0]).map((_, i) => <circle key={i} data-m="ecc" r="6" className="e" />)}
          </svg>}
        </JointStage>
        {L && <div className="me-legend" role="img" aria-label={`Colour scale: ${num(L.min)} to ${num(L.max)} ${L.unit}`}><b>{L.quantity}</b><i style={{ background: turboCss() }} /><span><span>{num(L.min)}</span><span>{num((L.min + L.max) / 2)}</span><span>{num(L.max)} {L.unit}</span></span></div>}
      </div>
      <div className="me-ctl">
        <div className="me-row">
          <button className="k-btn small" onClick={() => setPlaying((v) => !v)} aria-pressed={playing}>{playing ? "Pause" : "Turn"}</button>
          <button className="k-btn small" onClick={() => setDir((d) => -d)} title="Turn the other way">Reverse</button>
          <div className="k-seg" role="group" aria-label="View"><button aria-pressed={view === "axis"} onClick={() => setView("axis")}>Along the axis</button><button aria-pressed={view === "angled"} onClick={() => setView("angled")}>Angled</button></div>
        </div>
        <label className="me-slide"><span>Output speed <b className="k-num">{rpm} rev/min</b></span><Slider label="Output speed" min={1} max={30} step={1} value={rpm} onChange={setRpm} /></label>
        {!playing && kin && <label className="me-slide"><span>Position</span><Slider label="Output angle" min={0} max={360} step={1} value={(((scene?.output ?? 0) * 180) / Math.PI + 360) % 360} onChange={(d) => scene?.setAngles(((d * Math.PI) / 180) * kin.ratio * sign)} /></label>}
        <span className="k-note k-num" ref={read} aria-live="off" />
        {legends.length > 0 && <div className="me-row"><span className="k-note">Stress colours</span><div className="k-seg" role="group" aria-label="Show stress on a part"><button aria-pressed={ov == null} onClick={() => setOv(null)}>Off</button>{legends.map(([id, l]) => <button key={id} aria-pressed={ov === id} onClick={() => setOv(id)}>{id.startsWith("part:") ? id.slice(5).replace(/_/g, " ") : l.quantity.split(" ")[0]}</button>)}</div></div>}
      </div>
      <div className="me-contact">
        <h3 className="k-h3">Tooth contact</h3>
        {meshes.length > 0 ? meshes.map((m) => (
          <Commentable key={m.name} entity="param:reducer.pa_deg" className="me-mesh">
            <b>{m.name}</b>
            <span className="k-num">contact ratio {num(m.epsilon)}{m.epsilonBeta > 0 ? ` + ${num(m.epsilonBeta)} from the helix` : ""}</span>
            <span className="k-note">{pairsText(m.epsilon)}. {m.note}.</span>
          </Commentable>
        )) : kin?.type === "cycloidal" ? (
          <p className="k-prose">The disc has {r.N} lobes against {r.n_pins} ring pins. The pins on the side the eccentric pushes towards carry the load, about <b>{Math.floor(Number(r.n_pins) / 2)} of {r.n_pins}</b> at any moment, shared by {r.n_discs} discs {Number(r.n_discs) > 1 ? "set 180° apart" : ""}. The pink dots mark where the eccentric pushes.</p>
        ) : <p className="k-note">No gear data.</p>}
        <p className="k-note">Worked out here from the tooth numbers ({size.reducer_type === "planetary" ? `${r.zs} / ${r.zp} / ${r.zr}, module ${num(Number(r.module))}, ${num(Number(r.pa_deg))}° pressure angle` : `${r.N} lobes`}) with standard tooth depth, so a printed gear with clearance meshes a little less. Contact points are marked on the 3D view{kin?.type === "planetary" ? ": dots on the sun side and the ring side of each planet" : ""}. {withUnit(Number(r.face_mm), "mm")} face width.</p>
      </div>
    </div>
  );
}
