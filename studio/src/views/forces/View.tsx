/** What carries the pull: nine links in a chain, how full each one is, and what a different torque limit buys and costs. */
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Bars, calm, CheckMargins, Commentable, ConfidenceMark, go, layersOf, LinePlot, num, Plain, seriesColor, StatusMark, useArtifact, useDesign, useRobot, useRoute, withUnit, type Pulls, type RobotData, type RobotModel } from "../../kit";
import { ChainStage, type StageHandle } from "./ChainStage";
import { designOf, dialsOf, edges, linkOf, LINKS, NINE, statusOf, WAY_OF, WAYS, type DialId, type Dials as Values, type LinkId, type Way3 } from "./chain";
import { Dials } from "./Dials";
import { Links } from "./Links";
import "./fo.css";

export default function View() {
  const { D, R, error } = useRobot();
  return D && R ? <Page D={D} R={R} /> : <p className="k-note">{error || "Loading…"}</p>;
}
const the = (s: string) => `the ${s.charAt(0).toLowerCase()}${s.slice(1)}`, count = (n: number) => ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"][n] ?? String(n), big = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

function Page({ D, R }: { D: RobotData; R: RobotModel }) {
  const { manifest } = useDesign(), picked = linkOf(useRoute().at), design = useMemo(() => designOf(D), [D]), specs = useMemo(() => dialsOf(D), [D]);
  const [now, setNow] = useState<Values>(design), [way, setWay] = useState<Way3>("twist"), stage = useRef<StageHandle>(null);
  const { pull, rows } = useMemo(() => R.strength(now), [R, now]), moved = useMemo(() => edges(R, now, specs), [R, now, specs]);
  const base = useMemo(() => Object.fromEntries(R.strength(design).rows.map((r) => [r.id, r.share])) as Record<LinkId, number>, [R, design]);
  const share = Object.fromEntries(rows.map((r) => [r.id, r.share])) as Record<LinkId, number>, sorted = [...rows].sort((a, b) => b.share - a.share);
  const over = sorted.filter((r) => r.share > 1), tight = sorted.filter((r) => r.share <= 1 && r.share > 0.9), same = specs.every((s) => now[s.id] === design[s.id]);
  const check = (id: string) => manifest?.checks.find((c) => c.id === id), value = (id: string) => manifest?.entities.find((e) => e.id === id)?.value as number | undefined;

  const change = useCallback((id: DialId, v: number) => { setNow((o) => (o[id] === v ? o : { ...o, [id]: v })); const w = WAY_OF[id]; if (w) { setWay(w); stage.current?.play(w); } }, []);
  const open = useCallback((id: LinkId | undefined) => go({ at: id }, true), []);
  useEffect(() => { if (picked) setWay(picked.way); }, [picked]);
  const step = (w: Way3) => { setWay(w); stage.current?.play(w); };

  // the picture: every part takes the colour of the fullest link it belongs to, or of the one that was chosen
  const state = LINKS.map((l) => statusOf(share[l.id])).join(), pick = picked?.id;
  const tones = useMemo(() => {
    const rank = { pass: 1, warn: 2, fail: 3 } as Record<string, number>, say = state.split(","), of = new Map<string, "fail" | "warn" | "pass">();
    LINKS.forEach((l, i) => { if (pick && l.id !== pick) return; for (const p of l.parts) if ((rank[of.get(p) ?? ""] ?? 0) < rank[say[i]]) of.set(p, say[i] as "fail"); });
    return (id: string) => of.get(id) ?? ("none" as const);
  }, [state, pick]);
  const top = picked ? rows.find((r) => r.id === picked.id)! : sorted[0], flag = { link: top.id as LinkId, status: statusOf(top.share), text: `${linkOf(top.id)!.name}: ${Math.round(top.share * 100)}% full` };

  // ---- what the settings mean
  const soil = D.params.soil, moist = soil.shear_kpa[1] as number, firm = soil.shear_kpa[2] as number, first = D.need[0], last = D.need[D.need.length - 1], kpa = R.soilFor(now.spindle);
  const plug = value("param:pull.lift") ?? 0, rooted = value("param:pull.lift_root"), heavy = Math.max(plug, rooted ?? 0), greased = check("check:lift.finger")?.value, dry = check("check:lift.start")?.value, least = typeof greased === "number" && typeof dry === "number" ? (pull * dry) / greased : pull;
  const half = check("check:screw.release"), most = check("check:screw.release_worst"), atScrew = half?.limit != null ? (half.limit / design.release) * now.release : null;
  const kPa = (x: number) => withUnit(Math.round(x), "kPa").replace(" ", "\u00a0");
  const say = (id: DialId): ReactNode => {
    if (id === "spindle") return now.spindle >= last[1] ? <>Not reached even in soil of {kPa(last[0])}, the firmest on the chart below.</> : now.spindle < first[1] ? <>Even very soft soil of {kPa(first[0])} asks for more.</> : <>Not reached in soil of up to {withUnit(kpa, "kPa").replace(" ", "\u00a0")}. {kpa >= moist ? <>That covers moist lawn, {kPa(moist)}.</> : <>Moist lawn, {kPa(moist)}, asks for more.</>}</>;
    if (id === "lift") return <>Pulls with up to {withUnit(pull, "N")}. A plug of moist soil needs {withUnit(plug, "N")}{rooted != null && <>, with a thick root up to {withUnit(rooted, "N")}</>}.{pull < plug ? " So it stays in." : pull < heavy ? " With such a root it stays in." : least < heavy ? " With dry lead screws the lift may not get there." : ""}</>;
    if (id === "release") return atScrew == null || half?.value == null || most?.value == null ? "" : atScrew >= most.value ? "Winds off even moist soil that clings with nearly all its strength." : atScrew >= half.value ? "Winds off soil that clings with half its strength, but not with nearly all." : "Too weak for moist soil that clings with half its strength.";
    if (id === "width") return "Wider teeth share the same twist. A change means a new print.";
    return now.safety <= 1 ? "The plastic may carry all of its strength when wet. Nothing is left for a bad print." : <>The plastic may carry its strength when wet, divided by {num(now.safety)}.</>;
  };
  const name = (id: string) => <b>{the(linkOf(id)!.name)}</b>, many = (id: string) => /^(Teeth|Pivot|Feet)/.test(linkOf(id)!.name);
  const load = (r: (typeof rows)[number]) => <>{name(r.id)}, with {Math.round(r.share * 100)}% of what {many(r.id) ? "they" : "it"} may carry</>;
  const verdict = over.length === 1 ? <>One part is over its limit: {load(over[0])}.</> : over.length ? <>{over.length === rows.length ? `All ${count(over.length)} parts` : `${big(count(over.length))} of the ${count(rows.length)} parts`} are over their limits. First {many(over[0].id) ? "come" : "comes"} {load(over[0])}.</>
    : tight.length ? <>Nothing is over its limit, but {tight.length === 1 ? "one part is" : `${count(tight.length)} parts are`} almost full: {tight.map((r, i) => <span key={r.id}>{i > 0 && (i === tight.length - 1 ? " and " : ", ")}{name(r.id)}</span>)}.</>
    : <>Every part has more than a tenth of its limit left. The fullest: {name(sorted[0].id)}.</>;

  // ---- the trade: torque against soil, in one unit
  const teethAt = now.spindle / share.gear, breaks = now.spindle / R.strength({ ...now, safety: 1 }).rows.find((r) => r.id === "gear")!.share, yMax = Math.ceil(D.params.servos.spindle.stall), firmest = Math.ceil(last[1] * 10) / 10;
  const wide = useMemo(() => { const s = specs.find((x) => x.id === "width")!, at = edges(R, { ...design, spindle: firmest }, specs).width.at; return at == null ? s.max : Math.min(s.max, Math.ceil(at / s.step + 1e-6) * s.step); }, [R, design, firmest, specs]);
  const tries: [string, Partial<Values>][] = [["Half the torque", { spindle: Math.round(design.spindle * 5) / 10 }], [`For soil of ${kPa(last[0])}`, { spindle: firmest }], ["The same, wider gears", { spindle: firmest, width: Math.round(wide * 10) / 10 }]];
  const set = (v: Partial<Values>) => { setNow({ ...design, ...v }); step("twist"); };
  // the firmest soil in which the screw still got down although the servo ran at its limit. Simulated at one limit only, the design's
  const { data: pulls } = useArtifact<Pulls>("pulls-wet.json"), still = useMemo(() => {
    let far: number | null = null;
    if (pulls?.spindle_limit === now.spindle) for (const r of pulls.runs.filter((q) => q.slope === 0 && q.bump === 0).sort((a, b) => a.soil - b.soil)) { if (r.outcome !== "holds" || (r.depth_mm ?? 0) < D.params.pull.to) break; far = r.soil; }
    return far;
  }, [pulls, now.spindle, D]);
  // and the firmest soil of the chart itself: it goes in, but does the robot keep its place there?
  const turns = pulls?.runs.find((q) => q.soil === last[0] && q.slope === 0 && q.bump === 0)?.yaw_deg ?? 0;
  const hold = check("check:pull.hold"), nylon = manifest?.entities.find((e) => e.id === "param:material.nylon");

  const hand = check("check:lift.finger"), others = (manifest?.checks ?? []).filter((c) => layersOf(c).includes("output") && !NINE.has(c.id) && c !== hand), bad = others.filter((c) => c.status === "fail");
  // the plot writes a line's label at its right end: only where the curve does not run through it
  const shown = teethAt < yMax, free = (y: number) => y > last[1] + 0.05 || y < last[1] * 0.58, apart = Math.abs(teethAt - now.spindle) > 0.45, marks = [
    { y: now.spindle, label: apart && free(now.spindle) ? "your limit" : undefined },
    ...(shown ? [{ y: teethAt, label: apart && free(teethAt) ? "the teeth are full" : undefined }] : []),
    ...(kpa > first[0] && kpa < last[0] ? [{ x: kpa, label: `up to ${withUnit(kpa, "kPa")}` }] : [])];

  return (
    <div className="page fo">
      <div className="fo-top">
        <div className="fo-verdict" role="status"><StatusMark status={statusOf(sorted[0].share)} bare /><p className="k-lead">{verdict}</p></div>
        <div className="fo-main">
          <div className="fo-left"><div className="fo-pin">
            <ChainStage D={D} link={picked} way={way} tones={tones} tag={flag} onPick={(p) => { const best = sorted.find((r) => linkOf(r.id)!.parts.includes(p)); if (best) open(best.id as LinkId); }} onWhole={() => open(undefined)} ref={stage}>
              <button className="fo-nine" aria-label="All nine at a glance. Go to the list" onClick={() => document.getElementById("fo-list")?.scrollIntoView({ behavior: calm() ? "auto" : "smooth", block: "start" })}>{LINKS.map((l) => <i key={l.id} className={statusOf(share[l.id])} data-on={l.id === pick || undefined}><b style={{ height: `${Math.min(1, share[l.id] / 1.5) * 100}%` }} /></i>)}</button>
            </ChainStage>
            <div className="fo-ways" role="group" aria-label="Show one step of a pull">
              {(Object.keys(WAYS) as Way3[]).map((w) => <button key={w} aria-pressed={way === w} style={{ ["--way" as string]: seriesColor(WAYS[w].slot) }} onClick={() => step(w)}><i />{WAYS[w].act}</button>)}
            </div>
            <p className="k-note fo-waysay"><span>{WAYS[way].say}</span><span>{WAYS[way].line}</span></p>
          </div>
            <div className="fo-tries" role="group" aria-label="Settings to try"><button className="k-btn solid" disabled={same} onClick={() => setNow(design)}>Back to the design</button>{tries.map(([t, v]) => <button className="k-btn" key={t} aria-pressed={specs.every((s) => now[s.id] === { ...design, ...v }[s.id])} onClick={() => set(v)}>{t}</button>)}</div>
          </div>
          <div className="fo-side">
            <Dials specs={specs} now={now} design={design} moved={moved} say={say} onChange={change} />
            <p className="k-note fo-legend"><span><i className="fo-mark" />the design</span><span><i className="fo-zone" />a part is over its limit here</span></p>
          </div>
          <div className="fo-list" id="fo-list">
            <h2 className="k-h2">Nine links, the fullest first</h2>
            <Links D={D} rows={rows} design={base} open={pick} moved={moved} specs={specs} onOpen={open} />
            <p className="k-note">The upright line is the limit, the small mark is the design. These are the most the torque limits allow, not what an ordinary weed needs. When you move a slider, your browser works the numbers out again. MPa says how hard a material is loaded: 1 MPa is about 100 g resting on one square millimetre.</p>
          </div>
        </div>
      </div>

      <section className="k-section"><header><h2 className="k-h2">A lower limit saves the gears and gives up firmer soil</h2></header>
        <div className="fo-two">
          <LinePlot entity="plot:forces.soil" title="Torque that the soil asks for" sub={`From simulated pulls on level ground. Dashed across: your limit, ${withUnit(now.spindle, "Nm")}${shown ? `, and where the gear teeth are full, ${withUnit(teethAt, "Nm")}` : ""}`} x={D.need.map((q) => q[0])} xAxis={{ label: "Strength of the soil", unit: "kPa" }} yAxis={{ label: "Torque at the servo", unit: "Nm", domain: [0, yMax] }} height={290}
            series={[{ name: "The soil asks for", y: D.need.map((q) => q[1]), slot: 1 }]} marks={marks} />
          <div className="fo-words">
            <p className="k-prose">{now.spindle >= last[1] ? <>In the firmest soil on this chart, {kPa(last[0])}, the screw goes in without reaching your limit.{turns > D.params.pull.yaw_limit && <> But the robot does not hold itself there: in the simulated pull it turns by {withUnit(Math.round(turns), "deg")}, and the program stops.</>}</> : <>{now.spindle < first[1] ? <>Even very soft soil asks for more than your limit. There</> : <>Up to <Commentable as="span" look="inline" entity="plot:forces.soil">{withUnit(kpa, "kPa")}</Commentable> the screw goes in without reaching your limit. In firmer soil</>} the servo runs at its limit near the bottom{still != null && still > kpa ? <>. In the simulated pulls on level, wet ground it still got all the way down in soil of up to {kPa(still)}.</> : ", and may not get all the way down."}</>} For comparison: a young lawn is about {kPa(soil.shear_kpa[0])}, moist soil {kPa(moist)}, firm soil {kPa(firm)}.</p>
            <p className="k-prose">{share.gear > 1 ? <>But the gear teeth are over their limit there. They can take {withUnit(teethAt, "Nm")}, {teethAt < first[1] ? <>less than even very soft soil of {kPa(first[0])} asks for ({withUnit(first[1], "Nm")}).</> : <>enough for soil of {withUnit(R.soilFor(teethAt), "kPa")}.</>}</> : now.spindle >= last[1] ? <>The gear teeth can take {withUnit(teethAt, "Nm")}, so they go along.</> : teethAt >= last[1] ? <>The gear teeth could take {withUnit(teethAt, "Nm")}, more than any soil on this chart asks for.</> : R.soilFor(teethAt) - kpa < 1 ? <>The gear teeth can take {withUnit(teethAt, "Nm")}. So there is almost nothing left to win here without wider gears.</> : <>The gear teeth could take {withUnit(teethAt, "Nm")}, which would open soil of up to {withUnit(R.soilFor(teethAt), "kPa")}. That is what a low limit gives up.</>}</p>
            {hold?.value != null && hold.limit != null && <p className="k-prose">Stronger gears alone would not help much. The screw also tries to turn the whole robot. In moist soil its foot and wheels hold <Commentable as="span" look="inline" entity="check:pull.hold">{num(hold.value)} times</Commentable> that twist in the worst direction on a slope of up to {withUnit(D.params.pull.max_slope_deg, "deg")}, and {num(hold.limit)} times is wanted. That is why the design is only meant for soil of up to <Commentable as="span" look="inline" entity="param:pull.max_shear_kpa">{kPa(D.params.pull.max_shear_kpa)}</Commentable>. The robot cannot measure the soil: it tries, and gives up when it starts to turn or lean, or when the screw sticks.</p>}
          </div>
        </div>
        <div className="fo-two">
          <Bars title="What the lift pulls with" sub={`Both lift servos at ${withUnit(now.lift, "Nm")}`} entity="plot:forces.lift" unit="N" bars={[{ name: "A plug of moist soil needs", value: plug, entity: "param:pull.lift", quiet: true }, ...(rooted != null ? [{ key: "root", name: "The same with a thick root in it", value: rooted, entity: "param:pull.lift_root", quiet: true }] : []), ...(least < pull ? [{ key: "dry", name: "The lift gives, dry lead screws", value: least, entity: "check:lift.start" }] : []), { key: "wet", name: "The lift gives, well greased", value: pull, entity: "param:lift.most" }]} />
          <div className="fo-words"><p className="k-prose">{least >= heavy ? <>The lift can pull {num(Math.round((least / heavy) * 10) / 10)} to {num(Math.round((pull / heavy) * 10) / 10)} times as hard as a plug of moist soil needs{rooted != null && ", a thick root in it included"}. But when</> : pull >= heavy ? <>With dry lead screws the lift may not get {rooted != null ? "a plug with a thick root" : "a plug of moist soil"} out. Well greased it can. But when</> : <>At this limit the lift cannot get a plug of moist soil out{pull >= plug && " if there is a thick root in it"}. When</>} the screw is stuck, only the torque limit holds the lift back, and the parts have to stand all of it. {least > 1.5 * heavy ? "A lower limit here costs little in moist soil, and gives room to the pins, the feet and the bearing." : ""}</p></div>
        </div>
      </section>

      <section className="k-section"><header><h2 className="k-h2">The biggest doubt: the plastic itself</h2>{nylon && <ConfidenceMark confidence={nylon.confidence} source={nylon.source} />}</header>
        <div className="fo-two even">
          <div className="fo-words"><h3 className="k-h3">Damp nylon is assumed</h3>
            <p className="k-prose">The gears, the shaft, the disc and the cradle are nylon with carbon fibre. Nylon drinks water from the air and gets weaker and softer. So every plastic part on this page is judged by the maker's strength for nylon that is soaked, divided by {num(design.safety)}. For a tooth that leaves <Commentable as="span" look="inline" entity="param:material.nylon">{withUnit(D.assume.tooth_mpa, "MPa")}</Commentable>.</p>
            <p className="k-prose">The maker's figure comes from smooth test bars. Nobody has bent a tooth from the printer that will make this robot, and printed parts differ a lot from printer to printer.</p></div>
          <div className="fo-words"><h3 className="k-h3">One printed tooth would settle it</h3>
            <p className="k-prose">Print the small gear {withUnit(now.width, "mm")} wide, leave it in water until it gets no heavier, hold one tooth still, and turn the gear with a torque wrench until that tooth breaks.</p>
            <p className="fo-guess"><b>{withUnit(breaks, "Nm")}</b><span>is where this sum expects it to break. If it breaks earlier, the torque limit has to come down. If it lasts longer, the limit may go up. Then the gears are no longer the first thing that gives, but the robot still has to hold itself.</span></p></div>
        </div>
      </section>

      {/* the number alone looks like good news. What it leaves out is told right below it, not one press away */}
      {hand && <section className="k-section" id="fo-hand"><header><h2 className="k-h2">Keep your hands away from the tip</h2></header>
        <CheckMargins checks={[hand]} methods={false} /><p className="fo-beware"><Plain c={hand} /></p></section>}

      <section className="k-section" id="fo-others"><header><h2 className="k-h2">Things that are not in this chain</h2><span className="k-note">Other checks that touch the tower and the foot. The sliders above do not change them</span></header>
        {bad.length > 0 && <p className="k-prose">{bad.length === 1 ? "One of them fails" : `${big(count(bad.length))} of them fail`}, and {bad.length === 1 ? "it has" : "they have"} nothing to do with how strong the parts are.</p>}
        <CheckMargins checks={others} first={3} empty="No other checks here." /></section>
    </div>
  );
}
