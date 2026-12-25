/** Every number of one layer, straight from the pipeline: its checks, its parameters, its parts. The tab "All numbers" on each slab. */
import { useMemo } from "react";
import { layerOf, type LayerId } from "../../data/layers";
import { withUnit } from "../../data/format";
import { useDesign } from "../../data/store";
import { sortChecks, type Entity } from "../../data/types";
import { ConfidenceMark, Explain, limitText, roomText, StatusMark } from "../../pair/bits";
import { TalkMark, useCommentable } from "../../pair/Commentable";
import { entityIndex, kindOf, walk } from "../../pair/entity";
import { JointStage } from "../../stage/JointStage";
import "./ledger.css";

const GROUPS: [string, string[]][] = [["What was asked for", ["Requirement"]], ["Chosen numbers", ["Parameter"]], ["Parts and boards", ["Part", "Board"]], ["Nets and wires", ["Net", "Wire", "Pin"]], ["Models, loops and plots", ["Block", "Signal", "Plot"]], ["Steps and files", ["Step", "File", "Element"]]];

function Row({ e, reach }: { e: Entity; reach: number }) {
  const { e: s, props } = useCommentable(e.id);
  return (
    <tr {...props}>
      <td><b style={{ fontWeight: 650 }}>{e.title}</b>{e.note && <span className="k-note led-note">{e.note}</span>}<span className="led-narrow"><ConfidenceMark confidence={e.confidence} source={e.source} /></span></td>
      <td className="n"><b>{e.value == null ? "" : withUnit(e.value, e.unit)}</b></td>
      <td><ConfidenceMark confidence={e.confidence} source={e.source} /></td>
      <td className="n k-note">{reach || ""}</td>
      <td className="led-mark"><TalkMark count={s.open} /></td>
    </tr>
  );
}
function CheckRow({ id }: { id: string }) {
  const { e, props } = useCommentable(id);
  // red is for a check that fails; a warning past its limit is amber, like its mark
  const c = e.check!, tone = c.status === "fail" ? "failed" : c.status === "warn" && c.margin != null && c.margin < 0 ? "warned" : "";
  return (
    <tr {...props}>
      <td><span className="led-check"><StatusMark status={c.status} bare /><span><b style={{ fontWeight: 650 }}>{c.title}</b>{c.margin != null && <span className={`led-narrow ${tone}`}>{roomText(c)}</span>}<span className="k-note led-note"><Explain c={c} /></span></span></span></td>
      <td className="n"><b>{withUnit(c.value, c.unit)}</b>{c.limit != null && <span className="k-note led-note">{limitText(c)}</span>}</td>
      <td className={tone || undefined}>{c.margin == null ? "" : roomText(c)}</td>
      <td className="led-mark"><TalkMark count={e.open} /></td>
    </tr>
  );
}

export function Ledger({ layer }: { layer: LayerId }) {
  const { manifest: m } = useDesign();
  const d = useMemo(() => {
    if (!m) return null;
    const idx = entityIndex(m), mine = m.entities.filter((e) => !e.id.startsWith("check:") && layerOf(e) === layer);
    return { checks: sortChecks(m.checks.filter((c) => layerOf(c) === layer)), reach: new Map(mine.map((e) => [e.id, walk(idx, e.id, "down").size])),
      groups: GROUPS.map(([t, ks]) => [t, mine.filter((e) => ks.includes(kindOf(e.id)))] as const).filter(([, es]) => es.length), solid: mine.filter((e) => /^(part|module|wire):/.test(e.id)).map((e) => e.id) };
  }, [m, layer]);
  if (!m || !d) return null;
  const none = !d.checks.length && !d.groups.length;
  return (
    <div className={`page led ${d.solid.length ? "with3d" : ""}`}>
      {d.solid.length > 0 && <div className="led-3d"><JointStage explode={0} focus={d.solid} controls={["explode", "zoom"]} label="The parts of this layer" /></div>}
      <div className="led-tables">
        {none && <div className="k-empty"><b>The pipeline has recorded nothing for this layer yet.</b></div>}
        {d.checks.length > 0 && <section className="k-section"><header><h2 className="k-h2">Checks</h2></header><div className="k-scroll"><table className="k-table led-c"><thead><tr><th>Check</th><th className="n">Result</th><th>Room left</th><th aria-label="Comments" /></tr></thead><tbody>{d.checks.map((c) => <CheckRow key={c.id} id={c.id} />)}</tbody></table></div></section>}
        {d.groups.map(([t, es]) => (
          <section className="k-section" key={t}><header><h2 className="k-h2">{t}</h2></header><div className="k-scroll"><table className="k-table led-e">
            <thead><tr><th>Name</th><th className="n">Value</th><th>How sure</th><th className="n">Leans on it</th><th aria-label="Comments" /></tr></thead><tbody>{es.map((e) => <Row key={e.id} e={e} reach={d.reach.get(e.id) ?? 0} />)}</tbody></table></div></section>
        ))}
      </div>
    </div>
  );
}
