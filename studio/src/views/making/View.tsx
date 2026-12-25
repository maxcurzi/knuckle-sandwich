/** From nothing to the finished thing: what can hurt, what to buy, what to print, cut and make by hand, and the steps in order. */
import { CheckMargins, Commentable, hasFile, Jump, layersOf, money, Plate, plural, StatusMark, useArtifact, useDesign } from "../../kit";
import { Files } from "../_open/Files";
import { Buy } from "./Buy";
import { Made, OnPlates, OnSheets } from "./Made";
import { Assemble } from "./Assemble";
import type { Bom, Cut, Making, Plates, Steps } from "./types";
import "../_open/open.css";
import "./mk.css";

export default function View() {
  const { manifest: m } = useDesign(), bom = useArtifact<Bom>("bom.json").data, making = useArtifact<Making>("making.json").data, guide = useArtifact<Steps>("guide.json").data;
  if (!m) return null;
  return <Page m={m} bom={bom} making={making} guide={guide} print={hasFile(m, "print.json")} cut={hasFile(m, "cut.json")} />;
}
function Page({ m, bom, making, guide, print: hasPrint, cut: hasCut }: { m: NonNullable<ReturnType<typeof useDesign>["manifest"]>; bom?: Bom; making?: Making; guide?: Steps; print: boolean; cut: boolean }) {
  const dangers = m.entities.filter((e) => e.id.startsWith("hazard:")), checks = m.checks.filter((c) => layersOf(c).includes("cap")), parts = making?.parts ?? [], steps = guide?.steps ?? [], buys = !!bom && (bom.lines.length > 0 || bom.filament.length > 0);
  const files = Object.entries(m.files).filter(([, f]) => /^(assembly\.step|bom\.csv|parts\/.*|sheets\/.*\.dxf|.*\.3mf)$/.test(f)).filter(([, f], i, a) => a.findIndex((x) => x[1] === f) === i);
  const jump: [string, string][] = [...(dangers.length ? [["mk-care", "Careful"] as [string, string]] : []), ...(buys ? [["mk-buy", "Buy"] as [string, string]] : []), ...(parts.length ? [["mk-make", "Make"] as [string, string]] : []), ["mk-steps", "Put together"], ...(checks.length ? [["mk-checks", "Checks"] as [string, string]] : []), ...(files.length ? [["mk-files", "Files"] as [string, string]] : [])];
  return (
    <div className="page mk">
      {jump.length > 2 && <Jump items={jump} />}
      {dangers.length > 0 && <section id="mk-care" className="mk-care" aria-label="What can hurt you"><Plate role="dark" seed="care"><h2 className="k-h2">What can hurt you</h2>
        <ul>{dangers.map((e) => <Commentable as="li" key={e.id} entity={e.id} className="mk-danger"><StatusMark status="warn" bare /><span><b>{e.title}.</b> {e.note && <>{e.note}{/[.!?]$/.test(e.note) ? "" : "."}</>}</span></Commentable>)}</ul></Plate></section>}
      {buys && <section className="k-section" id="mk-buy"><header><h2 className="k-h2">Buy</h2><span className="mk-total"><b>{money(bom.totals.total_gbp)}</b>{bom.totals.lines_without_price > 0 ? ` plus ${plural(bom.totals.lines_without_price, "part")} without a price` : " in all"}</span></header><Buy bom={bom} m={m} /></section>}
      {parts.length > 0 && <section className="k-section" id="mk-make"><header><h2 className="k-h2">Make</h2></header>
        <Made parts={parts} m={m} printer={making?.printer} />{hasPrint && <OnPlatesOf m={m} />}{hasCut && <OnSheetsOf m={m} />}</section>}
      <section className="k-section" id="mk-steps"><header><h2 className="k-h2">Put it together</h2></header>
        {steps.length ? <Assemble guide={guide!} m={m} /> : <div className="k-empty"><b>There are no steps yet.</b><p className="k-prose">The design program writes them with <code>d.step</code>.{parts.length + (bom?.lines.length ?? 0) > 0 ? " Until then only the parts are known." : ""}</p></div>}
        {guide && (guide.remarks?.length ?? 0) > 0 && <div className="mk-notes"><h3 className="k-h3">Good to know</h3><ul>{guide.remarks!.map((r, i) => <li key={i}>{r}</li>)}</ul></div>}
        {guide && guide.issues.length > 0 && <div className="mk-notes"><h3 className="k-h3">What the steps leave open</h3><ul>{guide.issues.map((r, i) => <li key={i}>{r}</li>)}</ul></div>}</section>
      {checks.length > 0 && <section className="k-section" id="mk-checks"><header><h2 className="k-h2">Can it be made?</h2></header><CheckMargins checks={checks} /></section>}
      {files.length > 0 && <section className="k-section" id="mk-files"><header><h2 className="k-h2">Files</h2></header><div className="mk-files"><Files m={m} files={files} /></div></section>}
    </div>
  );
}
type M = Parameters<typeof Page>[0]["m"];
function OnPlatesOf({ m }: { m: M }) { const d = useArtifact<Plates>("print.json").data; return d?.plates?.length ? <OnPlates doc={d} m={m} /> : null; }
function OnSheetsOf({ m }: { m: M }) { const d = useArtifact<Cut>("cut.json").data; return d?.sheets?.length ? <OnSheets doc={d} m={m} /> : null; }
