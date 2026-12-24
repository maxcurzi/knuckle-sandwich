import { useMemo } from "react";
import { CheckMargins, Commentable, go, LayerFails, num, plural, useArtifact, useDesign, withUnit, type DesignPoint, type Kinematics, type Layout } from "../../kit";
import { Backlash, Interference } from "./Checks";
import { Gearbox } from "./Gearbox";
import { Params } from "./Params";
import { Search } from "./Search";
import type { MechFile, ParetoFile } from "./types";
import "./me.css";

export default function View() {
  const { manifest } = useDesign();
  const size = useArtifact<DesignPoint>("sizing.json"), mech = useArtifact<MechFile & { kinematics?: Kinematics }>("mechanics.json"), layout = useArtifact<Layout>("layout.json").data;
  const pareto = useArtifact<ParetoFile>("pareto.json");
  const params = useMemo(() => (manifest?.entities ?? []).filter((e) => e.id.startsWith("param:")), [manifest]);
  if (!size.data) return <p className="k-note">{size.error || "Loading…"}</p>;
  const s = size.data, r = s.reducer, req = manifest?.intent.requirements, planetary = s.reducer_type === "planetary";
  const pick = (yes: RegExp, no?: RegExp) => (manifest?.checks ?? []).filter((c) => yes.test(c.id) && !no?.test(c.id)), play = /^check:mechanics\.(backlash|transmission)/;
  const teeth = pick(/^check:(geom\.|stress\.(gear|sun|planet_bend|ring|disc|lobe|contact)|mechanics\.assembly_cond)/, /convergence|equilibrium/);
  return (
    <div className="page me">
      <LayerFails layer="reducer" />
      <p className="k-lead">A {planetary ? "planetary" : "cycloidal"} gearbox, <Commentable as="span" look="inline" entity="param:reducer.ratio">{num(s.ratio)} : 1</Commentable>, {planetary ? `${r.zs} teeth on the sun, ${r.zp} on each planet, ${r.zr} in the ring` : `${r.N} lobes on ${r.n_pins} pins`}, printed in {s.material_gears}.{mech.data?.mass_total_g ? ` The whole joint weighs ${withUnit(mech.data.mass_total_g, "g")}.` : ""}</p>

      <section className="k-section"><header><h2 className="k-h2">Teeth, turning</h2></header>
        <Gearbox size={s} mech={mech.data} layout={layout} /></section>

      {teeth.length > 0 && <section className="k-section"><header><h2 className="k-h2">Do the teeth hold?</h2><button className="k-link" onClick={() => go({ view: "strength" })}>See the stress on the parts</button></header>
        <CheckMargins checks={teeth} /></section>}

      <section className="k-section me-play"><header><h2 className="k-h2">Play</h2></header>
        <Backlash m={mech.data} size={s} req={req} checks={pick(play)} /></section>

      <section className="k-section"><header><h2 className="k-h2">Does everything fit?</h2></header>
        <Interference m={mech.data} checks={pick(/^check:mechanics\./, /backlash|transmission|assembly_cond|tilting|interference/)} /></section>

      <section className="k-section"><header><h2 className="k-h2">Materials and numbers</h2><span className="k-note">{plural(params.length, "number")} the pipeline holds for the whole joint</span></header><Params entities={params} /></section>

      <section className="k-section"><header><h2 className="k-h2">The search behind this choice</h2></header>
        {pareto.data ? <Search data={pareto.data} size={s} /> : <div className="k-empty"><b>The search results are not in this build.</b><span className="k-note">{pareto.error || "The size step writes pareto.json."}</span></div>}</section>
    </div>
  );
}
