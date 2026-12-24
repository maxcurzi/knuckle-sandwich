/** The joint on the desk, on screen: the arm stands where the telemetry says it stands. Drawn only when it moves. */
import { useCallback, useMemo, useRef } from "react";
import { JointStage, useArtifact, useDesign, type JointScene, type Part } from "../../kit";
import type { Rig } from "./rig";

export function Live3D({ rig }: { rig: Rig }) {
  const { manifest } = useDesign(), asm = useArtifact<{ parts: Part[] }>("assembly.json").data, L = (manifest?.intent.requirements.arm_length_m ?? 0.2) * 1000;
  const real = useMemo(() => !!asm?.parts.some((p) => p.id === "part:test_arm"), [asm]), goal = useRef<SVGGElement>(null);
  const loaded = useCallback((s: JointScene) => {
    const box = s.bounds(), z = box.max.z;
    s.closeUp([0, -L * 0.24, z / 2], L * 1.02, [0, -0.34, 1]);
    let raf = 0, q = NaN, qm = NaN;
    const step = () => { raf = requestAnimationFrame(step); const t = rig.live; if (t && (Math.abs(t.q - q) > 2e-4 || Math.abs(t.qm - qm) > 2e-3)) { q = t.q; qm = t.qm; s.setAngles(qm, q); } };
    // a ring where the arm is told to go
    const mark = () => {
      const g = goal.current, t = rig.live; if (!g) return;
      const on = t?.state === 2 && t.mode !== 0; g.style.display = on ? "" : "none"; if (!on) return;
      const a = s.project([L * Math.sin(t!.th_ref), -L * Math.cos(t!.th_ref), z + 8]); g.setAttribute("transform", `translate(${a.x.toFixed(1)} ${a.y.toFixed(1)})`);
    };
    raf = requestAnimationFrame(step); s.onDraw.add(mark); mark();
    return () => { cancelAnimationFrame(raf); s.onDraw.delete(mark); };
  }, [rig, L]);
  if (!asm) return null;
  return <div className="hw-3d"><JointStage rig={real} load={!real} explode={0} controls={[]} label="The joint, moving with the telemetry" padding={[0.03, 0.03]} onLoaded={loaded}>
    <svg className="hw-goal" aria-hidden="true"><g ref={goal} style={{ display: "none" }}><circle r="24" className="o" /><circle r="24" /><text x="34" y="6">told to go here</text></g></svg></JointStage></div>;
}
