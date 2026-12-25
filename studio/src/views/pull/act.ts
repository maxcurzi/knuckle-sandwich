/** One simulated pull as something that can be played: what the robot's joints do at a moment, what the simulation measured there, and what the outcome means.
 *  No React and no three.js scene in here. */
import { cycle, CYCLE_S, screwed, STEPS, type LineKey, type Motion, type Pull, type Pulls, type RobotData, type StepId, type Values, type Way } from "../../kit";

export interface Choice { soil: number; slope: number; way: Way; bump: number; grass: Pulls["grass"] }
const D2R = Math.PI / 180, mix = (a: number, b: number, t: number) => a + (b - a) * t, clamp = (x: number, a: number, b: number) => Math.min(b, Math.max(a, x)), ease = (x: number) => { const t = clamp(x, 0, 1); return t * t * (3 - 2 * t); };

/** What the program allows itself, from params.toml */
export interface Rules { yaw: number; lean: number; slope: number; kpa: number; depth: number; mass: number; wheelArm: number; pivot: number; /** degrees the paddle goes from the front of the bin when it packs */ packs: number }
export const rulesOf = (D: RobotData): Rules => {
  const p = D.params;
  return { yaw: p.pull.yaw_limit, lean: p.pull.lean_limit, slope: p.pull.max_slope_deg, kpa: p.pull.max_shear_kpa, depth: p.pull.to, mass: D.centre[0], wheelArm: Math.hypot(p.wheel.x, p.wheel.y) / 1000, pivot: Math.atan2(p.wheel.x, p.wheel.y) / D2R, packs: p.bin.pack };
};

/** The run in its own units, with what follows from it: how hard foot and wheels hold together, and where the robot itself would notice. */
export interface Track {
  P: Pulls; run: Pull; n: number; end: number;
  line: Record<LineKey, number[]>;
  /** Nm that foot and wheels hold together: the foot's figure plus grip times wheel load times distance from the screw, as in pull/run.py */
  hold: number[];
  /** position among the samples (with a fraction) */
  deepest: number;
  /** the robot turns or leans more than its program allows: position among the samples, and which of the two it was */
  notice: { at: number; why: "turned" | "leaned" } | null;
  verdict: "out" | "lost";
  /** the wheels that carry least when it ends, on one side of the robot */
  lifts: "front" | "back" | "left" | "right" | null;
  /** the robot's own rule ends this pull at `notice`, and the simulation, which knows no such rule, goes on to another end: it holds, or it fails in another way */
  stops: boolean;
  /** it neither turns nor leans too far, but slides down the slope */
  slides: boolean;
}
export function trackOf(P: Pulls, run: Pull, r: Rules): Track {
  const line = Object.fromEntries(Object.entries(run.line).map(([k, v]) => [k, v.map((x) => x / (k === "t" ? 10 : P.scale[k as LineKey]))])) as Track["line"], n = line.t.length;
  const hold = line.foot_hold.map((h, i) => h + P.grip * (line.w0[i] + line.w1[i] + line.w2[i] + line.w3[i]) * r.wheelArm);
  let deepest = 0; line.depth.forEach((d, i) => { if (d > line.depth[deepest]) deepest = i; });
  // it watches this only while the screw goes in, not while it pulls the weed up
  const watched = run.outcome === "holds" || run.outcome === "shifts" ? deepest + 1 : n;
  const cross = (y: number[], limit: number) => { for (let i = 0; i < watched; i++) { const a = Math.abs(y[i] - y[0]); if (a > limit) { const b = i ? Math.abs(y[i - 1] - y[0]) : 0; return i ? i - 1 + (limit - b) / (a - b) : 0; } } return Infinity; };
  const turned = cross(line.yaw, r.yaw), leaned = cross(line.tilt, r.lean), at = Math.min(turned, leaned);
  const notice = Number.isFinite(at) ? { at, why: turned <= leaned ? "turned" as const : "leaned" as const } : null;
  const stops = notice != null && notice.why !== ({ spins: "turned", tips: "leaned" } as Record<string, string>)[run.outcome];
  const [a, b, e, f] = [line.w0, line.w1, line.w2, line.w3].map((w) => read(w, stops ? notice.at : n - 1)), long = a + b - e - f, wide = a + e - b - f;
  const lifts = a + b + e + f < 0.5 ? null : Math.abs(long) > Math.abs(wide) ? (long > 0 ? "back" : "front") : wide > 0 ? "right" : "left";
  return { P, run, n, lifts, end: line.t[n - 1], line, hold, deepest, notice, verdict: run.outcome === "holds" && !notice ? "out" : "lost", stops, slides: run.outcome === "shifts" && !notice };
}
/** a value between two samples, on a straight line */
export const read = (y: ArrayLike<number>, u: number) => { const i = clamp(Math.floor(u), 0, y.length - 1), j = Math.min(i + 1, y.length - 1); return mix(y[i], y[j], clamp(u - i, 0, 1)); };
/** position among the samples at a time */
export function when(t: ArrayLike<number>, s: number) { let i = 0; while (i < t.length - 1 && t[i + 1] <= s) i++; const a = t[i], b = t[Math.min(i + 1, t.length - 1)]; return b > a ? i + clamp((s - a) / (b - a), 0, 1) : i; }
/** position among the samples where the tip is `d` deep, on the way in or on the way out */
function whereDeep(k: Track, d: number, out: boolean) {
  const y = k.line.depth, a = out ? k.deepest : 0, b = out ? k.n - 1 : k.deepest;
  for (let i = a; i < b; i++) { const p = y[i], q = y[i + 1]; if (out ? p >= d && q <= d : p <= d && q >= d) return p === q ? i : i + (d - p) / (q - p); }
  return out ? (d > y[a] ? a : b) : d < y[0] ? 0 : b;
}

/** Everything the picture and the numbers need to know about one moment. */
export interface Moment {
  joints: Values;
  /** degrees the robot has turned on the spot and leans over, the way it leans, and mm its body has sunk or risen */
  yaw: number; lean: number; toward: [number, number]; rise: number;
  /** mm that the tip is under the turf */
  depth: number;
  /** where the weed is, how far it has been pulled up in mm, and how far it is pushed off the screw 0..1 */
  weed: "soil" | "screw" | "bin"; lifted: number; off: number; fall: number;
  /** the screw does not stand upright; while it shakes: degrees that it turns the weed along, and seconds since it began */
  tipped?: boolean; shake?: { turn: number; s: number };
  /** 0 foot up, 1 foot pressed onto the turf */
  foot: number;
  /** position among the samples; null where nothing was simulated */
  u: number | null;
  say: string; step: string;
  /** once the weed hangs on the screw: the deepest moment, where it was caught */
  from?: Moment;
}
/** wheels stand at (∓x, ∓y): front left, front right, back left, back right */
const CORNER: [number, number][] = [[-1, -1], [1, -1], [-1, 1], [1, 1]];
function body(k: Track | null, u: number, c: Choice) {
  if (!k) return { yaw: 0, lean: 0, toward: [0, 1] as [number, number], rise: 0 };
  let x = 0, y = 0, sum = 0;
  CORNER.forEach(([a, b], i) => { const w = read(k.line[`w${i}` as LineKey], u); x += a * w; y += b * w; sum += w; });
  // without a wheel on the ground it leans downhill
  if (sum < 0.5 || Math.hypot(x, y) < 0.05) [x, y] = c.way === "across" ? [1, 0] : c.way === "up" ? [0, 1] : [0, -1];
  const l = Math.hypot(x, y);
  return { yaw: read(k.line.yaw, u), lean: read(k.line.tilt, u), toward: [x / l, y / l] as [number, number], rise: c.bump > 0 ? Math.max(0, c.bump - 3) * clamp(1 - sum / 12, 0, 1) : 0 };
}

export interface Act { mode: "pull" | "job"; length: number; /** second at which the simulated part ends */ simulated: number; /** second from which on it is clear how it ends: the picture, the scrubber and the text beside them do not tell it before. The plots and the map further down show whole pulls */ decided: number; /** second on which the page opens */ opens: number; /** moments worth stopping at */ flags: { t: number; say: string }[]; at(t: number): Moment }
/** seconds in which the rest of the way up is drawn after the simulation has ended */
const TAIL = 3.2;
const step = (id: StepId) => STEPS.find((s) => s.id === id)!, begins = (id: StepId) => STEPS.slice(0, STEPS.indexOf(step(id))).reduce((s, x) => s + x.s, 0);
/** mm that the feed sends the tip under the level on which the wheels stand; the depth itself is measured from the turf under the foot, which is pulled into the ground a little */
const fed = (k: Track, c: Choice) => k.line.depth[k.deepest] - c.bump;

/** The simulated pull itself, second by second, up to where it fails or the robot stops it. A pull that comes out goes on to the top; the way there is only drawn. */
export function pullAct(M: Motion, k: Track, c: Choice, r: Rules): Act {
  const done = !k.stops && (k.run.outcome === "holds" || k.run.outcome === "shifts"), stop = k.stops ? read(k.line.t, k.notice!.at) : k.end, { touch } = M.file.marks, straight = M.file.ties.find((q) => q.joint === "tip")?.at ?? M.at.lift, high = touch - straight, full = fed(k, c), turn = k.line.t[k.deepest];
  const { sweep } = cycle(M, 0, r.depth, r.packs).values;
  const act: Act = {
    mode: "pull", simulated: stop, length: stop + (done && !k.slides ? TAIL : 0), opens: k.verdict === "out" ? turn : stop,
    // the real program stops at the notice; what the simulation does after it changes nothing for the weed
    decided: k.verdict === "out" ? turn : k.notice && c.slope <= r.slope ? read(k.line.t, k.notice.at) : stop,
    flags: [...(k.notice && c.slope <= r.slope ? [{ t: read(k.line.t, k.notice.at), say: k.stops ? "it stops" : "it would stop here" }] : []), ...(k.verdict === "out" ? [{ t: turn, say: "all the way in" }] : [])],
    at(t) {
      const s = Math.min(t, stop), u = when(k.line.t, s), b = body(k, u, c), sim = read(k.line.depth, u);
      const tail = done && !k.slides ? ease((t - k.end) / TAIL) : 0, out = done && u > k.deepest, d = mix(sim, high + 2, tail), below = d - c.bump;
      const joints = { ...(out ? { ...screwed(M, Math.min(full, r.depth)), lift: touch - below } : screwed(M, Math.max(below, high))), sweep };
      const first = sim < M.joints.get("release")!.pitch;
      return { joints, ...b, depth: d, weed: out ? "screw" : "soil", lifted: out ? Math.max(0, k.line.depth[k.deepest] - d) : 0, off: 0, fall: 0, foot: 1, u: t > k.end + 0.02 && done ? null : u, step: out ? "out" : "in",
        say: k.stops && t > stop - 0.05 ? `Stops: it has ${k.notice!.why} as far as its program allows` : !k.stops && k.notice && u > k.notice.at + 0.5 ? (c.slope > r.slope ? "Only simulated: the robot refuses this slope" : "By now the real program has stopped. This is what would follow") : tail > 0 ? "The soil has let go. This last bit is only drawn" : out ? step("out").say : first ? "The first turn: the robot's weight pushes the tip in" : step("in").say, from: out ? from : undefined };
    },
  };
  const from: Moment | undefined = done ? act.at(turn) : undefined;
  return act;
}

/** The whole job, faster than in life: STEPS and cycle() of the kit, with the turning and leaning of the simulated pull on top. A pull that the robot gives up
 *  ends the way its program ends it: it winds the screw back out, lifts the foot, tips the empty screw back and leaves the weed. */
export function jobAct(M: Motion, k: Track, c: Choice, r: Rules): Act {
  const high = M.at.foot_lift, T0 = begins("in"), IN = step("in").s, still = { off: 0, fall: 0, lifted: 0, weed: "soil" as const }, foot = (v: Values) => 1 - clamp((v.foot_lift ?? 0) / high, 0, 1);
  if (c.slope > r.slope) return { mode: "job", simulated: 0, length: 2.6, decided: 0.7, opens: 0.7, flags: [], at: (t) => {
    const q = cycle(M, 0, r.depth, r.packs);
    return { joints: q.values, ...body(null, 0, c), ...still, depth: q.depth, tipped: q.tipped, foot: 0, u: null, step: "steep", say: t < 0.7 ? step("aim").say : `Steeper than ${r.slope} degrees: it does not even lower the foot` };
  } };
  // as deep as the simulated pull, as far as the lift goes
  const deep = k.verdict === "out" ? Math.min(fed(k, c), M.file.marks.touch - M.joints.get("lift")!.limits![0]) : r.depth, start = cycle(M, T0, deep).depth;
  if (k.verdict !== "out") {
    // it notices with the tip this deep
    const u0 = k.notice?.at ?? k.n - 1, d0 = read(k.line.depth, u0) - c.bump, tIn = Math.max(0.5, IN * (d0 - start) / (r.depth - start)), HALT = 1.5, OUT = Math.max(1.4, tIn), RISE = begins("rise"), UP = begins("open") - RISE, a = T0 + tIn, b = a + HALT, e = b + OUT, end = e + UP + 0.8;
    return { mode: "job", simulated: end, length: end, decided: a, opens: a, flags: [{ t: a, say: "it stops" }], at(t) {
      // with nothing on the screw the way up is the end of the cycle for a depth of `start`
      const q = t < e ? cycle(M, Math.min(t, T0), deep, r.packs) : cycle(M, RISE + Math.min(t - e, UP - 1e-3), start, r.packs), f = foot(q.values);
      if (t < T0) return { joints: q.values, ...body(null, 0, c), ...still, depth: q.depth, tipped: q.tipped, foot: f, u: null, step: q.step, say: step(q.step).say };
      const turned = body(k, u0, c), nowU = t < a ? whereDeep(k, mix(start, d0, clamp((t - T0) / tIn, 0, 1)) + c.bump, false) : u0, on = t < a ? body(k, Math.min(nowU, u0), c) : { ...turned, lean: turned.lean * f };
      if (t < e) { const d = t < a ? mix(start, d0, (t - T0) / tIn) : t < b ? d0 : mix(d0, start, (t - b) / OUT); return { joints: { ...screwed(M, d), sweep: q.values.sweep }, ...on, ...still, depth: d + c.bump, foot: 1, u: t < b && d > -c.bump ? nowU : null, step: t < a ? "in" : t < b ? "halt" : "back", say: t < a ? step("in").say : t < b ? `${k.notice ? `Stops: it has ${k.notice.why === "leaned" ? `leaned over by more than ${r.lean}` : `turned by more than ${r.yaw}`} degrees` : "Stops: the screw does not get any further"}` : "Turns the screw back out, the way it came" }; }
      return { joints: q.values, ...on, ...still, depth: q.depth, tipped: q.tipped, foot: f, u: null, step: "leave", say: "Lifts the foot and drives on. This weed stays" };
    } };
  }
  const OFF = begins("off") + step("off").s * 0.92, SHAKE = begins("shake");
  const act: Act = { mode: "job", simulated: CYCLE_S, length: CYCLE_S, decided: T0 + IN, opens: T0 + IN, flags: [{ t: T0 + IN, say: "all the way in" }], at(t) {
    const q = cycle(M, t, deep, r.packs), out = q.step === "out", early = t < T0, f = foot(q.values), depth = q.depth + (early ? 0 : c.bump);
    const u = q.step === "in" ? (depth > k.line.depth[0] ? whereDeep(k, Math.min(depth, k.line.depth[k.deepest]), false) : 0) : out ? whereDeep(k, depth, true) : k.n - 1;
    const b = early ? body(null, 0, c) : body(k, u, c), simulated = q.step === "in" ? q.depth > -c.bump : out && depth >= k.line.depth[k.n - 1];
    return { joints: q.values, ...b, lean: b.lean * f, depth, tipped: q.tipped, weed: q.weed, lifted: q.weed === "soil" ? 0 : deep - q.depth, off: q.off, fall: clamp((t - OFF) / 0.45, 0, 1), foot: f, u: simulated ? u : null, step: q.step, say: step(q.step).say,
      shake: q.step === "shake" ? { turn: q.values.spin - screwed(M, deep).spin, s: t - SHAKE } : undefined, from: q.weed === "soil" ? undefined : from };
  } };
  const from = act.at(T0 + IN - 1e-3);
  return act;
}

const one = (x: number) => (x >= 9.95 ? Math.round(x) : Math.round(x * 10) / 10), deg = (x: number) => `${one(x)} ${one(x) === 1 ? "degree" : "degrees"}`, low = (s: string) => s[0].toLowerCase() + s.slice(1);
/** How a pull ends: in a few words, and in one line with the reason, for beside the picture */
export interface End { head: string; short: string }
/** What happened, in one plain sentence, and what the robot does then in another. `job` is how the whole job ends, where the robot goes by its own rules. Every number comes out of the run.
 *  There is no weed in these simulations, so a good end is a robot that keeps its place and a plug of soil that comes up, not a weed that is out. */
export function story(k: Track, r: Rules): End & { what: string; then: string; job: End } {
  const { run } = k, mm = (x: number) => `${Math.max(0, Math.round(x))} mm`, at = k.notice ? read(k.line.depth, k.notice.at) : 0, leans = k.notice?.why === "leaned", limit = leans ? `leaned over by ${deg(r.lean)} more than at the start` : `turned by ${deg(r.yaw)}`;
  const steep = run.slope > r.slope, turned = run.yaw_deg ?? 0, tilted = run.tilt_deg ?? 0, h = run.hold_over_twist ?? 0, where = at < -3 ? "While it presses its foot down" : at < 1 ? "As the tip touches the turf" : `${mm(at)} deep`;
  const stop: End = { head: leans ? "It leans too far and stops" : "It swings round and stops", short: `It stops. ${where}, ${leans ? `the robot has leaned over by ${deg(r.lean)}` : `the soil has turned the robot by ${deg(r.yaw)}`}.` };
  const tell = (head: string, short: string, what: string, then: string) => ({ head, short: steep ? `The robot refuses this slope. If it tried: ${low(head)}.` : short, what, then,
    job: steep ? { head: "It does not try this", short: "The robot refuses this slope. It does not even lower its foot." } : k.notice ? stop : { head, short } });
  if (k.verdict === "out") { const turns = one(turned) ? `turns by ${deg(turned)} on the spot` : "hardly turns"; return tell(steep ? "It would hold, the plug would come up" : "It holds, the plug comes up", `It holds, the plug comes up. The robot ${one(turned) ? `turns by only ${deg(turned)}` : turns}.`,
    `The screw gets all the way in and lifts the plug of soil. The robot ${turns} while the screw goes in, and stays put.`, steep ? "" : "It tips the plug into its bin and looks for the next weed."); }
  const leaves = "turns the screw back out, leaves this weed and drives on", end = run.outcome === "tips" ? `tipped up by ${deg(tilted)}` : run.outcome === "spins" || !leans ? `turned by ${deg(turned)}` : `leaning by ${deg(tilted)}`;
  if (k.stops) return tell(steep ? (leans ? "It would lean too far and stop" : "It would swing round and stop") : stop.head, stop.short,
    `${where}, the ${leans ? "robot has" : "soil has swung the robot: it has"} ${limit}. That is as much as its program allows.`, `It stops there, ${leaves}. If it went on, the simulation would end with the robot ${end}.`);
  if (k.slides) return tell(steep ? "It would slide away" : "It slides away", "It slides away. The tyres cannot hold it on this slope.", `The tyres cannot hold the robot on this slope. It slides ${mm(run.slide_mm ?? 0)} during this pull.`, "The picture does not show the sliding: the file only says how far.");
  const f = run.fails_at_mm ?? 0, lifts = `${k.lifts ? `The ${k.lifts} wheels lift` : "The wheels lift"}, and it leans over by ${deg(tilted)}.`;
  // it tips while the foot goes down: the screw is still in the air
  if (k.line.depth[k.deepest] < 0) return tell(steep ? "It would tip up" : "It tips up", "It tips up while it presses its foot down.", `The robot tips already while it presses its foot down, before the screw touches the ground. ${lifts}`, "It notices, lifts its foot, leaves this weed and drives on.");
  const deep = `At ${mm(f)}`;
  const what: Record<string, string> = {
    tips: `${deep} the ground pushes back at the screw harder than the robot’s weight can hold. ${lifts}`,
    spins: h < 1 ? `${deep} the soil holds the screw more firmly than foot and wheels hold the robot. So the robot turns instead of the screw, ${deg(turned)} round.`
      : `Foot and wheels hold ${h < 1.1 ? "hardly more than the soil twists with" : "more than the soil twists with, but not enough more"}. The robot creeps round, and ${mm(f)} deep it has turned by ${deg(turned)}.`,
    stalls: `${deep} the soil is too firm for the screw’s motor, and the screw stops turning.`,
  };
  const head: Record<string, string> = steep ? { tips: "It would tip up", spins: "It would turn, not the screw", stalls: "The screw would get stuck" } : { tips: "It tips up", spins: "It turns instead of the screw", stalls: "The screw gets stuck" };
  const short: Record<string, string> = { tips: "It tips up. The ground pushes back harder than its weight can hold.", spins: "The robot turns instead of the screw. Foot and wheels hold too little.", stalls: "The screw gets stuck. The soil is too firm for its motor." };
  return tell(head[run.outcome] ?? "It does not hold", short[run.outcome] ?? "It does not hold.", what[run.outcome] ?? `${deep} the simulated pull fails.`,
    !k.notice ? `It notices, ${leaves}.` : late(k) ? `The real program notices it when the robot has ${limit}, ${mm(at)} deep. Then it stops, ${leaves}.`
      : `The real program does not wait for that. It stops as soon as it has ${limit}${at < 1 ? ", here right at the start" : Math.abs(at - f) < 2 ? "" : `, here ${mm(at)} deep`}, ${leaves}.`);
}
/** The program notices no earlier than the depth at which the pull fails, in whole mm: then it cannot be said not to wait for that. */
const late = (k: Track) => k.notice != null && Math.round(read(k.line.depth, k.notice.at)) >= Math.round(k.run.fails_at_mm ?? Infinity);
/** What it means that foot and wheels hold `run.hold_over_twist` times what the soil twists with. The number alone does not say how a pull ends, so the end has its say too:
 *  what the program notices first, and only where it notices nothing what the simulation ends with. */
export function verdictOnTwist(k: Track): string {
  const h = k.run.hold_over_twist ?? Infinity, turns = k.notice ? k.notice.why === "turned" : k.run.outcome === "spins";
  if (k.verdict === "out") return h < 1 ? "For a moment that is not enough, and the robot turns a little." : h < 1.5 ? "That is enough, with little to spare." : "That is plenty.";
  if (turns) return h < 1 ? "That is not enough, and the robot turns." : "That looks like enough, but the robot still creeps round, further than it may.";
  return `But the twist does not decide this pull: ${k.slides ? "the tyres slide." : k.run.outcome === "tips" ? "the robot tips up first." : "the robot leans over too far first."}`;
}
/** The pull on the screw in N: the most of it before the robot stops or the pull fails (null: the pull runs to its end), and the most in the whole simulation. */
export function pullOf(k: Track): { before: number | null; most: number } {
  const most = k.run.pull_n ?? 0; if (k.verdict === "out" || k.slides) return { before: null, most };
  const u = k.notice?.at ?? k.n - 1; let before = read(k.line.pull, u); for (let i = 0; i <= u; i++) before = Math.max(before, k.line.pull[i]);
  return { before: Math.max(0, before), most };
}
/** What the plot of the pull shows, in words. `{n}` in the text is the place of the number `n`, in N, which the page writes as an element of its own.
 *  `weight`: of the robot in N; `pitch`: mm that the screw goes in with its first turn, in which only that weight holds the robot down. */
export function pullSays(k: Track, weight: number, pitch: number): { say: string; n?: number } {
  const { before, most } = pullOf(k), at = k.notice ? read(k.line.depth, k.notice.at) : k.line.depth[k.deepest], ends = k.notice ? "the robot stops" : "it fails", on = k.notice && most > (before ?? 0) + 1 ? ` Without the stop the simulation reaches ${Math.round(most)}\u00a0N.` : "";
  if (before == null) return most > weight ? { n: most, say: `The pull grows to {n}, ${Math.round((most / weight) * 10) / 10} times the robot’s own weight. It can do that because it stands on the same turf that it pulls from: what goes up through the screw comes down through the foot.` } : { n: most, say: "The pull stays below the robot’s own weight. It is {n} at most." };
  if (before >= 1) return { n: before, say: `Until ${ends}, the screw pulls with at most {n}. The plug is never lifted.${on}` };
  if (k.line.depth[k.deepest] < 0) return { say: "The screw never touches the ground here, so it cannot pull." };
  if (on) return { say: `Until ${ends}, the screw does not pull yet.${on}` };
  return { say: (k.notice ? k.notice.why === "leaned" : k.run.outcome === "tips") && at <= pitch ? "Here it never comes to a real pull. While the first turn goes in, nothing holds the robot down but its own weight, and that decides it." : "It ends before the screw pulls." };
}
export const wayWord: Record<Way, string> = { up: "nose up", down: "nose down", across: "across" };
