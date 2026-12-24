import { useState } from "react";
import { act, api, ConfidenceMark, TalkMark, useCommentable, useDesign, useMode, READ_ONLY, withUnit, type Entity } from "../../kit";

const GROUPS: [string, RegExp][] = [["Gear geometry", /^param:reducer\./], ["Materials", /^param:material\./], ["Friction", /^param:friction\./], ["Bearings", /^param:bearing\./], ["Motor and driver", /^param:(motor|driver|mcu)(\.|$)/]];

function Row({ e }: { e: Entity }) {
  const { props, e: s } = useCommentable(e.id);
  const { design } = useDesign(), live = useMode() === "live";
  const num = typeof e.value === "number";
  const [v, setV] = useState("");
  const go = () => { const x = Number(v); if (Number.isFinite(x) && v !== "") void act(() => api.build(design, { [e.id]: x }), `Building a version with ${e.title.toLowerCase()} at ${x}. It will appear next to this one.`); };
  return (
    <tr {...props}>
      <td><b style={{ fontWeight: 650 }}>{e.title}</b>{e.note && <span className="k-note me-pnote">{e.note}</span>}</td>
      <td className="n"><b>{e.value == null ? "" : withUnit(e.value, e.unit)}</b></td>
      <td><ConfidenceMark confidence={e.confidence} source={e.source} /></td>
      <td className="me-try" onClick={(ev) => ev.stopPropagation()}>
        {num && e.id.startsWith("param:reducer.") && <form onSubmit={(ev) => { ev.preventDefault(); go(); }}><input className="me-in" inputMode="decimal" aria-label={`New value for ${e.title}`} placeholder="try" value={v} onChange={(ev) => setV(ev.target.value)} />
          <button className="k-btn small" disabled={!live || v === ""} title={live ? "Build a new version with this value" : READ_ONLY}>Try</button></form>}
      </td>
      <td className="me-mark"><TalkMark count={s.open} /></td>
    </tr>
  );
}

/** Materials and geometry as the pipeline describes them: titles, values and how sure we are come straight from the manifest. */
export function Params({ entities }: { entities: Entity[] }) {
  const groups = GROUPS.map(([t, re]) => [t, entities.filter((e) => re.test(e.id))] as const).filter(([, es]) => es.length);
  return (
    <div className="me-params">{groups.map(([t, es]) => (
      <div key={t}><h3 className="k-h3">{t}</h3><div className="k-scroll"><table className="k-table"><thead><tr><th>Name</th><th className="n">Value</th><th>How sure</th><th aria-label="Try another value">Try another</th><th aria-label="Comments" /></tr></thead><tbody>{es.map((e) => <Row key={e.id} e={e} />)}</tbody></table></div></div>
    ))}</div>
  );
}
