/** The shopping list: what, how many, what it costs, where, and what the cheaper choice takes away. */
import { useMemo, useRef, useState } from "react";
import { Commentable, money, num, plainly, plural, type Shopping } from "../../kit";
import { filaments, weigh } from "./Filament";
import { useTicks } from "./keep";
import { listed, type Sheet } from "./parts";

type Row = Shopping["rows"][number];
/** the part of the robot a line of the list becomes; the rest is talked about as the whole sum */
const PART: [RegExp, string][] = [[/spindle servo/i, "screw_motor"], [/corkscrew weeder/i, "coil"], [/lift servo/i, "lift_motors_1"], [/small servo/i, "drive_1"], [/Pi Zero/i, "pi"], [/camera/i, "eye"], [/receiver/i, "rtk"], [/antenna/i, "antenna"], [/range sensor/i, "range_r"], [/ESP32/i, "motor_board"], [/cell/i, "battery"], [/lead screw/i, "screws_1"], [/\bnut\b/i, "nuts_1"], [/61804/, "lower_race"], [/61701/, "upper_race"], [/sleeve/i, "sleeve"], [/fins/i, "fins_1"]];
const partOf = (r: Row) => { const hit = PART.find(([q]) => q.test(r.part)); return hit ? `part:${hit[1]}` : "param:cost.parts"; };
const shopOf = (url: string) => { try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return "the shop"; } };
const day = (iso: string) => new Date(`${iso}T12:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
/** the dearest lines stand open: they are most of the sum */
const FIRST = 6;
const other = (r: Row) => r.cheaper !== r.part, along = (r: Row) => /^none/i.test(r.cheaper);
/** lines that change together: the cheaper receiver brings its own antenna, so they share a link */
const swapOf = (r: Row) => (other(r) ? r.cheaper_url || r.part : "");
/** a number and its unit stay on one line */
const tight = (s: string) => s.replace(/(\d) (?=(?:mm|inch|teeth|g|V|A|W)\b)/g, "$1\u00a0");
const upper = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
const words = (s: string) => plainly(s).replace(/N\.m/g, "Nm");

export function Shop({ S, sheets, design }: { S: Shopping; sheets: Sheet[]; design: string }) {
  const have = useTicks(`kn.shop.${design}`), [cheap, setCheap] = useState<Set<string>>(new Set()), [whole, setWhole] = useState(false), free = useRef<HTMLDetailsElement>(null);
  const rows = useMemo(() => [...S.rows].sort((a, b) => b.gbp - a.gbp), [S]), swaps = useMemo(() => [...new Set(S.rows.map(swapOf).filter(Boolean))], [S]);
  const isCheap = (r: Row) => other(r) && cheap.has(swapOf(r)), price = (r: Row) => (isCheap(r) ? r.cheaper_gbp : r.gbp), sum = rows.reduce((a, r) => a + price(r), 0), left = rows.filter((r) => !have.on.has(r.part)).reduce((a, r) => a + price(r), 0);
  const all = cheap.size === swaps.length, none = cheap.size === 0, most = Math.max(...rows.map((r) => r.gbp)), dates = S.rows.map((r) => r.read).sort(), sold = S.rows.filter((r) => /sold out/i.test(r.stock)).length, got = rows.filter((r) => have.on.has(r.part)).length;
  const flip = (k: string) => setCheap((p) => { const n = new Set(p); if (!n.delete(k)) n.add(k); return n; });
  const rest = rows.slice(FIRST), missing = S.not_priced.filter((x) => !/^filament/i.test(x)), loses = rows.filter((r) => isCheap(r) && r.cheaper_loses && !/^as above/i.test(r.cheaper_loses));
  return (
    <section className="k-section" id="pl-shop">
      <header><h2 className="k-h2">What to buy</h2><span className="k-note">Prices read from the shops on {dates[0] === dates.at(-1) ? day(dates[0]) : `${day(dates[0])} to ${day(dates.at(-1)!)}`} {dates.at(-1)!.slice(0, 4)}</span></header>
      <p className="k-prose">These sums are not the whole bill, because <button className="k-link" onClick={() => { if (free.current) { free.current.open = true; free.current.scrollIntoView({ block: "center" }); } }}>{missing.length + 1} more things</button> have no price here. {sold > 0 && <>{sold} of the {S.rows.length} lines were sold out on the day they were read.</>}</p>

      <div className="pl-switch">
        <div className="pl-two" role="group" aria-label="Which parts">
          <button aria-pressed={none} onClick={() => setCheap(new Set())}><b>{money(S.total_gbp)}</b><span>The chosen parts</span></button>
          <button aria-pressed={all} onClick={() => setCheap(new Set(swaps))}><b>{money(S.cheaper_total_gbp)}</b><span>The cheaper choice</span></button>
        </div>
        <Commentable entity={all ? "param:cost.cheaper" : "param:cost.parts"} as="div" className="pl-sum">
          <p role="status">{none ? "These are the parts the calculations are made with." : <><b>{money(sum)}</b>, {money(S.rows.reduce((a, r) => a + r.gbp, 0) - sum)} less. {loses.length > 0 && "What you lose:"}</>}</p>
          {loses.length > 0 && <ul>{loses.map((r) => <li key={r.part}><b>{r.part.replace(/ \(.*\)/, "")}.</b> {upper(words(r.cheaper_loses))}.</li>)}</ul>}
          {!none && !all && <p className="k-note">A mix of both, added up in your browser.</p>}
        </Commentable>
      </div>

      <p className="pl-got" role="status">{got ? <><b>You have {got} of {rows.length} lines</b>, {money(left)} left to buy. <button className="k-link" onClick={() => have.clear()}>Clear the ticks</button></> : "Tick what you have. The ticks stay in this browser."}</p>
      <ul className="pl-shop">{(whole ? rows : rows.slice(0, FIRST)).map((r) => {
        const c = isCheap(r), gone = c && along(r), url = c ? r.cheaper_url || r.url : r.url, on = have.on.has(r.part), name = gone ? r.part : c ? r.cheaper : r.part, saves = S.rows.filter((q) => swapOf(q) === swapOf(r)).reduce((a, q) => a + q.gbp - q.cheaper_gbp, 0);
        return (
          <Commentable as="li" key={r.part} entity={partOf(r)} className={`pl-buy${on ? " got" : ""}${gone ? " gone" : ""}`}>
            <button className="pl-box" role="checkbox" aria-checked={on} aria-label={`${name}: have it`} onClick={() => have.toggle(r.part)}><i>{on && <svg viewBox="0 0 14 14" aria-hidden="true"><path d="M2.5 7.5 5.5 10.5 11.5 3.5" /></svg>}</i></button>
            <div className="pl-what"><h3 className="k-h3">{tight(name)}</h3></div>
            <div className="pl-cost"><b>{money(price(r), true)}</b>{!gone && <span className="k-note">{r.qty > 1 ? `${r.qty} × ${money(c ? r.cheaper_gbp / r.qty : r.each_gbp, true)}` : "1 piece"}</span>}</div>
            <div className="pl-bar" aria-hidden="true"><i style={{ width: `${(price(r) / most) * 100}%` }} /></div>
            <div className="pl-act"><p className="k-note">{gone ? "Not needed: the cheaper receiver brings its own." : <><a className="k-link" href={url} target="_blank" rel="noreferrer">{shopOf(url)}</a> {c ? "Look up the stock before you count on it." : `${upper(r.stock)}, ${day(r.read)}`}</>}</p>
              {other(r) && !along(r) && <button className="k-btn" onClick={() => flip(swapOf(r))}>{c ? "Back to the chosen one" : `Cheaper one, saves ${money(saves)}`}</button>}</div>
            {c && !gone && r.cheaper_loses && <p className="pl-lose"><b>You lose:</b> {words(r.cheaper_loses)}.</p>}
          </Commentable>);
      })}</ul>

      <button className="k-btn pl-rest" aria-expanded={whole} onClick={() => setWhole(!whole)}>{whole ? "Show fewer" : `Show ${rest.length} more, ${money(rest.reduce((a, r) => a + price(r), 0))} together`}</button>

      <details className="pl-free" ref={free}><summary><b>Not in the sum</b> <span>{missing.length + 1} things without a price</span></summary>
        <p className="k-prose">Nobody has looked up a price for these, and none is guessed. Filament for the plates above: {listed(filaments(sheets).map((f) => `${weigh(f.grams)} of ${f.name}`))}.</p>
        <ul>{missing.map((x) => <li key={x}>{upper(x)}</li>)}</ul>
      </details>
      <p className="k-note">Euros and dollars are turned into pounds. UK tax is added where a shop leaves it out or does not say: {plural(S.rows.filter((r) => r.vat && r.vat !== "in").length, "line")} of {num(S.rows.length)}.</p>
    </section>
  );
}
