import { useMemo, type ReactNode } from "react";
import { act, api, ConfidenceMark, useCommentable, LinePlot, num, READ_ONLY, StatusMark, useDesign, useMode, withUnit } from "../../kit";
import { BOUNDS, FREE, NOT_TRUSTED, type FreeKey } from "./fit";
import { IDENT_PHASE } from "./proto";
import type { Rig } from "./rig";

const ROW: Record<FreeKey, { id: string; title: string; unit: string; scale?: number; shown?: string }> = {
  tc_out: { id: "param:plant.tc_out", title: "Gearbox sticking friction (Coulomb)", unit: "Nm" },
  b_out: { id: "param:plant.b_out", title: "Gearbox viscous friction", unit: "Nm s/rad" },
  backlash: { id: "param:plant.backlash", title: "Play at the output", unit: "°", scale: 180 / Math.PI },
};

function FitRow({ id, cells }: { id: string; cells: ReactNode }) { const { props } = useCommentable(id); return <tr {...props}>{cells}</tr>; }

export function IdentPanel({ rig, virtual, run }: { rig: Rig; virtual: boolean; run: (f: () => Promise<unknown>) => void }) {
  const st = rig.identState, live = rig.live, armed = live?.state === 2, { design } = useDesign(), mode = useMode();
  const res = st.result, truth = rig.virtual?.truth;
  const it = st.iters;
  const x = useMemo(() => it.map((i) => i.iter), [it]);
  const series = useMemo(() => FREE.map((k, n) => ({ name: ROW[k].title.split(" (")[0], slot: n, y: it.map((i) => i.theta[k] / it[0].theta[k]) })), [it]);
  const phase = live && live.state === 4 ? IDENT_PHASE[live.ident] : "";
  const elapsed = st.started != null ? Math.max(0, rig.tNow - st.started) : 0;
  const good = res ? FREE.filter((k) => res.identified[k]) : [];
  return (
    <section className="k-section"><header><h2 className="k-h2">Identify the friction</h2></header>
      <p className="k-prose">The joint pushes itself through slow ramps until it breaks free, then steps its speed up and down, then shakes gently. The studio replays the current it used through the physics model of this design, window by window, and adjusts friction until the model moves the way the joint did.{virtual ? " On the virtual joint the routine runs eight times faster than real time." : " The routine takes about 45 seconds and moves the arm about 0.6 rad either side of where it starts."}</p>
      <div className="hw-row">
        <button className="k-btn solid" disabled={!armed || st.phase === "running" || st.phase === "fitting"} onClick={() => run(() => rig.runIdent())}>Run identification</button>
        {!armed && st.phase === "idle" && <span className="k-note">Arm the joint first. It must hang free, with nothing in the way.</span>}
        {st.phase === "running" && <span className="k-num"><b>{phase || "starting"}</b>, {num(elapsed)} s of joint time{virtual ? "" : " of about 45"}</span>}
        {st.phase === "fitting" && <span className="k-num"><b>Fitting</b>, step {it.length}</span>}
      </div>
      {st.phase === "failed" && <p className="hw-err" role="alert"><StatusMark status="fail" bare /><span>{st.error}</span></p>}
      {(res || it.length > 0) && (
        <div className="hw-fit">
          <div className="k-scroll"><table className="k-table">
            <thead><tr><th>Number</th><th className="n">The design's guess</th><th className="n">Now</th><th>How sure</th>{virtual && <th className="n">Hidden truth</th>}</tr></thead>
            <tbody>{FREE.map((k) => {
              const r = ROW[k], sc = r.scale ?? 1, now = (it.at(-1)?.theta[k] ?? it[0]?.theta[k] ?? 0) * sc, g = (it[0]?.theta[k] ?? 0) * sc;
              const sig = res?.sigma[k], id = res?.identified[k];
              return (
                <FitRow key={k} id={r.id} cells={<>
                  <td><b style={{ fontWeight: 650 }}>{r.title}</b></td>
                  <td className="n">{withUnit(g, r.unit)}</td>
                  <td className="n"><b>{withUnit(now, r.unit)}</b>{sig != null && <span className="k-note"> ±{num(sig * 100)}%</span>}</td>
                  <td>{res ? (id ? (virtual ? <span>found by the fit</span> : <ConfidenceMark confidence="measured" />) : <><ConfidenceMark confidence="unknown" /><span className="k-note hw-nt">{Math.abs(Math.log(res.est[k] / BOUNDS[k][0] / res.guess[k])) < 0.02 ? "stuck at the lowest value the fit allows" : "this run cannot tell"}</span></>) : <span className="k-note">fitting…</span>}</td>
                  {virtual && <td className="n">{res && truth ? withUnit(truth[k] * sc, r.unit) : <span className="k-note">after the fit</span>}</td>}
                </>} />
              );
            })}</tbody>
          </table></div>
          {FREE.filter((k) => NOT_TRUSTED[k]).map((k) => <p key={k} className="k-note"><b>{ROW[k].title}.</b> {NOT_TRUSTED[k]}</p>)}
          {it.length > 1 && <LinePlot entity="plot:hardware.fit" title="From guess to measurement" sub="Each number relative to the design's guess (1 = no change), after every step of the fit." x={x} xAxis={{ label: "Step" }} yAxis={{ label: "Estimate over guess" }} series={series} dots height={190} />}
          {it.length > 1 && <LinePlot entity="plot:hardware.fit_cost" title="How far the model is from the joint" sub="Typical difference between simulated and measured angle, in encoder steps. Pure sensor noise would sit near 0.3." x={x} xAxis={{ label: "Step" }} yAxis={{ label: "Difference", unit: "steps" }} series={[{ name: "Difference", slot: 3, y: it.map((i) => i.cost) }]} height={160} dots />}
          {res && <p className="k-note">{res.windows} windows of 0.25 s, fitted in {num(res.seconds)} s. The difference fell from {num(res.startSteps)} to {num(res.residualSteps)} encoder steps. {good.length ? `${good.length === FREE.length ? "Every" : `${good.length} of ${FREE.length}`} number${good.length === 1 ? " is" : "s are"} pinned down.` : "None of the numbers is pinned down by this run."} Stiffness and play need the motor-side encoder, which this fit does not use.</p>}
          {res && (
            <div className="hw-row">
              <button className="k-btn pink" disabled={mode !== "live" || virtual || good.length === 0} title={virtual ? "Numbers from a virtual joint are not measurements" : mode !== "live" ? READ_ONLY : undefined}
                onClick={() => void act(() => api.build(design, Object.fromEntries(good.map((k) => [ROW[k].id, Number(res.est[k].toPrecision(4))]))), "Building a version with the measured friction. It will appear next to this one.")}>Propose the measured numbers as a new version</button>
              {virtual && <span className="k-note">Not offered for the virtual joint: its numbers are made up on purpose.</span>}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
