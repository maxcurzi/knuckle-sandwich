/** The carrier in 3D with its boards and copper wires, on its own or where it sits in the joint. A net lit anywhere (a table row, the schematic, a drawing) lights up here too. */
import { useCallback, useEffect, useMemo, useState } from "react";
import { CatmullRomCurve3, CurvePath, LineCurve3, Mesh, MeshStandardMaterial, TubeGeometry, Vector3 } from "three";
import { JointStage, readToken, useArtifact, useHovered, useKnockOn, useLookKey, useSelected, type JointScene, type Part } from "../../kit";
import type { Index, Lit } from "./model";

export type Look = "front" | "rear" | "drawing";
/** Up on the screen is +y from both sides, like in the flat drawings. */
const DIR: Record<Look, [number, number, number]> = { front: [0, -0.0001, 1], rear: [0, 0.0001, -1], drawing: [0.55, -1, -0.95] };
/** wires already in, the one in hand, and the boards that are on by then */
export interface Fit { now: Set<string>; later: Set<string>; face: Look; boards: "none" | "rear" | "all"; path: { x: number; y: number; face: string }[] }

export function Carrier3D({ ix, lit, look, fit, alone, boards }: { ix: Index; lit: Lit; look: Look; fit: Fit | null; alone: boolean; boards: boolean }) {
  const [scene, setScene] = useState<JointScene | null>(null), asm = useArtifact<{ parts: Part[] }>("assembly.json");
  const sel = useSelected(), hover = useHovered(), knock = useKnockOn();
  const wireIds = useMemo(() => ix.el.wires.map((w) => w.id), [ix]), moduleIds = useMemo(() => ix.el.modules.map((m) => m.id), [ix]);
  const litWires = useMemo(() => (fit ? fit.now : lit.net ? new Set((ix.wiresOfNet.get(lit.net) ?? []).map((w) => w.id)) : lit.wire ? new Set([lit.wire]) : new Set<string>()), [fit, lit, ix]);
  const litModules = useMemo(() => new Set(lit.net ? ix.modulesOfNet.get(lit.net) ?? [] : lit.module ? [lit.module] : []), [lit, ix]);
  const carrier = useMemo(() => (asm.data?.parts ?? []).filter((p) => p.id === "part:carrier").map((p) => p.id), [asm.data]);
  // what stays solid: the carrier, its boards, and either all wires, the net lit now, or the wires fitted so far
  const focus = useMemo(() => [...carrier, ...moduleIds, ...(fit ? wireIds.filter((w) => !fit.later.has(w)) : litWires.size ? [...litWires] : wireIds)], [carrier, moduleIds, wireIds, litWires, fit]);
  const loaded = useCallback((s: JointScene) => { setScene(s); return () => setScene(null); }, []);
  useEffect(() => {
    if (!scene) return;
    const mine = new Set([...carrier, ...moduleIds, ...wireIds]), on = (id: string) => (!id.startsWith("module:") ? true : fit ? fit.boards === "all" || (fit.boards === "rear" && ix.module.get(id)?.side === "rear") : boards);
    scene.setVisible((id) => (!alone && !fit ? true : mine.has(id)) && on(id) && !fit?.later.has(id));
    // on the bare carrier the creases of the model look like wires: the outline alone says enough
    const c = scene.nodes.get("part:carrier"); if (c) c.lines.visible = !alone && !fit;
    scene.setTint((id) => (fit ? (fit.now.has(id) ? "selected" : "none") : id === sel ? "selected" : id === hover || litWires.has(id) || litModules.has(id) ? "hover" : knock.has(id) ? "affected" : "none"));
  }, [scene, sel, hover, knock, litWires, litModules, fit, alone, boards, carrier, moduleIds, wireIds, ix]);
  // the wire in hand is thinner than a pencil line from here: draw it fat, in the colour of what is selected
  const colours = useLookKey();
  useEffect(() => {
    const n = scene?.nodes.get("part:carrier"); if (!scene || !fit || !n || fit.path.length < 2) return;
    const z = (f: string) => (f === "rear" ? n.box.min.z + 0.2 : n.box.max.z - 0.2), p = fit.path.map((q) => new Vector3(q.x, q.y, z(q.face))), curve = new CurvePath<Vector3>();
    for (let i = 1; i < p.length; i++) if (p[i].distanceTo(p[i - 1]) > 0.05) curve.add(new LineCurve3(p[i - 1], p[i]));
    const m = new MeshStandardMaterial({ color: 0, emissive: 0 }); m.emissive.setRGB(...readToken("var(--pink)"), "srgb"); m.userData.plain = true;
    const tube = new Mesh(new TubeGeometry(curve as unknown as CatmullRomCurve3, Math.max(24, p.length * 14), 0.95, 8), m); scene.extras.add(tube); scene.invalidate();
    return () => { scene.extras.remove(tube); tube.geometry.dispose(); m.dispose(); scene.invalidate(); };
  }, [scene, fit, colours]);
  const near = alone || !!fit;
  useEffect(() => {
    if (!scene) return;
    const n = scene.nodes.get("part:carrier"); if (!n || !near) return scene.closeUp(null);
    const b = n.box; scene.closeUp([(b.min.x + b.max.x) / 2, (b.min.y + b.max.y) / 2, (b.min.z + b.max.z) / 2], ((b.max.x - b.min.x) / 2) * (look === "drawing" ? 1.12 : 1.04), DIR[look]);
  }, [scene, look, near]);
  return <div className="el-3d"><JointStage explode={0} focus={focus} controls={near ? ["zoom"] : ["explode", "section", "xray", "zoom"]} padding={near ? [0.03, 0.09] : undefined} extra={[{ file: "wires.glb", follow: "part:carrier" }]} label="The circuit carrier with its boards and wires" onLoaded={loaded} /></div>;
}
