/** What to buy, with prices. Every line can be ticked off; the ticks stay in this browser. */
import { useCallback, useEffect, useMemo, useState } from "react";
import { ConfidenceMark, fileUrl, hasFile, money, num, plural, StatusMark, TalkMark, useCommentable, type Manifest } from "../../kit";
import type { Bom, BomLine } from "./types";

const KINDS: [string, string][] = [["module", "Boards and modules"], ["bought", "Bought parts"], ["fastener", "Screws, nuts and washers"], ["wire", "Wire and tube"], ["made for you", "Made for you by a shop"]];
/** A column that adds up shows its pence, all the way down. */
const pence = (x: number | null | undefined) => (x == null ? "–" : money(x, true));

function useGot(design: string) {
  const key = `kn.got.${design}`, read = () => { try { return new Set<string>(JSON.parse(localStorage.getItem(key) || "[]")); } catch { return new Set<string>(); } };
  const [got, set] = useState(read);
  useEffect(() => { set(read()); }, [key]);
  const save = useCallback((n: Set<string>) => { try { localStorage.setItem(key, JSON.stringify([...n])); } catch { /* private window: stays on screen only */ } return n; }, [key]);
  return { got, toggle: (id: string) => set((p) => { const n = new Set(p); if (!n.delete(id)) n.add(id); return save(n); }), clear: () => set(save(new Set())) };
}
const Tick = ({ on, name, press }: { on: boolean; name: string; press: () => void }) => <td className="mk-tick"><button role="checkbox" aria-checked={on} aria-label={`${name}: got it`} onClick={press}><svg viewBox="0 0 14 14" aria-hidden="true"><path d="M2.5 7.5 5.5 10.5 11.5 3.5" /></svg></button></td>;

export function Buy({ bom, m }: { bom: Bom; m: Manifest }) {
  const { got, toggle, clear } = useGot(m.design), t = bom.totals;
  const groups = useMemo(() => { const g = new Map<string, BomLine[]>(); for (const l of bom.lines) g.set(l.category, [...(g.get(l.category) ?? []), l]); const at = (k: string) => { const i = KINDS.findIndex((x) => x[0] === k); return i < 0 ? 99 : i; }; return [...g].sort((a, b) => at(a[0]) - at(b[0])); }, [bom]);
  const all = [...bom.lines.map((l) => ({ id: l.id, cost: l.line_gbp })), ...bom.filament.map((f) => ({ id: `stuff-${f.material}`, cost: f.line_gbp }))], have = all.filter((x) => got.has(x.id)), left = all.filter((x) => !got.has(x.id)).reduce((a, x) => a + (x.cost ?? 0), 0);
  return (
    <div className="mk-buy">
      <p className="mk-got" role="status">{have.length ? <><b>{have.length} of {all.length} ticked off</b>, {money(left)} to go. <button className="k-link" onClick={clear}>Clear the ticks</button></> : "Tick off what you have. The ticks stay in this browser."}</p>
      {t.lines_without_price > 0 && <p className="op-mind"><StatusMark status="unknown" bare /><span><b>{plural(t.lines_without_price, "part")} without a price:</b> {t.unpriced.join(", ")}. Not in the total, and no price is ever guessed.</span></p>}
      <table className="k-table mk-table">
        <thead><tr><th aria-label="Got it" /><th>What</th><th className="n">How many</th><th className="n x">Each</th><th className="n">Together</th></tr></thead>
        {groups.map(([k, ls]) => <tbody key={k}><tr className="mk-cat"><th colSpan={5}>{KINDS.find((x) => x[0] === k)?.[1] ?? k.charAt(0).toUpperCase() + k.slice(1)}</th></tr>{ls.map((l) => <Line key={l.id} l={l} on={got.has(l.id)} press={() => toggle(l.id)} />)}</tbody>)}
        {bom.filament.length > 0 && <tbody><tr className="mk-cat"><th colSpan={5}>Material</th></tr>{bom.filament.map((f) => { const id = `stuff-${f.material}`; return (
          <tr key={id} data-got={got.has(id) || undefined}><Tick on={got.has(id)} name={f.name} press={() => toggle(id)} /><td><b>{f.name}</b><span className="k-note mk-under">{f.note.charAt(0).toUpperCase() + f.note.slice(1)}</span></td><td className="n"><b>{num(f.buy_g)} g</b>{f.spare_g > 0 && <span className="k-note mk-under">{num(f.spare_g)} g spare</span>}</td><td className="n x">{money(f.price_gbp_kg)}<span className="k-note mk-under">a kilogram</span></td><td className="n"><b>{pence(f.line_gbp)}</b></td></tr>); })}</tbody>}
        <tfoot><tr><td /><td><b>Together</b><span className="k-note mk-under">{t.shipping_note || "Postage is not included."}</span></td><td /><td className="x" /><td className="n mk-sum">{pence(t.total_gbp)}</td></tr></tfoot>
      </table>
      {hasFile(m, "bom.csv") && <p className="k-note"><a className="k-link" href={fileUrl(m, "bom.csv")} download="bom.csv">The list as a table</a> for a spreadsheet.</p>}
    </div>
  );
}
function Line({ l, on, press }: { l: BomLine; on: boolean; press: () => void }) {
  const { e, props } = useCommentable(l.used_in[0] ?? l.id);
  return (
    <tr {...props} data-got={on || undefined}><Tick on={on} name={l.item} press={press} />
      <td><b>{l.item}</b><span className="mk-facts">{l.supplier && (l.url ? <a className="k-link k-note" href={l.url} target="_blank" rel="noreferrer">{l.supplier}</a> : <span className="k-note">{l.supplier}</span>)}{l.price_missing ? <StatusMark status="unknown" label="No price known" /> : (l.confidence === "estimate" || l.confidence === "unknown") && <ConfidenceMark confidence={l.confidence} />}<TalkMark count={e.open} /></span>{l.note && <span className="k-note mk-under">{l.note}</span>}</td>
      <td className="n"><b>{l.unit ? `${num(l.buy_qty)} ${l.unit}` : num(l.buy_qty)}</b>{l.spare_qty > 0 && <span className="k-note mk-under">{num(l.spare_qty)} spare</span>}</td><td className="n x">{pence(l.unit_price_gbp)}</td><td className="n"><b>{pence(l.line_gbp)}</b></td></tr>
  );
}
