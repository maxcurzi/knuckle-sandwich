import { useMemo } from "react";
import { Commentable, num, plural, sortChecks, useArtifact, useDesign, withUnit, type DesignPoint, type Kinematics, type Layout } from "../../kit";
import { Backlash, Interference, StressTable } from "./Checks";
import { Gearbox } from "./Gearbox";
import { Params } from "./Params";
import { Search } from "./Search";
import type { MechFile, ParetoFile, StressFile } from "./types";
import "./me.css";

export default function View() {
  const { manifest } = useDesign();
  const size = useArtifact<DesignPoint>("sizing.json"), mech = useArtifact<MechFile & { kinematics?: Kinematics }>("mechanics.json"), layout = useArtifact<Layout>("layout.json").data;
  const pareto = useArtifact<ParetoFile>("pareto.json"), stress = useArtifact<StressFile>("stress.json");
  const checks = useMemo(() => sortChecks(manifest?.checks ?? []), [manifest]);
  const params = useMemo(() => (manifest?.entities ?? []).filter((e) => e.id.startsWith("param:")), [manifest]);
  if (!size.data) return <p className="k-note">{size.error || "Loading…"}</p>;
  const s = size.data, r = s.reducer, req = manifest?.intent.requirements;
  const planetary = s.reducer_type === "planetary";
  const pick = (re: RegExp) => checks.filter((c) => re.test(c.id));
  return (
    <div className="page me">
      <p className="k-lead">A {planetary ? "planetary" : "cycloidal"} gearbox, <Commentable as="span" look="inline" entity="param:reducer.ratio">{num(s.ratio)} : 1</Commentable>, {planetary ? `${r.zs} tooth sun, ${r.zp} tooth planets, ${r.zr} tooth ring` : `${r.N} lobes on ${r.n_pins} pins`}, printed in {s.material_gears}. {mech.data?.mass_total_g ? `The whole joint weighs ${withUnit(mech.data.mass_total_g, "g")}. ` : ""}Watch the teeth mesh, see where the plastic is stressed, and look at what the search threw away.</p>

      <section className="k-section">
        <header><h2 className="k-h2">The gearbox, turning</h2></header>
        <Gearbox size={s} mech={mech.data} layout={layout} />
      </section>

      <section className="k-section">
        <header><h2 className="k-h2">Where it is stressed</h2></header>
        <StressTable s={stress.data} checks={pick(/^check:stress\./)} />
      </section>

      <section className="k-section"><header><h2 className="k-h2">Play and fit</h2></header>
        <div className="me-two"><div><h3 className="k-h3">Backlash</h3><Backlash m={mech.data} size={s} req={req} checks={pick(/^check:mechanics\.(backlash|transmission)/)} /></div>
          <div><h3 className="k-h3">Do the parts collide?</h3><Interference m={mech.data} checks={pick(/^check:mechanics\.(mesh_gap|bell_gap|interference|solids|insertion|access)/)} /></div></div>
      </section>

      <section className="k-section"><header><h2 className="k-h2">Materials and numbers</h2><span className="k-note">{plural(params.length, "number")} the pipeline holds for the whole joint</span></header><Params entities={params} /></section>

      <section className="k-section"><header><h2 className="k-h2">The search behind this choice</h2></header>
        {pareto.data ? <Search data={pareto.data} size={s} /> : <div className="k-empty"><b>The search results are not in this build.</b><span className="k-note">{pareto.error || "The size step writes pareto.json."}</span></div>}
      </section>
    </div>
  );
}
