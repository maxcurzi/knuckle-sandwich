import { Bars, CheckMargins, Commentable, num, plural, StatusMark, useCommentable, TalkMark, withUnit, type Check, type DesignPoint, type Requirements } from "../../kit";
import type { MechFile } from "./types";

const clean = (s: string) => s.replace(/part:/g, "").replace(/_/g, " ");

export function Interference({ m, checks }: { m: MechFile | undefined; checks: Check[] }) {
  const i = m?.interference;
  if (!m || !i || !(i.poses > 0) || !i.pairs_overlapping) return <div className="k-empty"><StatusMark status="unknown" label="Not known yet" /><b>Nobody has looked for collisions in this version.</b><span className="k-note">The mechanics step checks every pair of parts at several motor angles and writes it to mechanics.json.</span></div>;
  const over = Object.entries(i.pairs_overlapping ?? {}), fits = Object.entries(i.press_fits_mm3 ?? {});
  const gaps = Object.entries(m.min_gap_mm ?? {}).sort((a, b) => a[1] - b[1]), ways = m.insertion ?? [], known = ways.some((x) => x.between.some(Boolean));
  return (
    <>
      <Commentable entity="check:mechanics.interference" className="me-verdict">
        {over.length === 0 ? <><StatusMark status="pass" label="No parts collide" /><span>in {plural(i.poses, "motor angle")}, looked at on the exported shapes.{Number.isFinite(i.noise_mm3) && ` Overlaps below ${i.noise_mm3} mm³ are noise.`}</span></> : <><StatusMark status="fail" label={`${plural(over.length, "pair")} collide`} /><ul>{over.map(([k, v]) => <li key={k}><b>{clean(k)}</b> overlap by {num(v)} mm³</li>)}</ul></>}
      </Commentable>
      <div className="me-two">
        {gaps.length > 0 && <div><h3 className="k-h3">Closest approach</h3><table className="k-table"><thead><tr><th>Between</th><th className="n">Smallest gap</th></tr></thead><tbody>{gaps.map(([k, v]) => <GapRow key={k} name={k} v={v} />)}</tbody></table>
          {fits.length > 0 && <p className="k-note">Pressed together on purpose: {fits.map(([k, v]) => `${clean(k)} (${num(v)} mm³)`).join("; ")}.</p>}</div>}
        {ways.length > 0 && <div><h3 className="k-h3">Can it be put together?</h3><table className="k-table"><thead><tr><th>Moved into place</th>{known && <th className="x">Between</th>}<th className="n">Worst overlap on the way</th></tr></thead><tbody>{ways.map((x) => <tr key={x.name}><td>{x.name}</td>{known && <td className="k-note x">{x.between.filter(Boolean).map(clean).join(" and ")}</td>}<td className="n">{x.worst_mm3 === 0 ? "none" : `${num(x.worst_mm3)} mm³`}</td></tr>)}</tbody></table></div>}
      </div>
      <CheckMargins checks={checks} empty="" />
    </>
  );
}
function GapRow({ name, v }: { name: string; v: number }) {
  const { e, props } = useCommentable("check:mechanics.mesh_gap");
  return <tr {...props}><td>{clean(name).replace("-", " and ")}</td><td className="n">{withUnit(v, "mm")}<TalkMark count={e.open} /></td></tr>;
}

const PLAY: Record<string, string> = { sun_mesh_deg: "Sun and planet mesh alone", ring_mesh_deg: "Planet and ring mesh alone", lobe_deg: "Lobes", hole_deg: "Pin holes" };
export function Backlash({ m, size, req, checks }: { m: MechFile | undefined; size: DesignPoint; req: Requirements | undefined; checks: Check[] }) {
  const fresh = m?.backlash_deg ?? size.predicted.backlash_deg, worn = size.predicted.backlash_worn_deg, lim = req?.backlash_max_deg;
  const bars = [{ name: "New, from the exact tooth outlines", value: fresh, limit: lim, entity: "check:mechanics.backlash" }, ...(worn != null ? [{ name: "Worn, estimate from printed gearboxes in papers", value: worn, limit: lim, entity: "req:backlash_max_deg", quiet: true }] : [])].filter((b) => b.value != null) as { name: string; value: number; limit?: number; entity: string; quiet?: boolean }[];
  const parts = Object.entries(m?.backlash ?? {}).filter(([k]) => k !== "play_deg");
  return (
    <>
      {bars.length ? <Bars bars={bars} unit="deg" max={Math.max(lim ?? 0, ...bars.map((b) => b.value)) * 1.1} /> : <p className="k-note">No play figure yet.</p>}
      {lim != null && <p className="k-note">The tick is what you asked for: at most {withUnit(lim, "deg")} at the output.</p>}
      {lim != null && worn != null && worn > lim && <p className="me-wear"><StatusMark status="warn" label="Wear" /><span>Worn gears may have more play than you asked for. Nobody has worn out these gears yet, so this is a guess.</span></p>}
      {(parts.length > 0 || m?.transmission_error_arcmin != null) && <dl className="me-facts">
        {parts.map(([k, v]) => <div key={k}><dt>{PLAY[k] ?? k.replace(/_deg$/, "").replace(/_/g, " ")}</dt><dd>{withUnit(v, "deg")}</dd></div>)}
      </dl>}
      <CheckMargins checks={checks} empty="" />
    </>
  );
}
