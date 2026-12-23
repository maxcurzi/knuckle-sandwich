import { Bars, CheckLine, Commentable, num, plural, StatusMark, useCommentable, TalkMark, withUnit, type Check, type DesignPoint, type Requirements } from "../../kit";
import type { MechFile, StressFile } from "./types";

const clean = (s: string) => s.replace(/part:/g, "").replace(/_/g, " ");

export function Interference({ m, checks }: { m: MechFile | undefined; checks: Check[] }) {
  const i = m?.interference;
  if (!m || !i) return <div className="k-empty"><b>Interference has not been worked out yet.</b><span className="k-note">The mechanics step checks every pair of parts at several motor angles and writes it to mechanics.json.</span></div>;
  const over = Object.entries(i.pairs_overlapping ?? {}), fits = Object.entries(i.press_fits_mm3 ?? {});
  const gaps = Object.entries(m.min_gap_mm ?? {}).sort((a, b) => a[1] - b[1]);
  return (
    <div className="me-interf">
      <Commentable entity="check:mechanics.interference" className="me-verdict">
        {over.length === 0 ? <><StatusMark status="pass" label="No parts collide" /><span> in {plural(i.poses, "motor angle")}, from the exported shapes. Overlaps below {i.noise_mm3} mm³ count as noise.</span></> : <><StatusMark status="fail" label={`${plural(over.length, "pair")} collide`} /><ul>{over.map(([k, v]) => <li key={k}><b>{clean(k)}</b> overlap by {num(v)} mm³</li>)}</ul></>}
      </Commentable>
      {fits.length > 0 && <p className="k-note">Press fits, on purpose: {fits.map(([k, v]) => `${clean(k)} (${num(v)} mm³)`).join("; ")}.</p>}
      {gaps.length > 0 && <div className="k-scroll"><table className="k-table"><thead><tr><th>Closest approach</th><th className="n">Smallest gap</th></tr></thead><tbody>{gaps.map(([k, v]) => <GapRow key={k} name={k} v={v} />)}</tbody></table></div>}
      {m.insertion && m.insertion.length > 0 && <>
        <h3 className="k-h3">Can it be put together?</h3>
        <div className="k-scroll"><table className="k-table"><thead><tr><th>Step</th><th>Between</th><th className="n">Worst overlap on the way in</th></tr></thead><tbody>{m.insertion.map((x) => <tr key={x.name}><td>{x.name}</td><td className="k-note">{x.between.map(clean).join(" and ")}</td><td className="n">{num(x.worst_mm3)} mm³</td></tr>)}</tbody></table></div>
      </>}
      {checks.map((c) => <CheckLine key={c.id} c={c} />)}
    </div>
  );
}
function GapRow({ name, v }: { name: string; v: number }) {
  const { e, props } = useCommentable("check:mechanics.mesh_gap");
  return <tr {...props}><td>{clean(name)}</td><td className="n">{withUnit(v, "mm")}<TalkMark count={e.open} /></td></tr>;
}

export function Backlash({ m, size, req, checks }: { m: MechFile | undefined; size: DesignPoint; req: Requirements | undefined; checks: Check[] }) {
  const fresh = m?.backlash_deg ?? size.predicted.backlash_deg, worn = size.predicted.backlash_worn_deg, lim = req?.backlash_max_deg;
  const bars = [{ name: "New, from the exact tooth outlines", value: fresh, limit: lim, entity: "check:mechanics.backlash" }, ...(worn != null ? [{ name: "Worn, estimate from printed gearboxes in the literature", value: worn, limit: lim, entity: "req:backlash_max_deg", quiet: true }] : [])].filter((b) => b.value != null) as { name: string; value: number; limit?: number; entity: string; quiet?: boolean }[];
  return (
    <div className="me-back">
      {bars.length ? <Bars bars={bars} unit="deg" max={Math.max(lim ?? 0, ...bars.map((b) => b.value)) * 1.1} /> : <p className="k-note">No play figure yet.</p>}
      {lim != null && <p className="k-note">The tick is what you asked for: at most {withUnit(lim, "deg")} at the output.</p>}
      <dl className="me-facts">
        {m?.backlash && Object.entries(m.backlash).filter(([k]) => k !== "play_deg").map(([k, v]) => <div key={k}><dt>{k === "sun_mesh_deg" ? "Sun and planet mesh" : k === "ring_mesh_deg" ? "Planet and ring mesh" : k === "lobe_deg" ? "Lobes" : k === "hole_deg" ? "Pin holes" : k.replace(/_/g, " ")}</dt><dd>{withUnit(v, "deg")}</dd></div>)}
        {m?.transmission_error_arcmin != null && <Commentable entity="check:mechanics.transmission_error" look="inline" as="div"><dt>Transmission error</dt><dd>{withUnit(m.transmission_error_arcmin, "arcmin")}</dd></Commentable>}
      </dl>
      {checks.map((c) => <CheckLine key={c.id} c={c} />)}
    </div>
  );
}

export function StressTable({ s, checks }: { s: StressFile | undefined; checks: Check[] }) {
  return (
    <div className="me-stress">
      {s && s.required_safety_factors && <p className="k-note">Safety factor needed: {Object.entries(s.required_safety_factors).map(([k, v]) => `${k.replace(/_/g, " ")} ${v}`).join(", ")}. Plastic creeps, so the factors are generous.</p>}
      {checks.map((c) => <CheckLine key={c.id} c={c} />)}
      {!checks.length && <div className="k-empty"><b>No stress checks yet.</b><span className="k-note">The stress step runs the finite-element solver on the output carrier and the weakest gear.</span></div>}
    </div>
  );
}
