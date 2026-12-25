/** One part on its own, painted with what the finite-element run found. */
import { useCallback, useEffect, useRef, useState } from "react";
import { Box3, Vector3 } from "three";
import { Commentable, fileUrl, hasFile, JointStage, num, readToken, useArtifact, useDesign, useEntity, useLookKey, withUnit, type JointScene, type Layout, type Part } from "../../kit";
import { BANDS, paint, type Rgb } from "./heat";
import type { StressFile, StressLegend } from "./types";

const plain = (id: string, l: StressLegend) => (id.startsWith("part:") ? id.slice(5).replace(/_/g, " ") : l.quantity.split(" ")[0]);

export function StressStage({ s, first }: { s: StressFile; first?: string }) {
  const { manifest } = useDesign(), asm = useArtifact<{ parts: Part[] }>("assembly.json").data, layout = useArtifact<Layout>("layout.json").data;
  const all = Object.entries(s.legends ?? {}).filter(([, l]) => hasFile(manifest, l.file)), [pick, setPick] = useState(first ?? ""), id = all.some(([k]) => k === pick) ? pick : all[0]?.[0], L = all.find(([k]) => k === id)?.[1];
  const [scene, setScene] = useState<JointScene | null>(null), [say, setSay] = useState(""), look = useLookKey(), bar = useRef<HTMLSpanElement>(null);
  const loaded = useCallback((q: JointScene) => { setScene(q); return () => setScene(null); }, []);
  const mine = useRef<string[]>([]);
  const colour = useCallback(() => {
    if (!scene || !bar.current) return;
    const c = [...bar.current.children].map((e) => readToken(getComputedStyle(e).backgroundColor)) as Rgb[], line = readToken("var(--ink)") as Rgb;
    for (const k of mine.current) { const n = scene.nodes.get(k); if (n) paint(n, c, line); }
    scene.invalidate();
  }, [scene]);
  useEffect(() => {
    if (!scene || !manifest || !asm || !L) return;
    let gone = false; setSay("Loading the result…");
    scene.setModel(fileUrl(manifest, L.file), asm.parts, layout, { name: "stress" }).then(() => {
      if (gone) return;
      const ns = [...scene.nodes.values()].filter((n) => n.model === "stress"), ids = new Set(ns.map((n) => n.id)); mine.current = [...ids];
      scene.setVisible((x) => ids.has(x));
      const box = ns.reduce((b, n) => b.union(n.box), new Box3()), c = box.getCenter(new Vector3()), size = box.getSize(new Vector3());
      scene.closeUp([c.x, c.y, c.z], size.length() * 0.5, [0.5, -1, 0.95]); colour(); setSay("");
    }).catch(() => { if (!gone) setSay("The coloured model could not be read."); });
    // put the joint back the way it was: other results replace parts of it
    return () => { gone = true; mine.current = []; void scene.setModel(fileUrl(manifest, "assembly.glb"), asm.parts, layout, { name: "assembly" }).then(() => scene.dropModel("stress")).catch(() => {}); };
  }, [scene, manifest, asm, layout, L]);
  useEffect(() => { const r = requestAnimationFrame(colour); return () => cancelAnimationFrame(r); }, [colour, look]);
  const e = useEntity(id ?? "");
  if (!L || !id) return <div className="k-empty"><b>No stress picture in this build.</b><span className="k-note">The stress step runs the finite-element solver and paints the result on the parts.</span></div>;
  const step = (L.max - L.min) / BANDS, over = L.allowable_xy != null && L.max > L.allowable_xy;
  return (
    <div className="st-top">
      <div className="st-stage"><JointStage explode={0} controls={["zoom"]} label={`${plain(id, L)}, coloured by ${L.quantity}`} onLoaded={loaded} padding={[0.05, 0.05]} extra={[]} />{say && <p className="st-say" role="status">{say}</p>}</div>
      <div className="st-side">
        <div className="k-seg" role="group" aria-label="Which part">{all.map(([k, l]) => <button key={k} aria-pressed={k === id} onClick={() => setPick(k)}>{plain(k, l)}</button>)}</div>
        <Commentable entity={id.startsWith("part:") ? id : "check:thermal.motor_case"} className="st-name" as="div"><h3 className="k-h2">{id.startsWith("part:") ? e.title : "The whole joint"}</h3><p className="k-note">{L.quantity.charAt(0).toUpperCase() + L.quantity.slice(1)}</p></Commentable>
        <div className="st-legend" role="img" aria-label={`Colour scale from ${withUnit(L.min, L.unit)} to ${withUnit(L.max, L.unit)}, darker or brighter against the paper is more`}>
          <span className="st-bands" ref={bar}>{Array.from({ length: BANDS }, (_, i) => <i key={i} data-b={i} />)}</span>
          <span className="st-ticks">{[0, 2, 4, 6, 8].map((i) => <span key={i}>{num(L.min + i * step)}{i === 8 ? ` ${withUnit(1, L.unit).replace(/^1\s?/, "")}` : ""}</span>)}</span>
        </div>
        <dl className="st-facts">
          <div><dt>{L.unit === "C" ? "Hottest" : "Highest spot"}</dt><dd>{withUnit(L.max, L.unit)}</dd></div>
          {L.allowable_xy != null && <div><dt>Plastic tears at about</dt><dd>{withUnit(L.allowable_xy, L.unit)}</dd></div>}
          {L.allowable_z != null && <div><dt>Between the printed layers</dt><dd>{withUnit(L.allowable_z, L.unit)}</dd></div>}
        </dl>
        {over && <p className="k-prose">The highest spot is above what the plastic can take. It is one sharp corner, and plastic gives a little there before it cracks. What counts is the check below, which looks at the part as a whole.</p>}
        {L.note && <p className="k-note">{L.note}</p>}
      </div>
    </div>
  );
}
