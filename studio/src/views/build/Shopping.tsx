import { useCallback, useEffect, useMemo, useState } from "react";
import { Commentable, ConfidenceMark, money, num, plural, StatusMark, TalkMark, useCommentable, useDesign, withUnit } from "../../kit";
import type { Bom, BomLine } from "./types";

const GROUPS: [string, RegExp][] = [["Motor and boards", /^(motor|driver|mcu|module|buck|can)$/], ["Sensors", /encoder|sensor$/], ["Plugs and cables", /plug|connector|power_in|can_out|cable/], ["Small electronics and wire", /cap|tvs|schottky|diode|wire|resistor/], ["Bearings, pins and magnets", /bearing|magnet|dowel|pin/], ["Screws, nuts and inserts", /screw|insert|nut|washer/], ["Metal", /metal|sheet/]];
const groupOf = (c: string) => GROUPS.find(([, r]) => r.test(c))?.[0] ?? "Everything else";
const amount = (n: number, unit: string) => (unit === "each" || !unit ? String(n) : withUnit(n, unit));
/** A column that adds up shows its pence, all the way down. */
const pence = (x: number | null | undefined) => money(x, true);

/** What is already in the drawer. Kept in this browser per design, so it survives a new version of the joint. */
function useGot(design: string) {
  const key = `kn.got.${design}`, read = () => { try { return new Set<string>(JSON.parse(localStorage.getItem(key) || "[]")); } catch { return new Set<string>(); } };
  const [got, set] = useState(read);
  useEffect(() => { set(read()); }, [key]);
  const save = useCallback((n: Set<string>) => { try { localStorage.setItem(key, JSON.stringify([...n])); } catch { /* private window: stays on screen only */ } return n; }, [key]);
  return { got, toggle: (id: string) => set((p) => { const n = new Set(p); if (!n.delete(id)) n.add(id); return save(n); }), clear: () => set(save(new Set())) };
}

function Line({ l, got, toggle }: { l: BomLine; got: boolean; toggle: () => void }) {
  const { e, props } = useCommentable(l.used_in[0] ?? "file:bom.json"), hard = (l.risk ?? 0) >= 0.4 || !!l.stock_note && /out of stock|negative/i.test(l.stock_note);
  return (
    <tr {...props} data-got={got || undefined}>
      <td className="bu-tick"><button role="checkbox" aria-checked={got} aria-label={`${l.item}: got it`} onClick={toggle}><svg viewBox="0 0 14 14" aria-hidden="true"><path d="M2.5 7.5 5.5 10.5 11.5 3.5" /></svg></button></td>
      <td><b>{l.item}</b>{l.supplier && <span className="k-note bu-sup">{l.url ? <a className="k-link" href={l.url} target="_blank" rel="noreferrer">{l.supplier}</a> : l.supplier}</span>}
        {l.price_missing && <span className="bu-cav"><StatusMark status="unknown" label="No price known" /></span>}
        {l.stock_note && <span className="bu-cav">{hard && <StatusMark status="warn" label="Hard to get" />}<span className="k-note">{l.stock_note}</span></span>}</td>
      <td className="n"><b>{amount(l.buy_qty, l.unit)}</b>{l.spare_qty > 0 && <span className="k-note bu-sup">{amount(l.spare_qty, l.unit)} spare</span>}</td>
      <td className="n x">{pence(l.unit_price_gbp)}</td><td className="n"><b>{pence(l.line_gbp)}</b></td>
      <td className="x"><ConfidenceMark confidence={l.confidence as never} bare /></td><td className="bu-mark"><TalkMark count={e.open} /></td>
    </tr>
  );
}

const Head = ({ name, sum }: { name: string; sum: string }) => <tr className="bu-cat"><th colSpan={7}><span><b>{name}</b><span className="k-num">{sum}</span></span></th></tr>;

export function Shopping({ bom }: { bom: Bom }) {
  const { design } = useDesign(), { got, toggle, clear } = useGot(design);
  const groups = useMemo(() => { const m = new Map<string, BomLine[]>(); for (const l of bom.lines) { const g = groupOf(l.category); m.set(g, [...(m.get(g) ?? []), l]); } const order = [...GROUPS.map((g) => g[0]), "Everything else"]; return [...m].sort((a, b) => order.indexOf(a[0]) - order.indexOf(b[0])); }, [bom]);
  const t = bom.totals, key = (l: BomLine) => l.library_id || l.id, have = bom.lines.filter((l) => got.has(key(l))), left = bom.lines.filter((l) => !got.has(key(l))).reduce((a, l) => a + (l.line_gbp ?? 0), 0), spares = bom.spares_for_repair;
  return (
    <div className="bu-shop">
      <p className="bu-got" role="status">{have.length ? <><b>{have.length} of {bom.lines.length} lines ticked off</b>, {money(left)} of parts to go. <button className="k-link" onClick={clear}>Clear the ticks</button></> : "Tick off what you have. The ticks stay in this browser."}</p>
      {t.lines_without_price > 0 && <Commentable entity="check:bom.prices_known" className="bu-gap"><StatusMark status="unknown" label={`${plural(t.lines_without_price, "line")} without a price`} /><span className="k-note">Their cost is not in the total, and no price is ever guessed. {t.unpriced.slice(0, 6).join(", ")}{t.unpriced.length > 6 ? ` and ${t.unpriced.length - 6} more` : ""}.</span></Commentable>}
      <table className="k-table bu-table">
        <thead><tr><th aria-label="Got it" /><th>Part</th><th className="n">Buy</th><th className="n x">Each</th><th className="n">Line</th><th className="x" aria-label="How sure" /><th aria-label="Comments" /></tr></thead>
        {groups.map(([name, ls]) => <tbody key={name}><Head name={name} sum={ls.every((l) => l.line_gbp == null) ? "no price" : `${pence(ls.reduce((a, l) => a + (l.line_gbp ?? 0), 0))}${ls.some((l) => l.line_gbp == null) ? " and more" : ""}`} />{ls.map((l) => <Line key={l.id} l={l} got={got.has(key(l))} toggle={() => toggle(key(l))} />)}</tbody>)}
        {bom.filament.length > 0 && <tbody><Head name="Filament" sum={pence(t.filament_gbp)} />{bom.filament.map((f) => <FilRow key={f.material} f={f} got={got.has(`fil-${f.material}`)} toggle={() => toggle(`fil-${f.material}`)} />)}</tbody>}
      </table>
      <p className="k-note">Spares in the list: {bom.assumptions.spares}. Shipping and import VAT are not in the total.{bom.filament.some((f) => /estimate from sizing|sizing/i.test(f.source)) ? " Filament grams are the sizing estimate until the plates are sliced." : ""}</p>
      <div className="bu-two">
        {bom.measure_on_arrival.length > 0 && <section><h3 className="k-h3">Measure these when they arrive</h3><p className="k-note">The design rests on guesses here. Measure, write the number into the design and build it again.</p><ul className="bu-list">{bom.measure_on_arrival.map((m, i) => <li key={i}><b>{m.item}.</b> {m.what}</li>)}</ul></section>}
        {spares && spares.lines.length > 0 && <section><h3 className="k-h3">A drawer of spares, {money(spares.total_gbp)}</h3><p className="k-note">{spares.note}</p><table className="k-table"><tbody>{spares.lines.map((l) => <tr key={l.library_id}><td><b>{l.item}</b><span className="k-note bu-sup">{l.why}</span></td><td className="n">{l.qty}</td><td className="n">{pence(l.line_gbp)}</td></tr>)}</tbody></table></section>}
      </div>
    </div>
  );
}
function FilRow({ f, got, toggle }: { f: Bom["filament"][number]; got: boolean; toggle: () => void }) {
  const { e, props } = useCommentable("param:bom.filament_g");
  return <tr {...props} data-got={got || undefined}><td className="bu-tick"><button role="checkbox" aria-checked={got} aria-label={`${f.name}: got it`} onClick={toggle}><svg viewBox="0 0 14 14" aria-hidden="true"><path d="M2.5 7.5 5.5 10.5 11.5 3.5" /></svg></button></td><td><b>{f.name} filament</b><span className="k-note bu-sup">{f.note}</span></td><td className="n"><b>{num(f.buy_g)} g</b><span className="k-note bu-sup">{num(f.spare_g)} g spare</span></td><td className="n x">{pence(f.price_gbp_kg)} a kg</td><td className="n"><b>{pence(f.line_gbp)}</b></td><td className="x" /><td className="bu-mark"><TalkMark count={e.open} /></td></tr>;
}
