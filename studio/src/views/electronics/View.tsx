import { useCallback, useMemo, useState } from "react";
import { Commentable, ConfidenceMark, num, plural, sortChecks, StatusMark, useArtifact, useDesign, useHovered, useSelected, withUnit, type Electronics, type Layout, hasFile, fileUrl } from "../../kit";
import { BoardCard } from "./Board";
import { Carrier3D, type Fit, type Look } from "./Carrier3D";
import { Fitting } from "./Fitting";
import { indexOf, litOf, KIND_WORD, type ElectricalFile, type Placement, type SpiceTrace, type WireSheet } from "./model";
import { Schematic } from "./Schematic";
import { NetsTable, PinPlan, PowerBudget, Ripple } from "./Tables";
import "./el.css";

export default function View() {
  const { manifest } = useDesign();
  const elA = useArtifact<Electronics>("electronics.json"), layout = useArtifact<Layout>("layout.json").data;
  const placement = useArtifact<Placement>("placement.json").data, electrical = useArtifact<ElectricalFile>("electrical.json").data;
  const trace = useArtifact<SpiceTrace>("spice_trace.json").data, sheetA = useArtifact<WireSheet>("wire_sheet.json");
  const [mode, setMode] = useState<"look" | "fit">("look");
  const [look, setLook] = useState<Look>("drawing");
  const [fit, setFit] = useState<Fit | null>(null);
  const [showStage, setShowStage] = useState(true);
  const ix = useMemo(() => (elA.data ? indexOf(elA.data) : null), [elA.data]);
  const hover = useHovered(), sel = useSelected();
  const lit = useMemo(() => (ix ? litOf(ix, hover ?? sel) : { net: null, module: null, wire: null }), [ix, hover, sel]);
  const onLit = useCallback((f: Fit | null) => { setFit(f); if (f) setLook(f.face); }, []);
  const titles = useMemo(() => new Map([...(manifest?.entities ?? []).map((e) => [e.id, e.title] as const), ...(placement?.modules ?? []).map((m) => [m.id, m.title] as const)]), [manifest, placement]);
  if (!ix) return <p className="k-note">{elA.error || "Loading…"}</p>;
  const el = ix.el, title = (id: string) => titles.get(id) ?? id.slice(id.indexOf(":") + 1);
  const copper = el.wires.reduce((a, w) => a + w.cut_mm, 0);
  const checks = sortChecks((manifest?.checks ?? []).filter((c) => c.id.startsWith("check:elec.") || c.id.startsWith("check:carrier.")));
  const failing = checks.filter((c) => c.status === "fail").length;
  const drc = el.drc as { clean?: boolean; unconnected?: number; router?: string; through_holes?: number };
  const sheet = sheetA.data;
  const pick = (re: RegExp) => checks.filter((c) => re.test(c.id));
  return (
    <div className="page el">
      <p className="k-lead">{plural(el.modules.length, "module")} on one printed carrier, {plural(el.nets.length, "net")} joined by {plural(el.wires.length, "bare copper wire")}, {num(copper / 1000)} m of copper in all. Point at anything electrical and everything it touches lights up, here and in 3D.</p>
      <dl className="el-facts el-top">
        <Commentable entity="check:elec.drc" look="inline" as="div"><dt>Routing check</dt><dd>{drc.clean ? "Clean" : `${drc.unconnected ?? 0} unconnected, see the checks`}</dd><dd className="k-note">{drc.router ?? ""}</dd></Commentable>
        <Commentable entity="check:elec.wire_total" look="inline" as="div"><dt>Copper to cut</dt><dd>{sheet ? `${num(sheet.totals.cut_mm_total / 1000)} m, ${plural(sheet.totals.pieces, "piece")}` : `${num(copper / 1000)} m`}</dd><dd className="k-note">{sheet ? Object.entries(sheet.totals.by_diameter_mm).map(([d, mm]) => `${num(mm / 1000)} m of ${d} mm`).join(", ") : ""}</dd></Commentable>
        <Commentable entity="check:elec.through_holes" look="inline" as="div"><dt>Wires through the carrier</dt><dd>{drc.through_holes ?? "?"} holes</dd></Commentable>
        <div><dt>Checks</dt><dd>{failing ? <StatusMark status="fail" label={`${failing} failing`} /> : checks.length ? <StatusMark status="pass" label="none failing" /> : "none yet"}</dd></div>
      </dl>

      <section className="k-section">
        <header><h2 className="k-h2">The carrier</h2>
          <div className="el-tools">
            <div className="k-seg" role="group" aria-label="What to do"><button aria-pressed={mode === "look"} onClick={() => setMode("look")}>Look around</button><button aria-pressed={mode === "fit"} onClick={() => setMode("fit")}>Fit the wires</button></div>
            <div className="k-seg" role="group" aria-label="Which side to look at"><button aria-pressed={look === "front"} onClick={() => setLook("front")}>Motor side</button><button aria-pressed={look === "rear"} onClick={() => setLook("rear")}>Cap side</button><button aria-pressed={look === "drawing"} onClick={() => setLook("drawing")}>Angled</button></div>
            <button className="k-btn small el-hide3d" onClick={() => setShowStage((v) => !v)} aria-pressed={showStage}>{showStage ? "Hide 3D" : "Show 3D"}</button>
          </div>
        </header>
        <div className="el-main">
          {showStage && <Carrier3D ix={ix} lit={lit} look={look} fit={mode === "fit" ? fit : null} />}
          <div className="el-side">
            {mode === "look" ? <LitCard ix={ix} lit={lit} title={title} /> : sheet ? <Fitting sheet={sheet} ix={ix} layout={layout} placement={placement} onLit={onLit} /> : <div className="k-empty"><b>The wire sheet is not built yet.</b><span>The carrier step writes it. It lists every piece of copper in the order to fit it, with its cut length and bends.</span></div>}
          </div>
        </div>
      </section>

      <section className="k-section">
        <header><h2 className="k-h2">Both faces, flat</h2></header>
        <div className="el-faces"><BoardCard face="front" ix={ix} layout={layout} placement={placement} lit={lit} /><BoardCard face="rear" ix={ix} layout={layout} placement={placement} lit={lit} /></div>
        <p className="k-note">Wire thickness is to scale. {Object.entries(KIND_WORD).map(([k, w]) => `${w}`).join(", ")} wires have their own colour, pins that are on the other face show faintly. Click a wire or a module to talk about it.</p>
      </section>

      <section className="k-section">
        <header><h2 className="k-h2">Schematic</h2><SchematicFile /></header>
        <Schematic ix={ix} lit={lit} title={title} />
        <p className="k-note">Generated from the netlist, so it cannot drift from the wires. Each horizontal line is one net, each dot a pin that joins it. Point at a line or a module.</p>
      </section>

      <section className="k-section"><header><h2 className="k-h2">Every net</h2></header><NetsTable ix={ix} lit={lit} /></section>
      <section className="k-section"><header><h2 className="k-h2">Pin plan</h2></header><PinPlan ix={ix} lit={lit} /></section>
      <section className="k-section"><header><h2 className="k-h2">Power budget</h2></header><PowerBudget ix={ix} electrical={electrical} sheet={sheet} checks={pick(/elec\.(power|driver|current|rise|peak_heating|bus_drop|phase_r|schottky)/)} /></section>
      <section className="k-section"><header><h2 className="k-h2">Supply ripple</h2></header><Ripple trace={trace} electrical={electrical} checks={pick(/elec\.(bus_ripple|bus_sag|bulk_cap|cap_ripple|tvs)/)} /></section>
      <section className="k-section">
        <header><h2 className="k-h2">All circuit checks</h2></header>
        <div className="k-scroll"><table className="k-table"><tbody>{checks.map((c) => <tr key={c.id}><td><StatusMark status={c.status} bare /></td><td><b style={{ fontWeight: 650 }}>{c.title}</b><span className="k-note"> {c.method}</span></td><td className="n">{withUnit(c.value, c.unit)}</td><td><ConfidenceMark confidence={c.confidence} bare /></td></tr>)}</tbody></table></div>
      </section>
    </div>
  );
}

function SchematicFile() {
  const { manifest } = useDesign();
  if (!manifest || !hasFile(manifest, "schematic.svg")) return null;
  return <a className="k-link" href={fileUrl(manifest, "schematic.svg")} target="_blank" rel="noreferrer">Open the stage's own schematic drawing</a>;
}

function LitCard({ ix, lit, title }: { ix: ReturnType<typeof indexOf>; lit: ReturnType<typeof litOf>; title: (id: string) => string }) {
  const n = lit.net ? ix.net.get(lit.net) : null, m = lit.module ? ix.module.get(lit.module) : null;
  if (!n && !m) return (
    <div className="el-lit"><h3 className="k-h3">Point at a net</h3><p className="k-note">Move over a row in the table of nets, a line in the schematic, a wire or a module in the drawings, or a wire in 3D. The whole net lights up in every picture. Click to talk about it.</p></div>
  );
  if (n) {
    const ws = ix.wiresOfNet.get(n.id) ?? [];
    return (
      <Commentable entity={n.id} className="el-lit"><h3 className="k-h3">{title(n.id)}</h3>
        <dl className="el-facts"><div><dt>Kind</dt><dd>{KIND_WORD[n.kind]}</dd></div><div><dt>Wire</dt><dd>{n.wire_mm} mm</dd></div><div><dt>Design current</dt><dd>{withUnit(n.current_a, "A")}</dd></div><div><dt>Copper</dt><dd>{num(ws.reduce((a, w) => a + w.cut_mm, 0))} mm in {plural(ws.length, "wire")}</dd></div></dl>
        <p className="k-id">{n.pins.join("  ")}</p></Commentable>
    );
  }
  return <Commentable entity={m!.id} className="el-lit"><h3 className="k-h3">{title(m!.id)}</h3><p className="k-note">On the {m!.side === "front" ? "motor side" : "cap side"}. Joins {plural((ix.netsOfModule.get(m!.id) ?? []).length, "net")}: {(ix.netsOfModule.get(m!.id) ?? []).map((x) => x.slice(4)).join(", ")}.</p></Commentable>;
}
