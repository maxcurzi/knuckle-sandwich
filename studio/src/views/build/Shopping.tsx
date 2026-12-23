import { useMemo } from "react";
import { Commentable, ConfidenceMark, num, plural, StatusMark, TalkMark, useCommentable, withUnit, type Requirements } from "../../kit";
import type { Bom, BomLine } from "./types";

const CAT: Record<string, string> = { motor: "Motor", driver: "Driver", mcu: "Microcontroller", module: "Boards and modules", bearing: "Bearings", screw: "Screws", insert: "Heat-set inserts", magnet: "Magnets", dowel: "Pins", wire: "Wire", encoder: "Sensors", connector: "Connectors", other: "Other" };
const risk = (r?: number) => (r == null ? null : r >= 0.7 ? "fail" : r >= 0.4 ? "warn" : null);

function Line({ l }: { l: BomLine }) {
  const { e, props } = useCommentable(l.used_in[0] ?? "file:bom.json");
  const r = risk(l.risk);
  return (
    <tr {...props} className={l.price_missing ? "bu-nop" : ""}>
      <td><b style={{ fontWeight: 650 }}>{l.item}</b>{l.supplier && <span className="k-note bu-sup">{l.url ? <a className="k-link" href={l.url} target="_blank" rel="noreferrer">{l.supplier}</a> : l.supplier}</span>}
        {(r || l.price_missing) && <span className="bu-cav">{l.price_missing ? <StatusMark status="unknown" label="no price known" /> : <StatusMark status={r!} label={r === "fail" ? "stock risk" : "check stock"} />}{l.stock_note && <span className="k-note"> {l.stock_note}</span>}</span>}
        {!r && !l.price_missing && l.stock_note && <span className="k-note bu-sup">{l.stock_note}</span>}</td>
      <td className="n"><b>{l.buy_qty}</b>{l.spare_qty > 0 && <span className="k-note"> ({l.qty} + {l.spare_qty} spare)</span>}</td>
      <td className="n">{l.unit_price_gbp == null ? "?" : withUnit(l.unit_price_gbp, "GBP")}</td>
      <td className="n"><b>{l.line_gbp == null ? "?" : withUnit(l.line_gbp, "GBP")}</b></td>
      <td><ConfidenceMark confidence={l.confidence as never} bare /></td><td className="bu-mark"><TalkMark count={e.open} /></td>
    </tr>
  );
}

export function Shopping({ bom, req }: { bom: Bom; req: Requirements | undefined }) {
  const groups = useMemo(() => { const m = new Map<string, BomLine[]>(); for (const l of bom.lines) { const a = m.get(l.category) ?? []; a.push(l); m.set(l.category, a); } return [...m]; }, [bom]);
  const t = bom.totals, over = req ? t.total_gbp > req.bom_max_gbp : false;
  return (
    <div className="bu-shop">
      <div className="bu-total">
        <Commentable entity="check:bom.total" className="bu-big"><span className="k-note">To buy, with spares and filament</span><b className="k-num">{withUnit(t.total_gbp, "GBP")}</b>
          <span className="k-note">{req ? `${over ? "Over" : "Under"} your ${withUnit(req.bom_max_gbp, "GBP")} budget. ` : ""}Shipping and import VAT are not in it.</span></Commentable>
        {t.lines_without_price > 0 && <Commentable entity="check:bom.prices_known" className="bu-gap"><StatusMark status="warn" label={`${plural(t.lines_without_price, "line")} without a price`} /><span className="k-note">Their cost is not in the total, and no price is ever guessed. {t.unpriced.slice(0, 6).join(", ")}{t.unpriced.length > 6 ? ` and ${t.unpriced.length - 6} more` : ""}.</span></Commentable>}
        {t.shipping_note && <p className="k-note">{t.shipping_note}</p>}
      </div>
      <div className="k-scroll"><table className="k-table bu-table">
        <thead><tr><th>Part</th><th className="n">Buy</th><th className="n">Each</th><th className="n">Line</th><th aria-label="How sure" /><th aria-label="Comments" /></tr></thead>
        {groups.map(([cat, ls]) => (
          <tbody key={cat}><tr className="bu-cat"><th colSpan={4}>{CAT[cat] ?? (cat.charAt(0).toUpperCase() + cat.slice(1).replace(/_/g, " "))}</th><th colSpan={2} className="n k-num">{ls.every((l) => l.line_gbp == null) ? "no price" : `${withUnit(ls.reduce((a, l) => a + (l.line_gbp ?? 0), 0), "GBP")}${ls.some((l) => l.line_gbp == null) ? " +" : ""}`}</th></tr>{ls.map((l) => <Line key={l.id} l={l} />)}</tbody>
        ))}
        {bom.filament.length > 0 && <tbody><tr className="bu-cat"><th colSpan={4}>Filament</th><th colSpan={2} className="n k-num">{withUnit(t.filament_gbp, "GBP")}</th></tr>
          {bom.filament.map((f) => <FilRow key={f.material} f={f} />)}</tbody>}
      </table></div>
      <p className="k-note">{bom.assumptions.spares}. {bom.assumptions.prices}.</p>
      {bom.filament.some((f) => /estimate/i.test(f.source)) && <p className="k-note">Filament grams are the sizing estimate until the print step has sliced the plates.</p>}
      {bom.stock_caveats.length > 0 && <div className="bu-notes"><h3 className="k-h3">Stock and delivery</h3><ul>{bom.stock_caveats.map((c) => <li key={c.library_id}><b>{c.item}.</b> <span className="k-note">{c.note}</span></li>)}</ul></div>}
      {bom.measure_on_arrival.length > 0 && <div className="bu-notes"><h3 className="k-h3">Measure when it arrives</h3><p className="k-note">The design rests on guesses here. Measure, write the number into the design and rebuild.</p><ul>{bom.measure_on_arrival.map((m, i) => <li key={i}><b>{m.item}.</b> {m.what}</li>)}</ul></div>}
    </div>
  );
}
function FilRow({ f }: { f: Bom["filament"][number] }) {
  const { e, props } = useCommentable("param:bom.filament_g");
  return <tr {...props}><td><b style={{ fontWeight: 650 }}>{f.name} filament</b><span className="k-note bu-sup">{f.note}</span></td><td className="n"><b>{num(f.buy_g)} g</b><span className="k-note"> ({num(f.grams)} + {num(f.spare_g)} spare)</span></td><td className="n">{withUnit(f.price_gbp_kg, "GBP")}/kg</td><td className="n"><b>{withUnit(f.line_gbp, "GBP")}</b></td><td /><td className="bu-mark"><TalkMark count={e.open} /></td></tr>;
}
