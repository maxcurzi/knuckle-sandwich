/** Arena: joints learning in this tab, and what the build's own training is really worth. */
import { Commentable, hasFile, useArtifact, useDesign, useEntity } from "../../kit";
import type { PlantFile, PolicyFile } from "../../core";
import { Concerns, Head } from "../motion/bits";
import { Arena } from "./Arena";
import { Report } from "./Exam";
import { Gap } from "./Gap";
import type { LearnFile } from "./types";
import "../motion/motion.css";
import "./learn.css";

export default function View() {
  const { manifest } = useDesign(), { data: plant, error } = useArtifact<PlantFile>("plant.json"), has = hasFile(manifest, "learn.json"), learn = useArtifact<LearnFile>(has ? "learn.json" : "plant.json");
  if (error) return <div className="page"><p className="k-note">{error}</p></div>;
  if (!plant || learn.loading) return <div className="page"><p className="k-note">Loading…</p></div>;
  const report = has ? learn.data : undefined;
  return (
    <div className="page mo">
      <Concerns layer="bay" />
      <Arena plant={plant} learn={report} />
      {report ? <Report key={manifest?.variant} learn={report} plant={plant} /> : <p className="k-note">The learn stage has not run for this version, so there is no trained controller from the build to compare with. The training above works without it.</p>}
      {report?.tasks.track && <Gap key={`gap-${manifest?.variant}`} r={report.tasks.track} plant={plant} />}
      {report && <Brain learn={report} />}
    </div>
  );
}
/** which measured or worked-out signal each input is */
const SEES: Record<string, string> = { cos_q: "signal:q_meas", sin_q: "signal:q_meas", w: "signal:w_est", q_err: "signal:th_ref", iq_prev: "signal:iq_ref", tw_norm: "signal:Tw", qm_lag: "signal:qm_meas" };
/** What the network gets to see, in words. */
function Brain({ learn }: { learn: LearnFile }) {
  const { manifest } = useDesign(), has = hasFile(manifest, "policy_swingup.json"), p = useArtifact<PolicyFile>(has ? "policy_swingup.json" : "plant.json"), e = useEntity("param:learn.swing_payload_kg");
  const size = has && p.data?.layers ? p.data.layers.reduce((a, l) => a + l.b.length + l.b.length * l.W[0].length, 0) : null;
  return (
    <section className="k-section">
      <Head title="What it knows" />
      <div className="ar-brain">
        <div><p className="k-prose">{size ? `The network is ${size.toLocaleString("en-GB")} numbers. It` : "The network"} never sees {learn.method.never_seen}. It gets what the board on the joint can measure or work out:</p>
          {e.entity && <Commentable entity="param:learn.swing_payload_kg" className="ar-warn"><b>Swing-up on the bench: {String(e.entity.value)} {e.entity.unit}</b><span className="k-note">{e.entity.note}</span></Commentable>}</div>
        <ul className="mo-facts">{Object.entries(learn.method.seen_by_the_policy).map(([k, v]) => <Commentable as="li" look="row" key={k} entity={SEES[k] ?? "block:policy.track"}><span>{v}</span><code>{k}</code></Commentable>)}</ul>
      </div>
    </section>
  );
}
