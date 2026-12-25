/** What carries the load, what is stressed, and what breaks first. */
import { Bars, CheckMargins, EntityLink, go, hasFile, headline, LayerFails, layerOf, num, Plate, useArtifact, useDesign, withUnit } from "../../kit";
import { StressStage } from "./StressStage";
import type { StressFile } from "./types";
import "./st.css";

const QUALITY = /convergence|equilibrium|balance/;
export default function View() {
  const { manifest } = useDesign(), file = useArtifact<StressFile>("stress.json"), s = file.data;
  const repair = useArtifact<{ faults?: { id: string; part: string }[] }>(hasFile(manifest, "repair.json") ? "repair.json" : "stress.json").data;
  if (!s && file.loading) return <p className="k-note">Loading…</p>;
  const pick = (yes: RegExp, no?: RegExp) => (manifest?.checks ?? []).filter((c) => yes.test(c.id) && !no?.test(c.id));
  const strong = (manifest?.checks ?? []).filter((c) => (/^check:(stress|repair\.fuse)/.test(c.id) || layerOf(c) === "output") && !QUALITY.test(c.id)), sure = pick(/^check:(stress|repair)\..*(convergence|equilibrium)/), fuse = s?.fuse, order = [...(fuse?.order ?? [])], top = fuse?.torque_peak_nm ?? manifest?.metrics.torque_peak_nm;
  // two torques: the one every page shows, and the higher estimate the strength of the parts is judged by
  const does = manifest ? headline(manifest, "torque_peak_nm") : null, differs = does != null && top != null && num(does) !== num(top);
  const fault = fuse && repair?.faults?.find((f) => f.part === fuse.part || `part:${f.part}` === fuse.part);
  if (fuse && !order.some((b) => b.part === fuse.part && b.breaks_at_nm === fuse.breaks_at_nm)) order.unshift({ part: fuse.part, what: "gives way", breaks_at_nm: fuse.breaks_at_nm, method: "" });
  order.sort((a, b) => a.breaks_at_nm - b.breaks_at_nm);
  // the ones that matter stand near the torque the joint can make; what holds six times as much is only named
  const close = order.filter((b, i) => i < 2 || !top || b.breaks_at_nm < 6 * top), rest = order.slice(close.length);
  const need = Object.entries(s?.required_safety_factors ?? {}), title = (id: string) => manifest?.entities.find((e) => e.id === id)?.title ?? id.replace("part:", "").replace(/_/g, " ");
  return (
    <div className="page st">
      <LayerFails layer="output" />
      {s ? <StressStage s={s} first={fuse && s.legends[fuse.part] ? fuse.part : undefined} /> : <div className="k-empty"><b>No stress picture in this version.</b><span className="k-note">The step “Stress” runs the finite-element solver, paints the result on the parts and works out what breaks first. The simpler checks below are already there.</span></div>}

      {order.length > 1 && <section className="k-section"><header><h2 className="k-h2">What breaks first</h2><span className="k-note">Torque at the output at which each part gives way</span></header>
        <div className="st-first">
          <Bars unit="Nm" max={close.at(-1)!.breaks_at_nm} bars={close.map((b, i) => ({ key: `${b.part}${i}`, name: <><b>{title(b.part)}</b> <span className="k-note">{b.what}</span></>, value: b.breaks_at_nm, entity: b.part, limit: top, sense: "min", quiet: b.part !== fuse?.part || b.breaks_at_nm !== fuse?.breaks_at_nm }))} />
          {fuse && <Plate role="dark" seed="fuse" as="aside" className="st-fuse"><h3 className="k-h2">Meant to break</h3>
            <p className="st-big">{num(fuse.breaks_at_nm)} <small>Nm</small></p>
            <p><EntityLink id={fuse.part} /> goes first, so the gears and the motor survive a crash.{fuse.range_nm && ` The estimate is loose: anywhere from ${num(fuse.range_nm[0])} to ${withUnit(fuse.range_nm[1], "Nm")}.`}</p>
            {fault && <button className="k-btn small" onClick={() => go({ view: "broke", at: `~${fault.id}` })}>How to swap it</button>}</Plate>}
        </div>
        {top != null && <p className="k-note">The tick is the hardest push to be ready for, {withUnit(top, "Nm")}. {differs && `The number at the top of this page is ${withUnit(does, "Nm")}: the steps differ in how much torque they expect to lose in the gears, and for strength the higher one counts. `}Every bar should pass the tick.{rest.length > 0 && ` The rest holds ${withUnit(rest[0].breaks_at_nm, "Nm")} or more: ${[...new Set(rest.map((b) => title(b.part).toLowerCase()))].join(", ")}.`} These are estimates: no part has been broken on purpose yet.</p>}
      </section>}

      <section className="k-section"><header><h2 className="k-h2">How much is left</h2>{need.length > 0 && <span className="k-note">Safety factors asked for: {need.map(([k, v]) => `${k.replace(/_/g, " ")} at least ${v}`).join(", ")}</span>}</header>
        <CheckMargins checks={strong} empty="The stress step has not judged any part yet." /></section>

      {sure.length > 0 && <section className="k-section"><header><h2 className="k-h2">Can you trust the calculation?</h2></header>
        <p className="k-prose">A finite-element answer depends on how finely the part is cut up, and the forces on it have to cancel. Both are checked.</p><CheckMargins checks={sure} /></section>}
    </div>
  );
}
