import { useEffect, useMemo, useState } from "react";
import {
  Bars, Bench, CheckMargins, BodePair, Commentable, ConfidenceMark, EntityLink, LAYERS, LayerArt, LinePlot, MarginBars, Plate, Radar, RichText, Scatter, Scope, ScopeBuffer, Share, StatusMark, StudyView, useArtifact, useDesign, useStudy,
  type BenchPage, type ControlData, type ScatterPoint, type Confidence, type Status, type Part,
} from "../../kit";

/** A made-up cloud so the scatter has something to show. Seeded, so it never changes. */
function cloud(): ScatterPoint[] {
  let s = 7;
  const r = () => ((s = (s * 16807) % 2147483647) / 2147483647);
  return Array.from({ length: 90 }, (_, i) => {
    const mass = 380 + r() * 560, torque = 0.5 + ((mass - 340) / 560) * 1.5 + (r() - 0.5) * 0.9, group = i % 2;
    return { x: mass, y: Math.max(0.3, torque), name: `Sample ${i + 1}`, group, out: torque < 0.8 || mass > 850, chosen: i === 41 };
  });
}

const LINES: BenchPage[] = [{ key: "a", say: "Do 1 of 1", text: "One thought per page, as large as the screen allows." }, { key: "b", say: "Cut", figure: { value: "84.9", unit: "mm" }, text: "A number that matters gets the top of the page." }, { key: "c", say: "Careful", text: "A warning is a page of its own and comes first.", tone: "warn" }];

export default function Kit() {
  const { manifest: m } = useDesign();
  const control = useArtifact<ControlData>("control.json").data, asm = useArtifact<{ parts: Part[] }>("assembly.json").data;
  const study = useStudy("face-width");
  const pts = useMemo(cloud, []);
  const buf = useMemo(() => new ScopeBuffer(2, 8000), []);
  const [run, setRun] = useState(true), [bench, setBench] = useState(-1);
  useEffect(() => {
    if (!run) return;
    let t = buf.last, y = 0, v = 0;
    const i = setInterval(() => { for (let k = 0; k < 17; k++) { t += 0.001; const ref = Math.sign(Math.sin(t * 1.6)) * 0.8; v += ((ref - y) * 420 - v * 26) * 0.001; y += v * 0.001; buf.push(t, [ref, y]); } }, 17);
    return () => clearInterval(i);
  }, [run, buf]);
  const series = useMemo(() => [{ name: "Target", quiet: true }, { name: "Oscillator", slot: 0 }], []);
  if (!m) return null;
  const two = { display: "grid", gap: 32, gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 420px), 1fr))" };
  return (
    <div className="page">
      <header style={{ display: "grid", gap: 8 }}><h1 className="k-h1">The kit</h1><p className="k-prose">Every shared piece a view can use, live. Plots marked “made up” carry invented data; the others read the joint on screen.</p></header>
      <section className="k-section"><header><h2 className="k-h2">Checks, and bench mode</h2><button className="k-btn small" onClick={() => setBench(0)}>Try bench mode</button></header>
        <CheckMargins checks={m.checks.slice(0, 12)} first={4} />
        {bench >= 0 && <Bench where={`Page ${bench + 1} of ${LINES.length}`} title="An example, not a real step" page={LINES[bench]} done={bench / LINES.length} canBack={bench > 0} next={bench === LINES.length - 1 ? "Done" : "Next"} onBack={() => setBench((n) => Math.max(0, n - 1))} onNext={() => setBench((n) => (n < LINES.length - 1 ? n + 1 : -1))} onClose={() => setBench(-1)} />}
      </section>
      <div style={two}>
        <Scope entity="plot:kit.scope" title="Scope, live (made up)" unit="rad" buffer={buf} series={series} window={4} tools={<button className="fig-btn" aria-pressed={!run} onClick={() => setRun(!run)}>{run ? "Hold" : "Run"}</button>} />
        {control?.steps[0] && <LinePlot entity={control.steps[0].id} title={control.steps[0].title} x={control.steps[0].t} xAxis={{ label: "Time", unit: "s" }} yAxis={{ unit: control.steps[0].unit }} series={control.steps[0].series.map((s, i) => ({ ...s, quiet: i === 0, slot: 0 }))} height={200} />}
        {control?.bode[0] && <BodePair data={control.bode[0]} />}
        <Scatter entity="plot:kit.scatter" title="Pareto scatter (made up)" points={pts} better={["less", "more"]} xAxis={{ label: "Mass", unit: "g" }} yAxis={{ label: "Continuous torque", unit: "Nm" }} />
        <Scatter title="Two groups, no edge (made up)" points={pts} groups={["Planetary", "Cycloidal"]} xAxis={{ label: "Mass", unit: "g" }} yAxis={{ label: "Continuous torque", unit: "Nm" }} height={260} />
        <Radar title="Radar (made up)" axes={[{ name: "Speed", worst: 0, best: 40, unit: "s" }, { name: "Accuracy", worst: 5, best: 0.1, unit: "%" }, { name: "Memory", worst: 900, best: 50, unit: "MB" }, { name: "Setup", worst: 60, best: 1, unit: "min" }, { name: "Licence", worst: 0, best: 3 }]}
          series={[{ name: "Tool A", values: [31, 1.2, 300, 5, 3] }, { name: "Tool B", values: [12, 0.4, 120, 32, 2] }]} />
        {asm && <Bars title="Heaviest parts" unit="g" bars={[...asm.parts].sort((a, b) => b.mass_g - a.mass_g).slice(0, 7).map((p) => ({ name: p.name, value: p.mass_g, entity: p.id }))} />}
        <LinePlot title="Three lines (made up)" x={[0, 1, 2, 3, 4, 5, 6]} xAxis={{ label: "Hours" }} yAxis={{ unit: "C" }} height={200} marks={[{ y: 80, label: "at most 80 °C" }]} series={[{ name: "Winding", y: [25, 48, 61, 68, 72, 74, 74.6] }, { name: "Housing", y: [25, 34, 40, 44, 46, 47, 47.2] }, { name: "Room", y: [25, 25, 25, 25, 25, 25, 25], quiet: true }]} />
      </div>
      <Share label="Mass by kind" unit="g" parts={[{ name: "Printed", value: 212 }, { name: "Motor", value: 163 }, { name: "Bearings", value: 96 }, { name: "Everything else", value: 60 }]} />
      {typeof study === "object" && <div className="k-section" style={{ maxWidth: 560 }}><header><h2 className="k-h2">Study</h2></header><StudyView study={study} /></div>}
      <div className="k-section">
        <header><h2 className="k-h2">Paper</h2><span className="k-note">Roles, not looks: every skin cuts and inks them in its own way</span></header>
        <div style={{ display: "grid", gap: 26, gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 250px), 1fr))", padding: "12px 6px" }}>
          <Plate role="note" seed="n"><b>note</b><p>Words somebody wrote: a brief, an instruction to quote.</p></Plate>
          <Plate role="card" seed="c"><b>card</b><p>A boxed detail or a decision.</p></Plate>
          <Plate role="dark" seed="d"><b>dark</b><p>The loud opposite of the page. One per screen.</p></Plate>
          <Plate role="talk" seed="t"><b>talk</b><p>Conversation, and nothing else.</p></Plate>
          <Plate role="shout" tone="fail" seed="s" style={{ padding: "14px 20px 16px" }}><b>shout, fail</b><p>One result with its tone.</p></Plate>
          <Plate role="shout" tone="unknown" seed="u" style={{ padding: "14px 20px 16px" }}><b>shout, unknown</b><p>Amber: somebody has to find out.</p></Plate>
          <p><Plate as="span" role="tag" seed="g" style={{ display: "inline-block" }}>tag</Plate></p>
        </div>
      </div>
      <div className="k-section">
        <header><h2 className="k-h2">Cut-outs</h2><span className="k-note">LayerArt: printed from the model on screen, for any design</span></header>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 12, background: "var(--ground)", padding: 16 }}>{LAYERS.map((l) => <LayerArt key={l.id} layer={l.id} style={{ width: 150, height: "auto" }} />)}</div>
      </div>
      <div className="k-section" style={{ maxWidth: 720 }}>
        <header><h2 className="k-h2">Asked for against got (made up)</h2></header>
        <MarginBars rows={[{ id: "check:kit.a", label: "Something that passes", wanted: "at least 3 Nm", got: "3.4 Nm", margin: 0.13, status: "pass" }, { id: "check:kit.b", label: "Something that fails", wanted: "at most 9.6 MPa", got: "10.4 MPa", margin: -0.08, status: "fail" }, { id: "check:kit.c", label: "Something nobody measured", wanted: "at most 16 mm", got: "not known", margin: null, status: "unknown" }]} />
      </div>
      <div className="k-section">
        <header><h2 className="k-h2">Marks and words</h2></header>
        <p style={{ display: "flex", gap: 18, flexWrap: "wrap" }}>{(["pass", "warn", "fail", "unknown"] as Status[]).map((s) => <StatusMark key={s} status={s} />)}</p>
        <p style={{ display: "flex", gap: 18, flexWrap: "wrap" }}>{(["datasheet", "measured", "vendor", "calculated", "estimate", "unknown"] as Confidence[]).map((c) => <ConfidenceMark key={c} confidence={c} />)}</p>
        <p>A number in a sentence can be pointed at: the sun gear is <Commentable as="span" look="inline" entity="param:reducer.face_mm">13 mm</Commentable> wide. A name can be a link: <EntityLink id="part:sun" />.</p>
        <RichText text={"The agent writes **plain Markdown**. Ids such as param:motor.Kt become links by themselves.\n\n1. Lists work\n2. So does `code`"} />
        <p style={{ display: "flex", gap: 8, flexWrap: "wrap" }}><button className="k-btn">Button</button><button className="k-btn solid">Main action</button><button className="k-btn pink">Decide</button><button className="k-btn" disabled>Not now</button><button className="k-btn small">Small</button></p>
      </div>
    </div>
  );
}
