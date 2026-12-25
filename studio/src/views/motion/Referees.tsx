/** Can this physics be trusted? What nobody has measured yet comes first, then three programs that worked out the same joint on their own. */
import { useMemo, useState } from "react";
import { CheckLine, hasFile, layersOf, limitText, LinePlot, num, sortChecks, StatusMark, useArtifact, useDesign, withUnit } from "../../kit";
import { mrad, Row, Seg } from "./bits";

type Runs = { q: number[]; w: number[]; iq?: number[] };
interface Cross { scenarios: { id: string; title: string; seconds: number; judged?: boolean; series: { t: number[]; rust: Runs; openmodelica?: Runs; mujoco?: Runs } }[]; method?: string; not_compared?: string[] }
const NAME: Record<string, string> = { drive: "Drive", voltage: "Voltage", fall: "Fall", stall: "Stall", tipping: "Tipping point" };
const WHAT = { q: { name: "Angle", unit: "rad" }, w: { name: "Speed", unit: "rad/s" }, iq: { name: "Current", unit: "A" } } as const;

export function Referees() {
  const { manifest } = useDesign(), has = hasFile(manifest, "crosscheck.json"), x = useArtifact<Cross>(has ? "crosscheck.json" : "plant.json"), data = has ? x.data : undefined;
  const [id, setId] = useState(""), [sig, setSig] = useState<keyof typeof WHAT>("q");
  const checks = useMemo(() => sortChecks((manifest?.checks ?? []).filter((c) => layersOf(c)[0] === "load")), [manifest]);
  const runs = data?.scenarios?.filter((s) => s.series?.rust?.q?.length) ?? [], s = runs.find((r) => r.id === id) ?? runs[0];
  const d = useMemo(() => {
    if (!s) return null;
    const base = s.series.rust[sig], gap = (o?: Runs) => (o?.[sig] && base ? o[sig]!.map((v, i) => (v - base[i]) * (sig === "q" ? 1e3 : 1)) : null);
    return { base, om: gap(s.series.openmodelica), mj: gap(s.series.mujoco) };
  }, [s, sig]);
  const limit = manifest?.checks.find((c) => c.id === "check:model.openmodelica")?.limit, biggest = d ? Math.max(0, ...[d.om, d.mj].flatMap((y) => (y ? [Math.max(...y.map(Math.abs))] : []))) : 0;
  return (
    <div className="mo-ref">
      <div className="mo-ref-l">
        <p className="k-prose">The physics depends on the numbers that go in.{checks.some((c) => c.status !== "pass") ? " Those that nobody has measured yet come first. The exams vary them, because their real values are not known." : ""}</p>
        <div className="mo-checks">{checks.filter((c) => c.status !== "pass").map((c) => <CheckLine key={c.id} c={c} />)}{!checks.length && <p className="k-note">No check of this version speaks about the physics.</p>}</div>
        <table className="k-table"><thead><tr><th>What holds</th><th className="n">Found</th><th className="n">Allowed</th></tr></thead>
          <tbody>{checks.filter((c) => c.status === "pass" && /model\.|physics_gap/.test(c.id)).map((c) => <Row key={c.id} entity={c.id}><td className="mo-ok"><StatusMark status="pass" bare /><span>{c.title}</span></td><td className="n"><b>{withUnit(c.value, c.unit)}</b></td><td className="n">{limitText(c)}</td></Row>)}</tbody></table>
      </div>
      <div className="mo-ref-r">
        {!s || !d ? <p className="k-note">{x.loading ? "Loading…" : "The step “plant” wrote no cross-check for this version, so nobody has worked out the same joint independently."}</p> : <>
          <div className="mo-row"><Seg label="Test" value={s.id} onPick={setId} of={runs.map((r) => ({ id: r.id, name: NAME[r.id] ?? r.title.split(":")[0] }))} /><Seg label="Signal" value={sig} onPick={setSig} of={(Object.keys(WHAT) as (keyof typeof WHAT)[]).filter((k) => s.series.rust[k]).map((k) => ({ id: k, name: WHAT[k].name }))} /></div>
          <LinePlot entity="plot:crosscheck.run" title={s.title.split(":")[0]} sub={s.title.includes(":") ? s.title.slice(s.title.indexOf(":") + 2, undefined).replace(/^./, (c) => c.toUpperCase()) : undefined} height={190} x={s.series.t} xAxis={{ label: "Time", unit: "s" }} yAxis={{ label: WHAT[sig].name, unit: WHAT[sig].unit }} series={[{ name: "The studio's physics", y: d.base!, slot: 0 }]} />
          {(d.om || d.mj) && <LinePlot entity="check:model.openmodelica" title="How far the other two are from it" sub={sig === "q" && limit != null && s.judged !== false ? `The angle may differ by at most ${num(limit)} mrad, one step of the output encoder` : s.judged === false ? "Shown, not judged" : "Same inputs, same time"} height={190} x={s.series.t} xAxis={{ label: "Time", unit: "s" }} yAxis={{ label: "Difference", unit: sig === "q" ? "mrad" : WHAT[sig].unit }}
            series={[...(d.om ? [{ name: "OpenModelica", y: d.om, slot: 1 }] : []), ...(d.mj ? [{ name: "MuJoCo", y: d.mj, slot: 2 }] : [])]} marks={sig === "q" && limit != null && biggest > limit * 0.4 ? [{ y: limit, label: `at most ${num(limit)} mrad` }, { y: -limit }] : undefined} />}
          <p className="k-note">{sig === "q" ? `Largest difference in this test: ${mrad(biggest / 1e3)}. ` : ""}Three programs that share no code solve the same equations with the same estimated parameters. If they agree, the maths is right, but the friction of your print is still not known.</p>
          {!!data?.not_compared?.length && <details className="k-note mo-more"><summary>What is not compared</summary><ul>{data.not_compared.map((t) => <li key={t}>{t}</li>)}</ul></details>}</>}
      </div>
    </div>
  );
}
