/** What no printer does: a few cuts and one hole. */
import { Commentable, EntityLink, Plate } from "../../kit";

const JOBS: { tool: string; what: string; how: string; part: string }[] = [
  { tool: "Hacksaw", what: "Saw the handle off the corkscrew", how: "Hold the straight shank in the vice, never the coil. The tip is sharp: put a cork on it.", part: "part:coil" },
  { tool: "Hand drill", what: "Drill one hole through its shank", how: "The only hole in metal. A printed guide holds the drill straight.", part: "part:coil" },
  { tool: "Hacksaw and file", what: "Cut the two lead screws to length", how: "Both the same. File the ends until a nut runs on by hand.", part: "part:screws_1" },
  { tool: "Hacksaw and file", what: "Cut four fins from a steel strip", how: "File all edges smooth and round two corners of each.", part: "part:fins_1" },
];
export function Hands() {
  return (
    <section className="k-section" id="pl-hand">
      <header><h2 className="k-h2">Still done by hand</h2></header>
      <p className="k-prose">No part needs a mill, a lathe or a laser cutter. The metal parts come from shops, and you do these four jobs on them with simple tools.</p>
      <ol className="pl-jobs">{JOBS.map((j, i) => (
        <Commentable as="li" key={i} entity={j.part}><Plate role="tag" as="span" seed={`job${i}`}>{j.tool}</Plate><h3 className="k-h3">{j.what}</h3><p>{j.how}</p></Commentable>))}</ol>
      <p className="k-prose">Small jobs on the way: file shallow grooves into the <EntityLink id="part:sleeve">toothed sleeve</EntityLink> for the glue, cut a thread in the chassis for two ball plungers, and saw the antenna's tube to length. Its dust itches, so wear gloves and a mask.</p>
      <p className="k-prose">Two more files lie next to the ten plates, both for PETG and not counted above: <b>print-drill-guide.3mf</b>, which you need before you drill, and <b>print-dock.3mf</b>, the charging stand. The guide follows the shank of <EntityLink id="part:coil">your corkscrew</EntityLink>, so measure that before you print it.</p>
    </section>
  );
}
