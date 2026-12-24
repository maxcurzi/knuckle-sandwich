import { CheckMargins, Commentable, Jump, LayerFails, limitText, money, num, plural, Plate, StatusMark, useArtifact, useDesign } from "../../kit";
import { Downloads } from "./Downloads";
import { BenchTests, Guide } from "./Guide";
import { Plates } from "./Plates";
import { Shopping } from "./Shopping";
import type { Bom, Guide as GuideDoc, PrintFile } from "./types";
import "./bu.css";

function Missing({ what, step, why }: { what: string; step: string; why: string }) {
  return <div className="k-empty"><b>{what} is not built yet.</b><span className="k-note">The step “{step}” makes it: {why}</span></div>;
}

export default function View() {
  const { manifest } = useDesign();
  const b = useArtifact<Bom>("bom.json").data, p = useArtifact<PrintFile>("print.json").data, g = useArtifact<GuideDoc>("guide.json").data;
  const checks = manifest?.checks ?? [], total = checks.find((c) => c.id === "check:bom.total"), mine = checks.filter((c) => /^check:(bom|print|guide|repair)\./.test(c.id) && !/fuse|equilibrium/.test(c.id));
  return (
    <div className="page bu">
      <Jump items={[["bu-buy", "Buy"], ["bu-print", "Print"], ["bu-assemble", "Assemble"], ["bu-test", "Test"], ["bu-files", "Files"], ["bu-checks", "Checks"]]} />
      <LayerFails layer="cap" />
      {(b || p || g) && <Plate role="dark" seed="job" as="section" className="bu-job" hold={false} aria-label="The whole job">
        {b && <Commentable entity="check:bom.total" className="bu-num"><b>{money(b.totals.total_gbp)}</b><span>to buy, spares and filament in</span>{total && <span className="bu-lim"><StatusMark status={total.status} bare />{limitText(total)} asked for</span>}</Commentable>}
        {p && <Commentable entity="check:print.time" className="bu-num"><b>{num(p.totals.seconds / 3600)} <small>h</small></b><span>on the printer, {plural(p.totals.plates, "plate")}</span></Commentable>}
        {g && <Commentable entity="check:guide.time" className="bu-num"><b>{num(g.minutes_total / 60)} <small>h</small></b><span>of your own time, {plural(g.steps.length, "step")}</span></Commentable>}
      </Plate>}

      <section className="k-section" id="bu-buy"><header><h2 className="k-h2">Buy</h2></header>
        {b ? <Shopping bom={b} /> : <Missing what="The shopping list" step="Parts list" why="it adds up every bought part, with prices, suppliers and stock warnings." />}</section>
      <section className="k-section" id="bu-print"><header><h2 className="k-h2">Print</h2></header>
        {p ? <Plates print={p} /> : <Missing what="The print plan" step="Slicing" why="it lays the printed parts on plates and slices them." />}</section>
      <section className="k-section" id="bu-assemble"><header><h2 className="k-h2">Assemble</h2></header>
        {g ? <Guide guide={g} /> : <Missing what="The assembly guide" step="Guide" why="it puts every part and wire in order and drives the 3D model." />}</section>
      <section className="k-section" id="bu-test"><header><h2 className="k-h2">Test on the bench</h2></header>
        {g && g.bench_tests.length > 0 ? <><p className="k-prose">Each test measures a number the design only guesses at. Write the result into the design and build it again: the guess becomes a measurement.</p><BenchTests guide={g} /></> : <Missing what="The list of bench tests" step="Guide" why="it names a test for every estimate the design leans on." />}</section>
      <section className="k-section" id="bu-files"><header><h2 className="k-h2">Take the files</h2></header><Downloads print={p} /></section>
      <section className="k-section" id="bu-checks"><header><h2 className="k-h2">Checks on building and repairing</h2></header><CheckMargins checks={mine} empty="This version has no checks on parts, printing or assembly yet." /></section>
    </div>
  );
}
