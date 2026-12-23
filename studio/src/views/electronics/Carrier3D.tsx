/** The carrier in 3D with its modules and copper wires. A net lit anywhere (a table row, the schematic, a drawing) lights up here too. */
import { useEffect, useMemo, useState } from "react";
import { JointStage, useArtifact, useHovered, useKnockOn, useSelected, type JointScene, type Part } from "../../kit";
import type { Index, Lit } from "./model";

export type Look = "front" | "rear" | "drawing";
const DIR: Record<Look, [number, number, number]> = { front: [0.0001, -0.0001, 1], rear: [0.0001, -0.0001, -1], drawing: [0.62, -1, 0.42] };

/** Turn the camera to look at the carrier from one side, keeping its distance. */
export function lookFrom(s: JointScene, look: Look) {
  const t = s.controls.target, d = s.camera.position.distanceTo(t) || 600, v = DIR[look], n = Math.hypot(...v);
  s.camera.position.set(t.x + (v[0] / n) * d, t.y + (v[1] / n) * d, t.z + (v[2] / n) * d);
  s.controls.update(); s.run(0);
}

export interface Fit { now: Set<string>; later: Set<string>; face: Look }

export function Carrier3D({ ix, lit, look, fit, height = 460 }: { ix: Index; lit: Lit; look: Look; fit: Fit | null; height?: number }) {
  const [scene, setScene] = useState<JointScene | null>(null);
  const asm = useArtifact<{ parts: Part[] }>("assembly.json");
  const sel = useSelected(), hover = useHovered(), knock = useKnockOn();
  const wireIds = useMemo(() => ix.el.wires.map((w) => w.id), [ix]);
  const moduleIds = useMemo(() => ix.el.modules.map((m) => m.id), [ix]);
  const litWires = useMemo(() => (fit ? fit.now : lit.net ? new Set((ix.wiresOfNet.get(lit.net) ?? []).map((w) => w.id)) : lit.wire ? new Set([lit.wire]) : new Set<string>()), [fit, lit, ix]);
  const litModules = useMemo(() => new Set(lit.net ? ix.modulesOfNet.get(lit.net) ?? [] : lit.module ? [lit.module] : []), [lit, ix]);
  const carrier = useMemo(() => (asm.data?.parts ?? []).filter((p) => p.id === "part:carrier").map((p) => p.id), [asm.data]);
  // what stays solid: the carrier, its modules, and either all wires, the net lit now, or the wires fitted so far
  const focus = useMemo(() => {
    const wires = fit ? wireIds.filter((w) => !fit.later.has(w)) : litWires.size ? [...litWires] : wireIds;
    return [...carrier, ...moduleIds, ...wires];
  }, [carrier, moduleIds, wireIds, litWires, fit]);
  useEffect(() => {
    if (!scene) return;
    scene.setTint((id) => (fit?.now.has(id) ? "selected" : id === sel ? "selected" : id === hover || litWires.has(id) || litModules.has(id) ? "hover" : knock.has(id) ? "affected" : "none"));
    scene.setVisible((id) => !(fit && fit.later.has(id)));
  }, [scene, sel, hover, knock, litWires, litModules, fit]);
  useEffect(() => { if (scene) lookFrom(scene, look); }, [scene, look]);
  return (
    <div className="el-3d" style={{ height }}>
      <JointStage explode={0} focus={focus} controls={["explode", "section", "xray", "zoom"]} extra={[{ file: "wires.glb", follow: "part:carrier" }]} label="The circuit carrier with its modules and wires"
        onReady={(s) => { setScene(s); return () => setScene(null); }} />
    </div>
  );
}
