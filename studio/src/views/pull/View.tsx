/** The star page: choose a soil, a slope and the ground, and watch that one simulated pull. */
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Commentable, entityIndex, hasFile, LayerFails, Motion, num, Plain, routeHref, Slider, StatusMark, useArtifact, useDesign, useRobot, withUnit, type MotionFile, type Pulls, type RobotData, type Way } from "../../kit";
import { jobAct, pullAct, pullSays, read, rulesOf, story, trackOf, verdictOnTwist, wayWord, type Choice, type Track } from "./act";
import { Player } from "./player";
import { PullStage, Strip, Transport, useTold } from "./Stage";
import { PullMap, TimePlot, type Row } from "./Plots";
import "./pull.css";

const GRASS: Pulls["grass"][] = ["wet", "slippery", "dry"], G = 9.81;
const key = (soil: number, slope: number, way: Way, bump: number) => `${soil}|${slope}|${slope ? way : "up"}|${bump}`;

export default function View() {
  const { D, error } = useRobot(), { data: file, error: lost } = useArtifact<MotionFile>("motion.json");
  if (!D || !file) return <p className="k-note">{error || lost || "Loading…"}</p>;
  return <Page D={D} file={file} />;
}

function Page({ D, file }: { D: RobotData; file: MotionFile }) {
  const { manifest } = useDesign(), rules = useMemo(() => rulesOf(D), [D]), M = useMemo(() => new Motion(file), [file]);
  const design: Choice = useMemo(() => ({ soil: rules.kpa, slope: 0, way: "up", bump: 0, grass: "wet" }), [rules]);
  const [c, setC] = useState<Choice>(design), [player] = useState(() => new Player());
  const has = (g: string) => hasFile(manifest, `pulls-${g}.json`), { data: P, error, loading } = useArtifact<Pulls>(`pulls-${c.grass}.json`);
  const set = useCallback((q: Partial<Choice>) => setC((o) => ({ ...o, ...q })), []);

  const runs = useMemo(() => new Map((P?.runs ?? []).map((r) => [key(r.soil, r.slope, r.way, r.bump), r])), [P]);
  const run = runs.get(key(c.soil, c.slope, c.way, c.bump)), k = useMemo(() => (P && run ? trackOf(P, run, rules) : null), [P, run, rules]);
  // what is on the clock follows the choice: at once it shows the moment that decides
  const act = useMemo(() => (k ? pullAct(M, k, c, rules) : null), [k, M, rules]); // eslint-disable-line react-hooks/exhaustive-deps -- k changes with c
  useEffect(() => { if (act) player.open(act); }, [act, player]);
  const toggle = (mode: "pull" | "job") => () => {
    if (!k || !act) return;
    if (player.playing && player.act?.mode === mode) { player.pause(); return; }
    if (player.act?.mode !== mode) player.load(mode === "pull" ? act : jobAct(M, k, c, rules), 0);
    player.play();
  };
  const verdicts = useMemo(() => new Map((P?.runs ?? []).filter((r) => r.bump === c.bump).map((r) => [`${r.soil}|${r.slope}|${r.slope ? r.way : "up"}`, trackOf(P!, r, rules).verdict])), [P, c.bump, rules]);
  const tale = k && story(k, rules), top = useRef<HTMLDivElement>(null);
  const marks = useMemo(() => (k ? [...(k.verdict === "out" ? [{ t: k.line.t[k.deepest], say: "pulls up from here" }] : []), ...(k.notice && k.run.slope <= rules.slope ? [{ t: read(k.line.t, k.notice.at), say: k.stops ? "the robot stops here" : "the robot would stop here" }] : [])] : []), [k, rules]);
  const twist = useMemo<Row[]>(() => (k ? [{ name: "The soil twists with", y: k.line.twist, slot: 1 }, { name: "Foot and wheels hold", y: k.hold, slot: 0 }, { name: "The foot alone holds", y: k.line.foot_hold, slot: 0, thin: true }] : []), [k]), pull = useMemo<Row[]>(() => (k ? [{ name: "Pull on the screw", y: k.line.pull, slot: 2 }] : []), [k]);
  const weight = useMemo(() => ({ y: (rules.mass / 1000) * G, say: `the robot weighs ${num((rules.mass / 1000) * G)} N` }), [rules]);
  // only what gives way in this pull has something to say: the fins when the robot turns, the wheels that lift when it tips
  const tones = useMemo(() => { const w = !k || k.verdict === "out" ? "none" as const : "fail" as const, tips = k?.slides || (k?.notice ? k.notice.why === "leaned" : k?.run.outcome === "tips"); const lost = k?.slides ? "1234" : { front: "13", back: "24", left: "34", right: "12", none: "" }[k?.lifts ?? "none"], up = (id: string) => /tyres_\d$/.test(id) && lost.includes(id.slice(-1)); return (id: string) => (w !== "none" && (tips ? up(id) : /fins_/.test(id)) ? w : "none" as const); }, [k]);
  const steep = c.slope > rules.slope, tone = !k ? null : k.verdict === "out" ? "pass" as const : "fail" as const, force = k && pullSays(k, weight.y, M.joints.get("release")!.pitch), [ahead, behind] = force?.say.split("{n}") ?? [];
  const worth = (id: string) => { const v = manifest && entityIndex(manifest).byId.get(id)?.value; return typeof v === "number" ? v : null; }, asked = (id: string) => manifest?.checks.find((q) => q.id === id), check = asked("check:pull.hold"), buried = asked("check:soil.buried"), first = worth("param:mission.first_try");
  const h = k?.run.hold_over_twist;

  return (
    <div className="page pu">
      <section className="pu-top" ref={top}>
        <div className="pu-left">
          <div className="pu-scene">
            <PullStage player={player} M={M} choice={c} rules={rules} status={k?.verdict ?? null} ends={tale} tones={tones} />
            {k && tale && <Strip player={player} k={k} ends={tale} />}
          </div>
          <Transport player={player} pull={toggle("pull")} job={toggle("job")} />
        </div>
        <div className="pu-right">
          <div className="pu-tale" aria-live="polite">
            {steep && <p className="pu-steep"><b>The robot does not try this.</b> It measures the slope, and on more than <Commentable as="span" look="inline" entity="param:pull.max_slope_deg">{withUnit(rules.slope, "deg")}</Commentable> it does not even lower its foot. The picture shows what the simulation says would happen if it did.</p>}
            {k && tale ? <End player={player}><StatusMark status={tone!} label={tale.head} /><p className="k-lead">{tale.what}</p>{tale.then && (!steep || k.slides) && <p>{tale.then}</p>}
              {k.verdict === "out" && !steep && first != null && <p className="k-note">There is no weed in this simulation. Whether the root comes along too is a question of <a className="k-link" href={routeHref({ view: "aim", sel: undefined })}>aim</a> and of the root itself: in the simulated outings <Commentable as="span" look="inline" entity="param:mission.first_try">{Math.round(first)} of 100 weeds</Commentable> come out at the first try.</p>}</End>
              : <p className="k-note">{!has(c.grass) ? `The pulls on ${c.grass} grass have not been simulated yet. The step that makes them is called pull_grid.` : loading ? "Loading the pulls…" : error || "This pull has not been simulated."}</p>}
          </div>
          <Controls D={D} P={P ?? null} c={c} design={design} rules={rules} set={set} has={has} />
        </div>
      </section>

      {k && <Now player={player} k={k} to={rules.depth} />}

      {k && <section className="k-section"><header><h2 className="k-h2">Who wins, the soil or the robot?</h2></header>
        <p className="k-prose">The screw winds itself in like a corkscrew into a cork. The soil answers with a twist, and only the fins under the foot and the four wheels keep the robot from spinning round its own screw. {h != null && <>At the tightest moment of this pull they hold {num(h) === "1" ? <><b>about as much as</b> the soil</> : <><b>{num(h)} times</b> what the soil</>} twists with. {verdictOnTwist(k)}{check && typeof check.value === "number" && <> The table further down says <Commentable as="span" look="inline" entity="check:pull.hold">{num(check.value)} times</Commentable>, for moist soil and the worst direction on a slope of up to {withUnit(rules.slope, "deg")}.</>}</>}</p>
        <div className="pu-plots">
          <TimePlot entity="plot:pull.twist" title="The soil twists, foot and wheels hold" sub="Where the soil’s line comes above foot and wheels, the robot swings round. Already close to it, it creeps" k={k} rows={twist} unit="Nm" player={player} marks={marks} between={BETWEEN} />
          <TimePlot entity="plot:pull.force" title="What pulls on the screw" sub="Below zero the robot has to push" k={k} rows={pull} unit="N" player={player} marks={marks} level={weight} />
        </div>
        <p className="k-prose">{ahead}{force?.n != null && <Commentable as="span" look="inline" entity="param:pull.lift">{withUnit(Math.round(force.n), "N")}</Commentable>}{behind} The sum of foot and wheels is worked out in your browser from the simulated loads.</p>
      </section>}

      {P && <section className="k-section" id="pu-map"><header><h2 className="k-h2">Where it works and where it does not</h2></header>
        <PullMap P={P} choice={c} verdicts={verdicts} limits={rules} onPick={(soil, slope, way) => { set({ soil, slope, way }); top.current?.scrollIntoView({ block: "start" }); }} />
        <p className="k-prose"><b>What the robot refuses by itself.</b> It can measure a slope: on more than {withUnit(rules.slope, "deg")} it does not even try. It cannot measure how firm the soil is. It finds out by trying, and gives a weed up as soon as it turns by more than {withUnit(rules.yaw, "deg")}, leans over by more than {withUnit(rules.lean, "deg")}, or the screw gets stuck. After a few of those in a row it drives home, because the soil is too firm for today.</p>
      </section>}

      <section className="k-section"><header><h2 className="k-h2">What has too little room</h2></header>
        {/* a warning, not a failed check: the list below leaves it out, and an owner has to know it before the first pull */}
        {buried && <Commentable entity={buried.id} className="pu-beware"><h3 className="k-h3"><StatusMark status={buried.status} bare />{buried.title}</h3><p><Plain c={buried} /></p></Commentable>}
        <LayerFails layer="load" /></section>
      <p className="k-note k-prose">Every square of the map is one simulated pull, from the first touch to the first 20 mm of lifting. The way up after that is drawn. There is no weed in these simulations, only soil. Nothing between the squares is guessed. {P && `The page keeps ${P.steps} moments of each pull and draws straight lines between them.`} The soil is described by one number, its strength, and that number is rough. Soil, grass, dandelion and the way into the bin are drawn. Nothing here has run on real hardware.</p>
    </div>
  );
}
const BETWEEN: [number, number] = [0, 1];

function Controls({ D, P, c, design, rules, set, has }: { D: RobotData; P: Pulls | null; c: Choice; design: Choice; rules: { kpa: number; slope: number }; set: (q: Partial<Choice>) => void; has: (g: string) => boolean }) {
  // the lists come with the file; before it is there the choice stands alone
  const last = useRef<Pulls | null>(null); if (P) last.current = P; const L = P ?? last.current, soils = L?.soil ?? [c.soil], bumps = L?.bump ?? [c.bump], slopes = [...new Set((L?.slope ?? [[c.slope]]).map((q) => q[0]))];
  const names = D.params.soil.names as string[], kpa = D.params.soil.shear_kpa as number[], i = soils.indexOf(c.soil), b = bumps.indexOf(c.bump);
  const near = kpa.indexOf(c.soil), above = kpa.findIndex((v) => v > c.soil), word = near >= 0 ? `${names[near]} lawn` : `between ${names[above - 1]} and ${names[above]}`, home = Object.keys(design).every((q) => c[q as keyof Choice] === design[q as keyof Choice] || (q === "way" && c.slope === 0));
  const tries: [string, Partial<Choice>][] = [...(has("slippery") ? [["Slippery grass", { ...design, grass: "slippery" }] as [string, Partial<Choice>]] : []), ["Foot on a bump", { ...design, bump: 3 }], ["Nose down a slope", { ...design, slope: rules.slope, way: "down" }], ["Hard summer soil", { ...design, soil: soils.at(-1)!, grass: has("dry") ? "dry" : "wet" }], ["Young, soft lawn", { ...design, soil: soils[0] }]];
  return (
    <div className="pu-controls">
      <Control label="How firm the soil is" value={withUnit(c.soil, "kPa")} say={`${word}${c.soil > rules.kpa ? `. Firmer than it is made for, at most ${withUnit(rules.kpa, "kPa")}` : ""}`}><Slider value={i} min={0} max={soils.length - 1} step={1} onChange={(v) => set({ soil: soils[v] })} label="Soil strength" /></Control>
      <Control label="Slope" value={c.slope ? `${withUnit(c.slope, "deg")}, ${wayWord[c.way]}` : "level"}>
        <div className="k-seg" role="group" aria-label="How steep">{slopes.map((s) => <button key={s} aria-pressed={c.slope === s} onClick={() => set({ slope: s })}>{s ? `${s}°` : "Level"}</button>)}</div>
        <div className="k-seg" role="group" aria-label="Which way the nose points">{(["up", "down", "across"] as const).map((w) => <button key={w} aria-pressed={c.slope > 0 && c.way === w} onClick={() => set({ way: w, slope: c.slope || 5 })}>{w === "across" ? "Across" : `Nose ${w}`}</button>)}</div>
      </Control>
      <Control label="Ground under the foot" value={c.bump ? `${withUnit(Math.abs(c.bump), "mm")} ${c.bump > 0 ? "higher" : "lower"}` : "even"} say="against the ground under the wheels"><Slider value={b} min={0} max={bumps.length - 1} step={1} onChange={(v) => set({ bump: bumps[v] })} label="Height of the ground under the foot" /></Control>
      <Control label="Grass" value={c.grass} say={P ? `the tyres hold ${num(P.grip)} N sideways for every N they carry` : undefined}><div className="k-seg" role="group" aria-label="How the grass is">{GRASS.map((g) => <button key={g} aria-pressed={c.grass === g} disabled={!has(g)} title={has(g) ? undefined : "Not simulated yet"} onClick={() => set({ grass: g })}>{g[0].toUpperCase() + g.slice(1)}</button>)}</div></Control>
      <div className="pu-tries"><span className="k-note">Try</span>{tries.map(([say, q]) => <button key={say} className="k-btn small" onClick={() => set(q)}>{say}</button>)}<button className="k-btn small" disabled={home} onClick={() => set(design)}>Back to the start</button></div>
    </div>
  );
}
function Control({ label, value, say, children }: { label: string; value: string; say?: string; children: ReactNode }) {
  return <div className="pu-control"><div className="pu-ask"><span>{label}</span><b>{value}</b></div>{children}{say && <p className="k-note">{say}</p>}</div>;
}

/** How the pull ends, beside the picture. It waits for the picture, and keeps its room meanwhile so that nothing below it jumps. */
function End({ player, children }: { player: Player; children: ReactNode }) {
  const told = useTold(player);
  return <div className="pu-end" data-told={told}><div>{children}</div>{!told && <p className="k-note">How this pull ends is written here as soon as it is clear.</p>}</div>;
}

/** The numbers at the scrubber's moment. They are written straight into the page, not through React. */
function Now({ player, k, to }: { player: Player; k: Track; /** mm that the screw goes below the foot */ to: number }) {
  const box = useRef<HTMLElement>(null);
  useEffect(() => {
    const el = (q: string) => box.current?.querySelector<HTMLElement>(`[data-n="${q}"]`), put = (q: string, v: string) => { const e = el(q); if (e && e.textContent !== v) e.textContent = v; };
    const show = () => {
      const m = player.now; if (!m) return;
      const u = m.u ?? (m.weed === "soil" ? null : k.n - 1), at = (y: number[]) => read(y, u ?? 0), n = at(k.line.pull);
      if (box.current) box.current.dataset.idle = String(m.u == null);
      const deep = Math.round(m.depth); put("depth", `${Math.abs(deep)}`); put("where", deep < 0 ? "mm above" : "mm deep");
      if (m.u == null) { put("moment", m.weed === "soil" ? "The screw is not in the ground at this moment." : "The simulation has ended here: the numbers are its last ones."); if (m.weed === "soil") for (const q of ["pull", "kg", "turn", "lean", "twist", "hold", "foot", "w0", "w1", "w2", "w3"]) put(q, q === "turn" ? num(Math.round(Math.abs(m.yaw) * 10) / 10) : "–"); }
      if (u == null) return;
      if (m.u != null) put("moment", m.say);
      put("pull", `${Math.round(Math.abs(n))}`); put("kg", Math.abs(n) < 0.5 ? "nothing yet" : n < 0 ? `the robot pushes, as hard as ${num(Math.round(-n / G * 10) / 10)} kg weigh` : `like lifting ${num(Math.round(n / G * 10) / 10)} kg`);
      put("turn", num(Math.round(Math.abs(at(k.line.yaw)) * 10) / 10)); put("lean", `and leans ${num(Math.round(at(k.line.tilt) * 10) / 10)}° over`); put("twist", at(k.line.twist).toFixed(1)); put("hold", `foot and wheels could hold ${at(k.hold).toFixed(1)}\u00a0Nm`);
      const w = [0, 1, 2, 3].map((i) => at(k.line[`w${i}` as "w0"])), f = at(k.line.foot_load); put("foot", `${Math.round(f)}`);
      w.forEach((v, i) => put(`w${i}`, `${Math.round(v)}`)); const top = Math.max(30, k.run.foot_load_n ?? 30);
      [...w, f].forEach((v, i) => { const d = box.current?.querySelector<SVGElement>(`[data-disc="${i}"]`); d?.setAttribute("r", String(3 + 25 * Math.sqrt(Math.max(0, v) / top))); });
    };
    player.on.add(show); show(); return () => { player.on.delete(show); };
  }, [player, k]);
  return (
    <section className="k-section pu-moment" ref={box}><header><h2 className="k-h2">At this moment</h2><span className="k-note" data-n="moment" /></header>
      <dl className="pu-now">
        <Commentable entity="param:pull.to"><dt>The tip of the screw is</dt><dd><b data-n="depth" /> <span data-n="where">mm deep</span></dd><small>The lift feeds it {to} mm below the foot at most. The rest is turf and parts that give way under the pull.</small></Commentable>
        <Commentable entity="param:pull.lift"><dt>Pull on the screw</dt><dd><b data-n="pull" /> N</dd><small data-n="kg" /></Commentable>
        <Commentable entity="check:pull.hold"><dt>The soil twists with</dt><dd><b data-n="twist" /> Nm</dd><small data-n="hold" /></Commentable>
        <Commentable entity="check:pull.uneven"><dt>The robot has turned</dt><dd><b data-n="turn" />°</dd><small data-n="lean" /></Commentable>
        <Commentable entity="part:foot" className="pu-loads"><dt>What stands on foot and wheels, in N</dt>
          <svg viewBox="0 0 260 170" role="img" aria-label="Load on each wheel and on the foot, seen from above, nose at the bottom">
            <path className="pu-body" d="M58 18h144v134H58z" /><path className="pu-body" d="M112 152l18 12 18-12" /><text x="156" y="167" className="pu-small">nose</text>
            {[[58, 128], [202, 128], [58, 42], [202, 42]].map(([x, y], i) => <g key={i}><circle data-disc={i} cx={x} cy={y} r="3" /><text x={x + (x < 100 ? -32 : 32)} y={y + 5} textAnchor={x < 100 ? "end" : "start"} data-n={`w${i}`} /></g>)}
            <g><circle data-disc="4" cx="130" cy="85" r="3" /><text x="130" y="90" textAnchor="middle" className="pu-on" data-n="foot" /></g>
          </svg></Commentable>
      </dl>
    </section>
  );
}
