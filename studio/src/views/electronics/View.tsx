import { useCallback, useEffect, useMemo, useState } from "react";
import { CheckMargins, Commentable, fileUrl, hasFile, Jump, LayerFails, num, Plate, plural, useArtifact, useDesign, useHovered, useRoute, useSelected, withUnit, type Electronics, type Layout } from "../../kit";
import { BoardCard, Refs } from "./Board";
import { Carrier3D, type Fit, type Look } from "./Carrier3D";
import { Fitting } from "./Fitting";
import { indexOf, litOf, KIND_COLOR, KIND_WORD, netName, padLabel, pinRef, type ElectricalFile, type Placement, type Plug, type SpiceTrace, type WireSheet } from "./model";
import { Schematic } from "./Schematic";
import { NetsTable, PinPlan, Plugs, PowerBudget, Ripple } from "./Tables";
import "./el.css";

export default function View() {
  const { manifest } = useDesign();
  const elA = useArtifact<Electronics>("electronics.json"), layout = useArtifact<Layout>("layout.json").data;
  const placement = useArtifact<Placement>("placement.json").data, electrical = useArtifact<ElectricalFile>("electrical.json").data, plugs = useArtifact<Record<string, Plug>>("connectors.json").data;
  const trace = useArtifact<SpiceTrace>("spice_trace.json").data, sheet = useArtifact<WireSheet>("wire_sheet.json").data;
  const { at } = useRoute(), [mode, setMode] = useState<"look" | "fit">(at === "fit" ? "fit" : "look"), [look, setLook] = useState<Look>("drawing"), [fit, setFit] = useState<Fit | null>(null);
  const [show3d, setShow3d] = useState(true), [alone, setAlone] = useState(true), [boards, setBoards] = useState(true);
  const ix = useMemo(() => (elA.data ? indexOf(elA.data) : null), [elA.data]), ready = !!ix && !!sheet;
  // the first wire has to be readable without scrolling: its page goes to the top of the screen, above the bar with the big buttons
  useEffect(() => { if (mode === "fit" && ready) document.getElementById("el-carrier")?.scrollIntoView({ block: "start" }); }, [mode, ready]);
  const hover = useHovered(), sel = useSelected();
  const lit = useMemo(() => (ix ? litOf(ix, hover ?? sel) : { net: null, module: null, wire: null }), [ix, hover, sel]);
  const onLit = useCallback((f: Fit | null) => { setFit(f); if (f) setLook(f.face); }, []);
  const titles = useMemo(() => new Map([...(manifest?.entities ?? []).map((e) => [e.id, e.title] as const), ...(placement?.modules ?? []).map((m) => [m.id, m.title] as const)]), [manifest, placement]);
  const refs = useMemo(() => new Map((placement?.modules ?? []).map((m) => [m.id, m.ref])), [placement]);
  if (!ix) return <p className="k-note">{elA.error || "Loading…"}</p>;
  const el = ix.el, title = (id: string) => titles.get(id) ?? id.slice(id.indexOf(":") + 1), copper = el.wires.reduce((a, w) => a + w.cut_mm, 0);
  const checks = (manifest?.checks ?? []).filter((c) => /^check:(elec|carrier)\./.test(c.id)), pick = (re: RegExp) => checks.filter((c) => re.test(c.id));
  const drc = el.drc as { clean?: boolean; unconnected?: number; router?: string; through_holes?: number }, face = { ix, layout, placement, lit };
  return (
    <div className="page el">
      <Jump items={[["el-carrier", "Carrier"], ["el-flat", "Both faces"], ...(placement ? [["el-plugs", "Plugs"] as [string, string]] : []), ["el-schematic", "Schematic"], ["el-nets", "Nets"], ["el-pins", "Pins"], ["el-power", "Power"], ["el-checks", "Checks"]]} />
      <LayerFails layer="board" />
      <p className="k-lead">{plural(el.modules.length, "board")} and plugs on one printed carrier, {plural(el.nets.length, "net")} joined by {plural(el.wires.length, "bare copper wire")}. Point at anything electrical and everything it touches lights up, here and in 3D.</p>

      <section className="k-section" id="el-carrier">
        <header><h2 className="k-h2">The carrier</h2>
          <div className="k-seg" role="group" aria-label="What to do"><button aria-pressed={mode === "look"} onClick={() => setMode("look")}>Look around</button><button aria-pressed={mode === "fit"} onClick={() => setMode("fit")}>Fit the wires</button></div>
        </header>
        <div className="el-main" data-fit={mode === "fit" || undefined}>
          <div className="el-pic">
            {show3d && <Carrier3D ix={ix} lit={lit} look={look} fit={mode === "fit" ? fit : null} alone={alone} boards={boards} />}
            <div className="el-tools">
              {show3d && <div className="k-seg" role="group" aria-label="Which side to look at"><button aria-pressed={look === "front"} onClick={() => setLook("front")}>Motor side</button><button aria-pressed={look === "rear"} onClick={() => setLook("rear")}>Cap side</button><button aria-pressed={look === "drawing"} onClick={() => setLook("drawing")}>Angled</button></div>}
              {show3d && mode === "look" && <><button className="k-btn small" aria-pressed={!boards} onClick={() => setBoards((v) => !v)}>{boards ? "Take the boards off" : "Put the boards back"}</button><button className="k-btn small" aria-pressed={!alone} onClick={() => setAlone((v) => !v)}>{alone ? "See it in the joint" : "Take it out of the joint"}</button></>}
              <button className="k-btn small el-hide3d" onClick={() => setShow3d((v) => !v)}>{show3d ? "Hide 3D" : "Show 3D"}</button>
            </div>
          </div>
          <div className="el-side">
            {mode === "look" ? <>
              <LitCard ix={ix} lit={lit} title={title} placement={placement} />
              <dl className="el-facts">
                <Commentable entity="check:elec.drc" look="inline" as="div"><dt>Routing</dt><dd>{drc.clean ? "Clean" : drc.unconnected == null ? "not checked" : `${drc.unconnected} unconnected`}</dd></Commentable>
                <Commentable entity="check:elec.wire_total" look="inline" as="div"><dt>Copper to cut</dt><dd>{num((sheet?.totals.cut_mm_total ?? copper) / 1000)} m</dd></Commentable>
                <div><dt>In pieces</dt><dd>{sheet?.totals.pieces ?? el.wires.length}</dd></div>
                <Commentable entity="check:elec.through_holes" look="inline" as="div"><dt>Through the carrier</dt><dd>{drc.through_holes == null ? "?" : plural(drc.through_holes, "hole")}</dd></Commentable>
              </dl>
              {sheet && <p className="k-note">{Object.entries(sheet.totals.by_diameter_mm).map(([d, mm]) => `${num(mm / 1000)} m of ${d} mm wire`).join(", ")}. Drawn by {drc.router ?? "the router"}.</p>}
            </> : sheet ? <Fitting sheet={sheet} ix={ix} layout={layout} placement={placement} onLit={onLit} /> : <div className="k-empty"><b>The wire sheet is not built yet.</b><span>The carrier step writes it. It lists every piece of copper in the order to fit it, with its cut length and bends.</span></div>}
          </div>
        </div>
      </section>

      <section className="k-section" id="el-flat">
        <header><h2 className="k-h2">Both faces, flat</h2><Kinds /></header>
        <div className="el-faces"><BoardCard face="front" {...face} /><BoardCard face="rear" {...face} /></div>
        <Refs placement={placement} />
        <p className="k-note">Wire thickness is to scale. What sits on the other face is dashed. Click a wire, a pin or a board to talk about it.</p>
      </section>

      {placement && <section className="k-section" id="el-plugs"><header><h2 className="k-h2">What unplugs</h2><span className="k-note">Nothing between two modules is soldered</span></header><Plugs ix={ix} placement={placement} plugs={plugs} /></section>}

      <section className="k-section" id="el-schematic">
        <header><h2 className="k-h2">Schematic</h2>{hasFile(manifest, "schematic.svg") && <a className="k-link" href={fileUrl(manifest!, "schematic.svg")} target="_blank" rel="noreferrer">Open the drawing for printing</a>}</header>
        <Schematic ix={ix} lit={lit} title={title} refOf={(id) => refs.get(id) ?? ""} pinOf={(id, pin) => padLabel(placement, id.slice(7), pin)} />
        <p className="k-note">Drawn here from the netlist, so it always matches the wires. Each horizontal line is one net, each dot a pin that joins it.</p>
      </section>

      <section className="k-section" id="el-nets"><header><h2 className="k-h2">Every net</h2><Kinds /></header><p className="k-note">Pins carry the marks of the drawings above and of the carrier itself: {(placement?.modules ?? []).map((m) => `${m.ref} ${m.title.charAt(0).toLowerCase()}${m.title.slice(1)}`).join(", ")}.</p><NetsTable ix={ix} lit={lit} placement={placement} /></section>
      <section className="k-section" id="el-pins"><header><h2 className="k-h2">Pin plan</h2></header><PinPlan ix={ix} lit={lit} placement={placement} /></section>
      <section className="k-section" id="el-power"><header><h2 className="k-h2">Power budget</h2></header><PowerBudget ix={ix} electrical={electrical} sheet={sheet} checks={pick(/elec\.(power|driver|current|rise|peak_heating|bus_drop|phase_r|schottky)/)} /></section>
      {(trace || electrical?.spice) && <section className="k-section"><header><h2 className="k-h2">Supply ripple</h2></header><Ripple trace={trace} electrical={electrical} checks={pick(/elec\.(bus_ripple|bus_sag|bulk_cap|cap_ripple|tvs)/)} /></section>}
      <section className="k-section" id="el-checks"><header><h2 className="k-h2">All circuit checks</h2></header><CheckMargins checks={checks} first={12} /></section>
    </div>
  );
}

const Kinds = () => <ul className="fig-legend">{Object.entries(KIND_WORD).map(([k, w]) => <li key={k}><i style={{ background: KIND_COLOR[k] }} />{w}</li>)}</ul>;

function LitCard({ ix, lit, title, placement }: { ix: ReturnType<typeof indexOf>; lit: ReturnType<typeof litOf>; title: (id: string) => string; placement: Placement | undefined }) {
  const n = lit.net ? ix.net.get(lit.net) : null, m = lit.module ? ix.module.get(lit.module) : null, on = (id: string) => (ix.netsOfModule.get(id) ?? []).map(netName);
  const ws = n ? ix.wiresOfNet.get(n.id) ?? [] : [], pl = m && placement?.modules.find((x) => x.id === m.id);
  return (
    <Plate role="card" seed="lit" hold={false} className="el-lit">
      {n ? <Commentable entity={n.id}><h3 className="k-h2">{title(n.id)}</h3>
        <dl className="el-facts"><div><dt>Kind</dt><dd>{KIND_WORD[n.kind]}</dd></div><div><dt>Wire</dt><dd>{n.wire_mm} mm</dd></div><div><dt>Carries at most</dt><dd>{withUnit(n.current_a, "A")}</dd></div><div><dt>Copper</dt><dd>{num(ws.reduce((a, w) => a + w.cut_mm, 0))} mm</dd></div></dl>
        <p className="k-note">{n.pins.map((p) => pinRef(p, placement)).join(", ")}</p></Commentable>
        : m ? <Commentable entity={m.id}><h3 className="k-h2">{pl?.ref ? `${pl.ref} ` : ""}{title(m.id)}</h3><p className="k-note">{pl?.name ? `${pl.name}. ` : ""}On the {m.side === "front" ? "motor side" : "cap side"}, joins {plural(on(m.id).length, "net")}: {on(m.id).join(", ")}.</p>
          {pl?.notes && pl.notes.length > 0 && <ul className="el-notes">{pl.notes.map((x) => <li key={x}>{x}</li>)}</ul>}</Commentable>
          : <><h3 className="k-h2">Point at something</h3><p>A wire or a board in the pictures, a line in the schematic, a row in the table of nets. The whole net lights up everywhere. Click to talk about it.</p></>}
    </Plate>
  );
}
