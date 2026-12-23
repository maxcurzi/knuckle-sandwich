import { Commentable, num, plural, useArtifact, useDesign, withUnit } from "../../kit";
import { Downloads } from "./Downloads";
import { BenchTests, Guide } from "./Guide";
import { Plates } from "./Plates";
import { Shopping } from "./Shopping";
import type { Bom, Guide as GuideDoc, PrintFile } from "./types";
import "./bu.css";

function Missing({ what, step, why }: { what: string; step: string; why: string }) {
  return <div className="k-empty"><b>{what} is not built yet.</b><span className="k-note">The <b>{step}</b> step makes it: {why}</span></div>;
}

export default function View() {
  const { manifest } = useDesign();
  const bom = useArtifact<Bom>("bom.json"), print = useArtifact<PrintFile>("print.json"), guide = useArtifact<GuideDoc>("guide.json");
  const req = manifest?.intent.requirements;
  const b = bom.data, p = print.data, g = guide.data;
  return (
    <div className="page bu">
      <p className="k-lead">From a screen to a joint on the bench: what to buy, what to print, the files to take away, and every step of putting it together.{b ? ` About ${withUnit(b.totals.total_gbp, "GBP")} of parts and filament` : ""}{p ? `, ${p.totals.time_text} of printing` : ""}{g ? `, ${num(g.minutes_total / 60)} hours of work.` : "."}</p>
      <nav className="bu-jump k-seg" aria-label="Jump to">{[["buy", "Buy"], ["print", "Print"], ["files", "Files"], ["assemble", "Assemble"]].map(([id, t]) => <button key={id} onClick={() => document.getElementById(`bu-${id}`)?.scrollIntoView({ behavior: "smooth", block: "start" })}>{t}</button>)}</nav>
      <section className="k-section" id="bu-buy"><header><h2 className="k-h2">Shopping list</h2></header>
        {b ? <Shopping bom={b} req={req} /> : <Missing what="The shopping list" step="bom" why="it adds up every bought part, with prices, suppliers and stock warnings." />}</section>
      <section className="k-section" id="bu-print"><header><h2 className="k-h2">Print plates</h2></header>
        {p ? <Plates print={p} /> : <Missing what="The print plan" step="print" why="it lays the printed parts on X1C plates and slices them with Bambu Studio." />}</section>
      <section className="k-section" id="bu-files"><header><h2 className="k-h2">Downloads</h2></header><Downloads print={p} /></section>
      <section className="k-section" id="bu-assemble"><header><h2 className="k-h2">Assembly guide</h2><span className="k-note">{g ? plural(g.steps.length, "step") : ""}</span></header>
        {g ? <Guide guide={g} /> : <Missing what="The assembly guide" step="guide" why="it orders every part and wire into steps that drive the 3D model." />}</section>
      {g && g.bench_tests.length > 0 && <section className="k-section"><header><h2 className="k-h2">Bench tests</h2></header>
        <Commentable entity="file:guide.json" className="k-note" as="p">Each test measures a number the design only guesses at. Write the result back into the design and rebuild: the estimate becomes a measurement.</Commentable><BenchTests guide={g} /></section>}
    </div>
  );
}
