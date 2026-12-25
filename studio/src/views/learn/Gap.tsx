/** Where the network is worse than the classic, from learn.json: by kind of task, under a hard shove, and episode by episode. */
import { useState } from "react";
import { CheckLine, Figure, go, linear, num, seriesColor, Tip, useEntity, useSize } from "../../kit";
import type { PlantFile } from "../../core";
import { Head, mrad, Row } from "../motion/bits";
import { setRig } from "../motion/twin";
import type { Kind, TaskReport, Worse } from "./types";

const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
const NAMES: Record<string, string> = { "sinusoids, no push": "Waves, left alone", "sinusoids, pushed": "Waves, pushed", "one move, no push": "One move, left alone", "one move, pushed": "One move, pushed" };

export function Gap({ r, plant }: { r: TaskReport; plant: PlantFile }) {
  const { by_kind: kinds, worse_for_policy: worse, shove } = r.exam, check = useEntity("check:learn.track_shove").check;
  if (!kinds?.length) return (
    <section className="k-section"><Head title="Where the network is worse" /><p className="k-note">The exam of this version did not write down what happened in each episode. Build the learn step again and this fills up.</p></section>
  );
  const behind = kinds.filter((k) => k.policy_rms_median > k.classic_rms_median), top = kinds.reduce((a, k) => (k.policy_peak_worst > a.policy_peak_worst ? k : a));
  return (
    <section className="k-section" id="ar-gap">
      <Head title="Where the network is worse" />
      <p className="k-prose">{behind.length ? <>On <b>{behind.length} of {kinds.length}</b> kinds of task the classic stays closer to the target.</> : "The classic is not typically closer on any kind of task."} The network's worst moment was <b>{mrad(top.policy_peak_worst)}</b> off, in “{(NAMES[top.kind] ?? top.kind).toLowerCase()}”. The classic was never more than <b>{mrad(Math.max(...kinds.map((k) => k.classic_peak_worst)))}</b> off.</p>
      <div className="ar-gap">
        <Pairs kinds={kinds} />
        <div className="ar-shove">
          <h3 className="k-h3">A hard shove on a heavy arm</h3>
          {shove && <table className="k-table"><thead><tr><th>{shove.episodes} episodes, pushed with 0.3 Nm or more</th><th className="n">Network</th><th className="n">Classic</th></tr></thead><tbody>
            <tr><td>Kept hold of the target</td><td className="n">{num(shove.policy_success * 100)}%</td><td className="n">{num(shove.classic_success * 100)}%</td></tr>
            <tr><td>Knocked off by, typical</td><td className="n">{mrad(shove.policy_peak_median)}</td><td className="n">{mrad(shove.classic_peak_median)}</td></tr>
            <tr><td>Knocked off by, worst</td><td className="n"><b>{mrad(shove.policy_peak_worst)}</b></td><td className="n"><b>{mrad(shove.classic_peak_worst)}</b></td></tr></tbody></table>}
          {check && <CheckLine c={check} />}
        </div>
      </div>
      {!!worse?.length && <Episodes rows={worse} plant={plant} />}
    </section>
  );
}

/** Two dots per task and the gap between them. One unit, one scale. */
function Pairs({ kinds }: { kinds: Kind[] }) {
  const [ref, w] = useSize<HTMLDivElement>(), [at, setAt] = useState<number | null>(null), rowH = 56, T = 8, H = T + kinds.length * rowH + 34, L = 6, R = 16;
  const top = Math.max(...kinds.flatMap((k) => [k.policy_rms_median, k.classic_rms_median])) * 1e3, sx = linear(0, top * 1.12, L, Math.max(L + 40, w - R), Math.max(3, Math.floor(w / 90)), false);
  const text = (k: Kind) => [{ name: "Network", color: seriesColor(0), text: mrad(k.policy_rms_median) }, { name: "Classic", color: seriesColor(1), text: mrad(k.classic_rms_median) }, { name: "network closer in", text: `${Math.round(k.policy_better * 100)}% of ${k.episodes}` }];
  return (
    <Figure entity="plot:learn.track_kinds" title="Typical error by kind of task" sub="Median rms distance from the target on joints neither has met. Left is better" legend={[{ name: "Network", color: seriesColor(0), mark: "dot" }, { name: "Classic", color: seriesColor(1), mark: "dot" }]}
      table={() => ({ head: [{ label: "Task" }, { label: "Episodes" }, { label: "Network, typical", unit: "mrad" }, { label: "Classic, typical", unit: "mrad" }, { label: "Network, 1 in 20 worse than", unit: "mrad" }, { label: "Classic, 1 in 20 worse than", unit: "mrad" }, { label: "Network, worst moment", unit: "mrad" }, { label: "Classic, worst moment", unit: "mrad" }, { label: "Network closer in", unit: "%" }],
        rows: kinds.map((k) => [NAMES[k.kind] ?? cap(k.kind), k.episodes, k.policy_rms_median * 1e3, k.classic_rms_median * 1e3, k.policy_rms_p95 * 1e3, k.classic_rms_p95 * 1e3, k.policy_peak_worst * 1e3, k.classic_peak_worst * 1e3, k.policy_better * 100]) })}>
      <div ref={ref} className="plot" style={{ height: H }} tabIndex={0} role="group" aria-label="Typical error of both controllers for each kind of task. Up and down arrow keys read the rows." onKeyDown={(e) => { const d = e.key === "ArrowDown" ? 1 : e.key === "ArrowUp" ? -1 : 0; if (d) { e.preventDefault(); setAt((v) => Math.max(0, Math.min(kinds.length - 1, (v ?? (d > 0 ? -1 : kinds.length)) + d))); } }} onBlur={() => setAt(null)}
        onPointerMove={(e) => { const y = e.clientY - e.currentTarget.getBoundingClientRect().top, i = Math.floor((y - T) / rowH); setAt(i >= 0 && i < kinds.length ? i : null); }} onPointerLeave={() => setAt(null)}>
        {w > 0 && <svg width={w} height={H} aria-hidden="true">
          {sx.ticks.map((t) => <g key={t}><line className="g" x1={sx(t)} x2={sx(t)} y1={T} y2={H - 32} /><text x={sx(t)} y={H - 16} textAnchor={t === 0 ? "start" : "middle"}>{num(t)}</text></g>)}
          <line className="ax" x1={L} x2={w - R} y1={H - 32} y2={H - 32} /><text className="unit" x={w - R} y={H - 2} textAnchor="end">Typical error, mrad</text>
          {kinds.map((k, i) => { const a = sx(k.policy_rms_median * 1e3), b = sx(k.classic_rms_median * 1e3), y = T + i * rowH + 38, far = Math.abs(a - b) > 26; return (
            <g key={k.kind} opacity={at == null || at === i ? 1 : 0.55}>
              <text className="lab" x={L + 2} y={T + i * rowH + 18} style={{ fontSize: 13.5 }}>{NAMES[k.kind] ?? cap(k.kind)}</text>
              <line x1={L} x2={Math.min(a, b)} y1={y} y2={y} stroke="var(--grid)" strokeWidth={1} /><line x1={a} x2={b} y1={y} y2={y} stroke="var(--quiet)" strokeWidth={5} />
              <circle className="ring" cx={b} cy={y} r={7} fill={seriesColor(1)} /><circle className="ring" cx={a} cy={y} r={7} fill={seriesColor(0)} />
              <text className="lab halo" x={Math.max(a, b) + 12} y={y + 4}>{far ? num(Math.max(k.policy_rms_median, k.classic_rms_median) * 1e3) : `network ${num(k.policy_rms_median * 1e3)}, classic ${num(k.classic_rms_median * 1e3)}`}</text>
              {far && <text className="lab halo" x={Math.min(a, b) - 12} y={y + 4} textAnchor="end">{num(Math.min(k.policy_rms_median, k.classic_rms_median) * 1e3)}</text>}
            </g>); })}
        </svg>}
        {at != null && w > 0 && <Tip x={sx(kinds[at].policy_rms_median * 1e3)} y={T + at * rowH + 6} w={w} title={NAMES[kinds[at].kind] ?? cap(kinds[at].kind)} rows={text(kinds[at])} />}
      </div>
    </Figure>
  );
}

function Episodes({ rows, plant }: { rows: Worse[]; plant: PlantFile }) {
  const v = (k: string) => plant.params[k].value;
  /** the live joint is set up like the one in the episode. Moment and length of the push are ours: the exam does not write them down */
  const fly = (e: Worse) => {
    setRig({ demo: { title: "Like one of its worst episodes", who: "learned", job: e.one_move ? "go" : "follow", payload: Math.max(0, Math.round((e.gravity_nm / (v("arm_l") * v("g")) - v("arm_m") / 2) * 100) / 100), friction: e.friction_nm / v("tc_out"), play: (e.play_deg * Math.PI) / 180 / v("backlash"), moves: e.one_move ? [[0.3, e.move_rad]] : [], shoves: e.push_nm ? [[1.6, e.push_nm, 0.6]] : [], end: 5 } });
    go({ view: "motion", at: undefined });
  };
  return (
    <div className="ar-eps">
      <h3 className="k-h3">The episodes it lost by most</h3>
      <div className="k-scroll k-scrollbar"><table className="k-table"><thead><tr><th>What was asked</th><th className="n">Network</th><th className="n">Classic</th><th className="n">Times worse</th><th className="n">Network at its worst</th><th className="n">Classic at its worst</th><th className="n">Load</th><th className="n">Friction</th><th className="n">Play</th></tr></thead>
        <tbody>{rows.map((e, i) => <Row key={i} entity="block:policy.track"><td className="ar-nw">{e.one_move ? `Move by ${num(e.move_rad)} rad` : "Follow waves"}{e.push_nm ? `, ${num(e.push_nm)} Nm push` : ""}{!e.policy_ok && <b> Lost the target</b>}<button className="k-link ar-fly" onClick={() => fly(e)} aria-label="Fly an episode like this one on the live joint" title="Sets load, friction and play on the live joint and lets the network fly something like it">Fly one like it</button></td><td className="n"><b>{mrad(e.policy_rms)}</b></td><td className="n">{mrad(e.classic_rms)}</td><td className="n">{num(Number((e.policy_rms / e.classic_rms).toPrecision(2)))}</td><td className="n">{mrad(e.policy_peak)}</td><td className="n">{mrad(e.classic_peak)}</td><td className="n">{num(e.gravity_nm)} Nm</td><td className="n">{num(e.friction_nm)} Nm</td><td className="n">{num(e.play_deg)}°</td></Row>)}</tbody></table></div>
    </div>
  );
}
