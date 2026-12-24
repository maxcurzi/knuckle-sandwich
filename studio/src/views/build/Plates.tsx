import { Commentable, fileUrl, hasFile, num, Plate as Paper, plural, StatusMark, useDesign } from "../../kit";
import { PlateShot } from "./PlateShot";
import type { Plate, PrintFile } from "./types";

const plain = (s: string) => { const t = s.replace(/^coupon_/, "").replace(/_/g, " "); return t.charAt(0).toUpperCase() + t.slice(1); };
/** "planet_1, planet_2, planet_3" reads better as "3 × Planet" */
function partsLine(p: Plate) {
  const m = new Map<string, number>(); for (const x of p.parts) { const k = plain(x.label.replace(/(_\d+)+$/, "")); m.set(k, (m.get(k) ?? 0) + 1); }
  return [...m].map(([k, n]) => (n > 1 ? `${n} × ${k.toLowerCase()}` : k.toLowerCase())).join(", ");
}

function PlateCard({ p, kind, what }: { p: Plate; kind: "coupon" | "spares" | ""; what?: string }) {
  const { manifest: m } = useDesign(), has = (n: string) => hasFile(m, n) || hasFile(m, n.split("/").pop()!);
  return (
    <Commentable as="article" entity={`file:plate_${String(p.index).padStart(2, "0")}`} className="bu-plate">
      <div className="bu-pic">{m && has(p.thumbnail) ? <PlateShot src={fileUrl(m, p.thumbnail)} label={`Plate ${p.index}: ${partsLine(p)}`} /> : <div className="bu-shot" />}
        {kind && <Paper role="tag" as="span" seed={kind} className="bu-tag">{kind === "coupon" ? "Print this first" : "Spares, not needed to build"}</Paper>}</div>
      <h3 className="k-h2">{kind === "coupon" ? "Fit test" : kind === "spares" ? "Spares" : `Plate ${p.index}`}</h3>
      <dl className="bu-pfacts"><div><dt>Time</dt><dd>{p.time_text}</dd></div><div><dt>{p.material}</dt><dd>{num(p.grams)} g</dd></div><div><dt>Layer</dt><dd>{p.layer_height_mm} mm</dd></div></dl>
      <p>{(what || partsLine(p)).replace(/^./, (c) => c.toUpperCase())}.</p>
      <p className="k-note">{p.bed_type}, bed {p.bed_temp_c} °C, {/* no plastic flows at 75 °C: a number like that is a mistake in the file, not an instruction */ p.nozzle_temp_c > 150 ? `nozzle ${p.nozzle_temp_c} °C, ` : ""}{p.infill_pattern} infill.</p>
      {p.validated ? <StatusMark status="pass" label="Passed the printer safety check" /> : <StatusMark status="unknown" label="Not checked for the printer" />}
      {p.slicer_warning && <p className="bu-mind"><StatusMark status="warn" bare /><span>{p.slicer_warning}</span></p>}
      <div className="bu-dl">{has(p.file) && <a className="k-btn small solid" href={fileUrl(m!, p.file)} download>Sliced file</a>}{has(p.project) && <a className="k-btn small" href={fileUrl(m!, p.project)} download>Project</a>}</div>
      <details><summary>How each part lies</summary><ul className="bu-list">{p.parts.map((x, i) => <li key={i}><b>{plain(x.label)}.</b> <span className="k-note">{x.orientation}{x.grams_estimate ? `, about ${num(x.grams_estimate)} g` : ""}{x.notes?.length ? `. ${x.notes.join(" ")}` : ""}</span></li>)}</ul></details>
    </Commentable>
  );
}

const sizes = (v: unknown) => (Array.isArray(v) ? (v as unknown[]).map((x) => (Array.isArray(x) ? x.join(", ") : String(x))).join(Array.isArray(v[0]) ? " and " : ", ") : "");
export function Plates({ print }: { print: PrintFile }) {
  const extra = new Set(print.spares?.plates ?? []), first = print.coupon.plate, rank = (p: Plate) => (p.index === first ? -1 : extra.has(p.index) ? 99 : p.index), plates = [...print.plates].sort((a, b) => rank(a) - rank(b));
  return (
    <div className="bu-plates">
      <p className="k-prose">{Object.entries(print.totals.grams_by_material).map(([m, g]) => `${num(g)} g of ${m}`).join(" and ")}. Print the fit test first: it takes {plates.find((p) => p.index === first)?.time_text ?? "a little time"} and tells you which sizes your printer needs, before you spend {print.totals.time_text} on the real parts.</p>
      <div className="bu-grid">{plates.map((p) => <PlateCard key={p.index} p={p} kind={p.index === first ? "coupon" : extra.has(p.index) ? "spares" : ""} what={p.index === first ? [...new Set(print.coupon.tests.map((t) => t.feature.replace(/ (for|between|hole|\(|,|\d).*$/, "").replace(/^(gear pair) .*/, "$1s")))].join(", ") : undefined} />)}</div>
      <h3 className="k-h3">Reading the fit test</h3><p className="k-note">{print.coupon.how}</p>
      <div className="k-scroll"><table className="k-table bu-coupon"><thead><tr><th>Feature</th><th>What to do and look for</th><th>Pick</th></tr></thead><tbody>{print.coupon.tests.map((t) => <tr key={t.id}><td><b>{t.feature}</b>{Array.isArray(t.sizes_mm) && t.sizes_mm.length > 0 && <span className="k-note bu-sup">{sizes(t.sizes_mm)} mm</span>}</td><td>{t.look_for}</td><td>{t.use}<span className="k-id bu-sup">sets {t.sets}</span></td></tr>)}</tbody></table></div>
      {print.warnings.map((w, i) => <p key={i} className="bu-mind"><StatusMark status="warn" bare /><span>{w}</span></p>)}
      <p className="k-note">{plural(print.totals.plates, "plate")} for the joint, sliced with {print.slicer} for the {print.printer}. Times and weights are the slicer's.</p>
    </div>
  );
}
