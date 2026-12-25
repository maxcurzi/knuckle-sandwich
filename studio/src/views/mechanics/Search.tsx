/** The sizing search: every design it kept, what it cost, why the rest died. Click a point to read it and propose it as a new version. */
import { useMemo, useState } from "react";
import { act, api, Commentable, Figure, linear, num, paretoEdge, Pin, pinTo, Plate, plural, READ_ONLY, seriesColor, StatusMark, Tip, unitText, useDesign, useMode, usePlotPins, useSize, withUnit, metricInfo, type DesignPoint, type ScatterPoint } from "../../kit";
import { samePoint } from "./lib";
import type { Candidate, ParetoFile } from "./types";

const AXES = ["bom_gbp", "mass_g", "backlash_deg", "od_mm", "length_mm", "efficiency", "torque_peak_nm", "tw_c"];
const SHORT: Record<string, string> = { bom_gbp: "Parts cost", mass_g: "Mass", backlash_deg: "Play", od_mm: "Diameter", length_mm: "Length", efficiency: "Efficiency", torque_peak_nm: "Peak torque", tw_c: "Winding temperature" };
const BETTER: Record<string, "less" | "more"> = { bom_gbp: "less", mass_g: "less", backlash_deg: "less", od_mm: "less", length_mm: "less", efficiency: "more", torque_peak_nm: "more", tw_c: "less" };
const label = (k: string) => SHORT[k] ?? metricInfo(k).label;
const unit = (k: string) => (k === "bom_gbp" ? "GBP" : k === "efficiency" ? "" : metricInfo(k).unit);

/** The changes that turn the current design into this candidate, as the build API wants them. */
export function changesFor(c: Candidate, cur: DesignPoint): Record<string, unknown> {
  const ch: Record<string, unknown> = {};
  if (c.motor !== cur.motor) ch["param:motor"] = c.motor;
  if (c.driver !== cur.driver) ch["param:driver"] = c.driver;
  if (c.family !== cur.reducer_type) ch["param:reducer.type"] = c.family;
  if (c.ratio !== cur.ratio) ch["param:reducer.ratio"] = c.ratio;
  if (c.material_gears !== cur.material_gears) ch["param:material.gears"] = c.material_gears;
  if (c.material_housing !== cur.material_housing) ch["param:material.housing"] = c.material_housing;
  const keys = c.family === "planetary" ? ["zs", "zp", "zr", "module", "n_planets", "face_mm", "pa_deg", "helix_deg"] : ["R_mm", "N", "Rr_mm", "E_mm", "disc_mm", "n_pins"];
  for (const k of keys) if (c.reducer[k] != null && (c.family !== cur.reducer_type || cur.reducer[k] !== c.reducer[k])) ch[`param:reducer.${k}`] = c.reducer[k];
  return ch;
}

/** Tick labels with as many decimals as the spacing needs, so that 130 and 130.5 never both read 130. */
const tick = (ticks: number[], t: number) => { const step = ticks.length > 1 ? Math.abs(ticks[1] - ticks[0]) : 1; return t.toFixed(Math.max(0, Math.min(4, -Math.floor(Math.log10(step) + 1e-9)))); };

export function Search({ data, size }: { data: ParetoFile; size: DesignPoint }) {
  const [xk, setX] = useState("bom_gbp"), [yk, setY] = useState("mass_g");
  const [pick, setPick] = useState<string | null>(data.best);
  const [hot, setHot] = useState<number | null>(null);
  const [ref, w] = useSize<HTMLDivElement>();
  const placed = usePlotPins("plot:sizing.pareto");
  const fams = useMemo(() => [...new Set(data.candidates.map((c) => c.family))], [data]);
  // several candidates can share gears and motor and differ only in the driver or the housing: one of them is the design
  const now = useMemo(() => { const same = data.candidates.filter((c) => samePoint(c, size)); return (same.find((c) => c.driver === size.driver && c.material_housing === size.material_housing) ?? same[0])?.id; }, [data, size]);
  const pts: (ScatterPoint & { c: Candidate })[] = useMemo(() => data.candidates.map((c) => ({
    c, x: c.metrics[xk], y: c.metrics[yk], name: `${c.family} ${c.motor}, ${num(c.ratio)} : 1`, group: fams.indexOf(c.family), chosen: c.id === now, out: Object.values(c.violations).some((v) => v > 0),
  })).filter((p) => Number.isFinite(p.x) && Number.isFinite(p.y)), [data, xk, yk, fams, now]);
  const H = 320, L = 52, R = 18, T = 22, B = 36;
  const g = useMemo(() => {
    if (!w || !pts.length) return null;
    const ext = (f: (p: (typeof pts)[number]) => number): [number, number] => { const v = pts.map(f), a = Math.min(...v), b = Math.max(...v), p = (b - a) * 0.08 || Math.abs(a) * 0.1 || 1; return [a - p, b + p]; };
    const sx = linear(...ext((p) => p.x), L, w - R, Math.max(3, Math.floor(w / 100)), false), sy = linear(...ext((p) => p.y), H - B, T, 5, false);
    const edge = paretoEdge(pts, [BETTER[xk] ?? "less", BETTER[yk] ?? "less"]);
    return { sx, sy, edge: new Set(edge), line: edge };
  }, [w, pts, xk, yk]);
  const cur = pick ? data.candidates.find((c) => c.id === pick) : null;
  const best = data.candidates.find((c) => c.id === data.best)!;
  const find = (x: number, y: number) => { let b: number | null = null, d = 18 * 18; pts.forEach((p, i) => { const q = (g!.sx(p.x) - x) ** 2 + (g!.sy(p.y) - y) ** 2; if (q < d) { d = q; b = i; } }); return b; };
  const dead = data.deaths.filter((d) => d.count > 0).slice(0, 8), top = dead[0]?.count || 1;
  return (
    <div className="me-search">
      <p className="k-lead">The search tried {data.stats.space.toLocaleString("en-GB")} combinations of motor, gearbox and material in {num(data.stats.seconds)} s. {data.stats.variants_valid.toLocaleString("en-GB")} of the gearbox variants had tooth and lobe geometry that works. The {data.candidates.length} on the plot are the best scorers and the edge where nothing beats them on cost, mass, play, size and margin.</p>
      <div className="me-axes">
        <label>Across <select value={xk} onChange={(e) => setX(e.target.value)}>{AXES.map((k) => <option key={k} value={k}>{label(k)}</option>)}</select></label>
        <label>Up <select value={yk} onChange={(e) => setY(e.target.value)}>{AXES.map((k) => <option key={k} value={k}>{label(k)}</option>)}</select></label>
      </div>
      <Figure entity="plot:sizing.pareto" title="Every design that survived" sub="Hollow rings break a requirement. The line is the edge where nothing is better on both axes. The large dot is the design you have now."
        legend={fams.map((f, i) => ({ name: f, color: seriesColor(i), mark: "dot" }))}
        table={() => ({ head: [{ label: "Design" }, { label: label(xk), unit: unit(xk) }, { label: label(yk), unit: unit(yk) }, { label: "Meets every limit" }], rows: pts.map((p) => [p.name, p.x, p.y, p.out ? "no" : "yes"]) })}>
        <div ref={ref} className="plot pick" style={{ height: H }} role="group" tabIndex={0} aria-label={`${pts.length} designs, ${label(yk)} against ${label(xk)}. Click one to read it.`}
          onPointerMove={(e) => { if (e.pointerType !== "touch" && g) { const r = e.currentTarget.getBoundingClientRect(); setHot(find(e.clientX - r.left, e.clientY - r.top)); } }}
          onPointerLeave={() => setHot(null)}
          onClick={(e) => { if (!g || (e.target as Element).closest("button")) return; const r = e.currentTarget.getBoundingClientRect(), i = find(e.clientX - r.left, e.clientY - r.top); if (i != null) setPick(pts[i].c.id); }}
          onKeyDown={(e) => { if (e.key === "ArrowRight" || e.key === "ArrowLeft") { e.preventDefault(); const o = pts.map((_, i) => i).sort((a, b) => pts[a].x - pts[b].x), k = hot == null ? -1 : o.indexOf(hot); const n = o[Math.max(0, Math.min(o.length - 1, k + (e.key === "ArrowRight" ? 1 : -1)))]; setHot(n); setPick(pts[n].c.id); } }}>
          {g && <svg width={w} height={H} aria-hidden="true">
            {g.sy.ticks.map((t) => <g key={t}><line className="g" x1={L} x2={w - R} y1={g.sy(t)} y2={g.sy(t)} /><text x={L - 7} y={g.sy(t) + 4} textAnchor="end">{tick(g.sy.ticks, t)}</text></g>)}
            {g.sx.ticks.map((t) => <g key={t}><line className="g" y1={T} y2={H - B} x1={g.sx(t)} x2={g.sx(t)} /><text x={g.sx(t)} y={H - B + 16} textAnchor="middle">{tick(g.sx.ticks, t)}</text></g>)}
            <text className="unit" x={L} y={12}>{[label(yk), unitText(unit(yk))].filter(Boolean).join(", ")}</text>
            <text className="unit" x={w - R} y={H - 3} textAnchor="end">{[label(xk), unitText(unit(xk))].filter(Boolean).join(", ")}</text>
            {g.line.length > 1 && <path d={g.line.map((q, i) => `${i ? "L" : "M"}${g.sx(q.x).toFixed(1)} ${g.sy(q.y).toFixed(1)}`).join("")} fill="none" stroke="var(--ink)" strokeWidth="1.5" />}
            {pts.map((p, i) => p.c.id === pick || p.chosen ? null : p.out
              ? <circle key={i} cx={g.sx(p.x)} cy={g.sy(p.y)} r="4" fill="none" stroke={seriesColor(p.group ?? 0)} strokeWidth="1.8" />
              : <circle key={i} className="ring" cx={g.sx(p.x)} cy={g.sy(p.y)} r={g.edge.has(p) ? 6 : 4.5} fill={seriesColor(p.group ?? 0)} opacity={g.edge.has(p) ? 1 : 0.6} />)}
            {pts.map((p, i) => p.chosen && <g key={i}><circle className="ring" cx={g.sx(p.x)} cy={g.sy(p.y)} r="9" fill="var(--ink)" /><text className="lab halo" x={g.sx(p.x) + (g.sx(p.x) > w * 0.6 ? -14 : 14)} y={g.sy(p.y) - 9} textAnchor={g.sx(p.x) > w * 0.6 ? "end" : "start"}>current design</text></g>)}
            {pts.map((p, i) => p.c.id === pick && <circle key={i} cx={g.sx(p.x)} cy={g.sy(p.y)} r="12" fill="none" stroke="var(--pink)" strokeWidth="4" />)}
            {hot != null && <circle cx={g.sx(pts[hot].x)} cy={g.sy(pts[hot].y)} r="11" fill="none" stroke="var(--ink)" strokeWidth="2" />}
          </svg>}
          {g && placed.map((q) => <Pin key={q.id} x={g.sx(q.x)} y={g.sy(q.y)} n={q.n} onClick={() => pinTo("plot:sizing.pareto", q.x, q.y)} label="Open the comment pinned here" />)}
          {g && hot != null && <Tip x={g.sx(pts[hot].x)} y={g.sy(pts[hot].y)} w={w} title={pts[hot].name} rows={[{ name: label(yk), text: withUnit(pts[hot].y, unit(yk)) }, { name: label(xk), text: withUnit(pts[hot].x, unit(xk)) }, ...(pts[hot].out ? [{ name: "Breaks", text: Object.entries(pts[hot].c.violations).filter(([, v]) => v > 0).map(([k]) => metricInfo(k.replace(/_max.*|_min.*/, "")).label).join(", ") || "a limit" }] : [])]} />}
        </div>
      </Figure>
      {cur && <Detail c={cur} best={best} size={size} xk={xk} yk={yk} onClose={() => setPick(null)} />}
      <section className="me-dead">
        <h3 className="k-h3">Why the others died</h3>
        <p className="k-note">Of the {data.stats.space.toLocaleString("en-GB")} combinations, how many each rule removed first. A design can break several rules; it is counted at the first.</p>
        <ul className="me-deaths">{dead.map((d, i) => (
          <Commentable as="li" look="row" key={i} entity="plot:sizing.pareto">
            <span><b>{d.family}</b>: {d.reason}{d.requirement !== "geometry" && <span className="k-note"> (needs: {d.requirement.replace(/_/g, " ")})</span>}</span>
            <span className="me-bar"><i style={{ width: `${(d.count / top) * 100}%` }} /></span><span className="k-num me-n">{d.count.toLocaleString("en-GB")}</span>
          </Commentable>))}</ul>
        {data.infeasible && <p className="me-warn"><StatusMark status="fail" label="No design meets every requirement" /><span>{data.infeasible.note ?? ""}</span></p>}
        {Object.keys(data.space.excluded_motors).length > 0 && <p className="k-note">Left out of the search: {Object.entries(data.space.excluded_motors).map(([m, why]) => `${m} (${why})`).join("; ")}.</p>}
      </section>
    </div>
  );
}

function Detail({ c, best, size, xk, yk, onClose }: { c: Candidate; best: Candidate; size: DesignPoint; xk: string; yk: string; onClose: () => void }) {
  const { design } = useDesign(), live = useMode() === "live";
  const same = samePoint(c, size), ch = changesFor(c, size), n = Object.keys(ch).length;
  const keys = ["torque_peak_nm", "torque_cont_nm", "mass_g", "bom_gbp", "backlash_deg", "od_mm", "length_mm", "efficiency", "tw_c"];
  const broken = Object.entries(c.violations).filter(([, v]) => v > 0);
  const lose = Object.keys(c.terms).map((k) => ({ k, d: c.terms[k] - best.terms[k] })).sort((a, b) => b.d - a.d).filter((x) => x.d > 0.02).slice(0, 3);
  const TERM: Record<string, string> = { cost: "parts cost", mass: "mass", length: "length", od: "diameter", backlash: "play", margin: "safety margin", risk: "supply risk", unc: "how many numbers are guesses", eff: "efficiency" };
  return (
    <Plate role="card" seed="detail" hold={false} className="me-detail">
      <header><h3 className="k-h3">{c.family} gearbox, {c.motor}, {num(c.ratio)} : 1, {c.material_gears} gears</h3><button className="k-btn small" onClick={onClose}>Close</button></header>
      <div className="k-scroll"><table className="k-table"><thead><tr><th /><th className="n">This design</th><th className="n">Current design, as the search estimated it</th></tr></thead>
        <tbody>{keys.map((k) => { const cur = size.predicted[k]; return <tr key={k} className={k === xk || k === yk ? "me-axis" : ""}><td>{label(k)}</td><td className="n">{withUnit(c.metrics[k], unit(k))}</td><td className="n">{cur == null ? "" : withUnit(cur, unit(k))}</td></tr>; })}</tbody></table></div>
      <p className="k-note">Both columns are the search's own quick estimates, so they can be compared with each other. The later steps work the current design out in detail: those numbers are on the other pages, and they are the ones that count.</p>
      <p>{same ? "This is the design you have now." : c.id === best.id ? "This is the design the search ranked first." : lose.length ? <>It ranked below the best because of {lose.map((x) => TERM[x.k] ?? x.k).join(", ")}.</> : "It scores almost the same as the best."}{" "}
        {broken.length > 0 ? <b>It breaks {plural(broken.length, "requirement")}: {broken.map(([k]) => k.replace(/_/g, " ")).join(", ")}.</b> : "It meets every requirement."} Limited by: {Object.values(c.limits).join(", ")}.</p>
      <div className="me-row">
        <button className="k-btn pink" disabled={!live || same || n === 0} title={live ? same ? "Already the current design" : undefined : READ_ONLY}
          onClick={() => act(() => api.build(design, ch), "Building this design as a new version. It will appear next to the current one.")}>Propose this design</button>
        <button className="k-btn" onClick={() => pinTo("plot:sizing.pareto", c.metrics[xk], c.metrics[yk])}>Comment on this point</button>
        <span className="k-note">{same ? "" : `${plural(n, "change")}: ${Object.entries(ch).map(([k, v]) => `${k.slice(6)} ${v}`).join(", ")}`}</span>
      </div>
    </Plate>
  );
}
