import { useMemo, useState } from "react";
import { calm, CheckMargins, Commentable, entityIndex, Jump, LayerFails, layersOf, Plain, Plate, StatusMark, useArtifact, useDesign, withUnit, type Check, type Plates, type Shopping } from "../../kit";
import { Filament } from "./Filament";
import { Hands } from "./Hands";
import { useTicks, type Ticks } from "./keep";
import { listed, NEED, runs, sheetsOf, type Sheet } from "./parts";
import { Print } from "./Print";
import { Shop } from "./Shop";
import "./pl.css";

const MEASURE = "check:screw.measure", REVIEW = "check:balance.review";
/** what the drawing assumes about the bought corkscrew: compare these with the calipers */
const ASSUMED: [id: string, say: string][] = [["param:shaft.shank", "shank"], ["param:screw.wire_d", "wire"], ["param:screw.pitch", "pitch"], ["param:screw.outside_d", "width"]];

/** Before anything else, in one line: what must not be printed yet. The reason, the list and the tick are one press away. */
function MeasureFirst({ sheets, ticks, open, setOpen }: { sheets: Sheet[]; ticks: Ticks; open: boolean; setOpen: (on: boolean) => void }) {
  const { manifest } = useDesign(), done = ticks.on.has("measured"), wait = sheets.filter((s) => s.needs.length), free = sheets.filter((s) => !s.needs.length), idx = manifest && entityIndex(manifest);
  const things = [...new Set(sheets.flatMap((s) => s.needs))].map((n) => NEED[n].say.replace(/^a /, "the ").replace(/servo$/, "servos").replace("corkscrew servos", "corkscrew servo"));
  const sizes = ASSUMED.flatMap(([id, say]) => { const e = idx?.byId.get(id); return e?.value != null ? [{ id, text: `${say} ${withUnit(e.value, e.unit)}` }] : []; });
  return (
    <Plate role="shout" tone="unknown" className="pl-first" as="section" aria-label="Measure before you print">
      <Commentable entity={MEASURE} as="div" className="pl-stop"><h2>{done ? "You ticked them as measured." : `Do not print plates ${runs(wait.map((s) => s.n))} yet.`}</h2><p>{done ? "If a servo or the corkscrew does not fit the drawing, its plates must be drawn again first." : "Measure the servos and the corkscrew first."}</p></Commentable>
      <button className="k-btn pl-why" aria-expanded={open} aria-controls="pl-why" onClick={() => setOpen(!open)}>{open ? "Close" : "Why"}</button>
      {open && <div id="pl-why" className="pl-reason">
        <p>Plates {runs(wait.map((s) => s.n))} hold the servos or the corkscrew{!done && ", and nobody has measured those yet"}. Plates {runs(free.map((s) => s.n))} hold none of them. The shell is one of these, so it can go first.</p>
        <p><b>What to measure.</b> Buy {listed(things)}. Measure the screw holes and the shafts of the servos, and the corkscrew itself. {sizes.length > 0 && <>The drawing assumes: {sizes.map((s, i) => <span key={s.id}>{i > 0 && ", "}<b>{s.text}</b></span>)}. The shop states only the width.</>} If yours differ, the parts must be drawn again before you print them.</p>
        <button className="k-btn pl-tick" role="checkbox" aria-checked={done} onClick={() => ticks.toggle("measured")}><i aria-hidden="true">{done && <svg viewBox="0 0 14 14"><path d="M2.5 7.5 5.5 10.5 11.5 3.5" /></svg>}</i>I have measured them, and they fit the drawing</button>
      </div>}
    </Plate>
  );
}

function Review({ c }: { c: Check }) {
  return (
    <Plate role="card" as="section" className="pl-review" aria-label={c.title}>
      <Commentable entity={c.id} as="div"><StatusMark status={c.status} label="Not done yet" /><h2 className="k-h2">{c.title}</h2><p className="k-lead"><Plain c={c} /></p></Commentable>
    </Plate>
  );
}

export default function View() {
  const { manifest, design } = useDesign(), { data: P, error: e1 } = useArtifact<Plates>("plates.json"), { data: S, error: e2 } = useArtifact<Shopping>("shopping.json");
  const done = useTicks(`kn.plates.${design}`), known = useTicks(`kn.measured.${design}`), sheets = useMemo(() => (P ? sheetsOf(P) : []), [P]), [why, setWhy] = useState(false);
  if (!manifest || !P || !S) return <div className="page"><p className="k-note">{e1 || e2 || "Loading…"}</p></div>;
  const checks = manifest.checks.filter((c) => c.id !== REVIEW && (layersOf(c).includes("cap") || c.id === MEASURE)), review = manifest.checks.find((c) => c.id === REVIEW);
  return (
    <div className="page pl">
      <MeasureFirst sheets={sheets} ticks={known} open={why} setOpen={setWhy} />
      <Jump items={[["pl-print", "Plates"], ["pl-fil", "Filament"], ["pl-shop", "Shopping"], ["pl-hand", "By hand"], ["pl-check", "Checks"]]} />
      <LayerFails layer="cap" />
      <Print P={P} sheets={sheets} done={done} measured={known.on.has("measured")} onWhy={() => { setWhy(true); document.querySelector(".pl-first")?.scrollIntoView({ block: "start", behavior: calm() ? "auto" : "smooth" }); }} />
      <Filament sheets={sheets} />
      <Shop S={S} sheets={sheets} design={design ?? ""} />
      <Hands />
      <section className="k-section" id="pl-check"><header><h2 className="k-h2">What was checked here</h2></header><CheckMargins checks={checks} /></section>
      {review && <Review c={review} />}
    </div>
  );
}
