/** Three filaments: how much, for which plates, and what each one wants. */
import { Commentable, go, num, withUnit } from "../../kit";
import { whole } from "./Print";
import type { Sheet } from "./parts";

const ABOUT: [RegExp, string, string][] = [
  [/PETG/i, "Shell, chassis, bin, wheels: most of the robot.", "No special treatment."],
  [/PA6|nylon/i, "Everything that carries the load: gears, foot, screw shaft.", "Dry it first: nylon takes up water from the air. The carbon fibre in it wears out a soft nozzle, so use one of hardened steel."],
  [/TPU/i, "Tyres, bumper and the other soft parts.", "It does not go through the AMS, the box that changes filaments by itself. Feed it straight from the spool."],
];
export function filaments(sheets: Sheet[]) {
  const by = new Map<string, { name: string; grams: number; supports: number; hours: number; plates: number[] }>();
  for (const { n, file: f } of sheets) { const q = by.get(f.filament) ?? { name: f.filament, grams: 0, supports: 0, hours: 0, plates: [] }; q.grams += f.grams; q.supports += f.support_g; q.hours += f.hours; q.plates.push(n); by.set(f.filament, q); }
  return [...by.values()];
}
export const weigh = (g: number) => (g >= 1000 ? withUnit(Math.round(g / 10) / 100, "kg") : withUnit(g, "g"));

export function Filament({ sheets }: { sheets: Sheet[] }) {
  const all = filaments(sheets), most = Math.max(...all.map((f) => f.grams)), sum = all.reduce((a, f) => a + f.grams, 0), waste = all.reduce((a, f) => a + f.supports, 0);
  return (
    <section className="k-section" id="pl-fil">
      <header><h2 className="k-h2">Which filament for which parts</h2></header>
      <p className="k-prose">{weigh(sum)} in all. {num(waste)} g of it are supports that you break off and throw away: the hatched ends below.</p>
      <div className="pl-fils">{all.map((f) => {
        const about = ABOUT.find(([r]) => r.test(f.name));
        return (
          <Commentable key={f.name} entity="param:print.grams" as="article" className="pl-fil">
            <h3 className="k-h2">{f.name}</h3>
            <p className="pl-kg"><b>{weigh(f.grams)}</b><span>{whole(f.hours)} of printing{f.grams > 1000 && ". More than one spool of 1 kg"}</span></p>
            <div className="pl-gauge" aria-hidden="true"><i style={{ width: `${((f.grams - f.supports) / most) * 100}%` }} /><i className="sup" style={{ width: `${(f.supports / most) * 100}%` }} /></div>
            {about && <><p>{about[1]}</p><p className="pl-how">{about[2]}</p></>}
            <p className="pl-on"><span className="k-note">{f.plates.length > 1 ? "Plates" : "Plate"}</span>{f.plates.map((n) => <button key={n} className="k-btn" onClick={() => { go({ at: String(n) }, true); document.getElementById("pl-print")?.scrollIntoView({ block: "start" }); }}>{n}</button>)}</p>
          </Commentable>);
      })}</div>
      <p className="k-note">The plates are laid out for a Bambu Lab X1C with its 0.4 mm nozzle of hardened steel.</p>
    </section>
  );
}
