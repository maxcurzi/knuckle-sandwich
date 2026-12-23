import { Commentable, fileUrl, hasFile, num, plural, useDesign, withUnit } from "../../kit";
import type { Plate, PrintFile } from "./types";

function PlateCard({ p, first, coupon }: { p: Plate; first: boolean; coupon: PrintFile["coupon"] }) {
  const { manifest } = useDesign();
  const has = (n: string) => !!manifest && hasFile(manifest, n.split("/").pop()!) || (!!manifest && hasFile(manifest, n));
  const isCoupon = p.index === coupon.plate;
  return (
    <Commentable as="article" entity={`file:plate_${String(p.index).padStart(2, "0")}`} className={`bu-plate ${isCoupon ? "coupon" : ""}`}>
      {manifest && has(p.thumbnail) && <img src={fileUrl(manifest, p.thumbnail)} alt={`Plate ${p.index}: ${p.parts.map((x) => x.label).join(", ")}`} loading="lazy" />}
      <div className="bu-pbody">
        <h3 className="k-h3">{isCoupon ? "Fit-test coupon" : `Plate ${p.index}`}<span className="bu-badge">{p.material}</span>{first && <span className="bu-badge bu-first">Print this first</span>}</h3>
        <dl className="bu-pfacts"><div><dt>Print time</dt><dd>{p.time_text}</dd></div><div><dt>Filament</dt><dd>{num(p.grams)} g</dd></div><div><dt>Layers</dt><dd>{p.layer_height_mm} mm</dd></div><div><dt>Nozzle, bed</dt><dd>{p.nozzle_temp_c}, {p.bed_temp_c} °C</dd></div></dl>
        <p className="k-note">{p.bed_type}, {p.infill_pattern} infill. {p.validated ? "Passed the printer-safety check." : "Not checked."} {p.slicer_warning}</p>
        <details><summary>{plural(p.parts.length, "part")} on this plate</summary>
          <ul className="bu-parts">{p.parts.map((x, i) => <li key={i}><b>{x.label}</b> <span className="k-note">{x.orientation}{x.grams_estimate ? `, about ${x.grams_estimate} g` : ""}{x.notes?.length ? `. ${x.notes.join(" ")}` : ""}</span></li>)}</ul></details>
        <div className="bu-dl">{has(p.file) && <a className="k-btn small solid" href={fileUrl(manifest!, p.file)} download>Sliced file (.gcode.3mf)</a>}{has(p.project) && <a className="k-btn small" href={fileUrl(manifest!, p.project)} download>Project (.3mf)</a>}</div>
      </div>
    </Commentable>
  );
}

export function Plates({ print }: { print: PrintFile }) {
  const plates = [...print.plates].sort((a, b) => (a.index === print.coupon.plate ? -1 : b.index === print.coupon.plate ? 1 : a.index - b.index));
  return (
    <div className="bu-plates">
      <p className="k-lead">{plural(print.totals.plates, "plate")}, {print.totals.time_text} of printing, {Object.entries(print.totals.grams_by_material).map(([m, g]) => `${num(g)} g of ${m}`).join(" and ")}. Print the coupon first: it costs {plates.find((p) => p.index === print.coupon.plate)?.time_text ?? "little time"} and tells you which sizes this printer needs before you spend a day on the real parts.</p>
      <div className="bu-grid">{plates.map((p) => <PlateCard key={p.index} p={p} first={p.index === print.coupon.plate} coupon={print.coupon} />)}</div>
      <details className="bu-coupon" open><summary><b>What to look for on the coupon</b></summary>
        <p className="k-note">{print.coupon.how}</p>
        <ol>{print.coupon.tests.map((t) => <li key={t.id}><Commentable entity={`file:plate_${String(print.coupon.plate).padStart(2, "0")}`} look="row" as="div"><b>{t.feature}</b><br /><span>{t.look_for}</span><br /><span className="k-note">Pick: {t.use}. Corrects <code>{t.sets}</code>{Array.isArray(t.sizes_mm) ? ` (sizes ${withUnit((t.sizes_mm as unknown[]).flat().join(", "), "mm")})` : ""}.</span></Commentable></li>)}</ol>
      </details>
      {print.warnings.length > 0 && <ul className="bu-warn">{print.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>}
    </div>
  );
}
