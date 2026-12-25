/** The six things a reader can change, in the design's own values, and the sums that follow from them. The sums themselves are the kit's (R). */
import { hours, num, pct, withUnit, type RobotData, type RobotModel, type Status } from "../../kit";

export interface Setting { temp: number; health: number; drag: number; electronics: number; pulls: number; mass: number }
export type KnobId = keyof Setting;
export interface Knob {
  id: KnobId; name: string; /** the same thing as the subject of a sentence: "... makes the biggest difference" */ subject: string; min: number; max: number; step: number; design: number; entity: string;
  /** the value as people say it */
  say: (v: number) => string;
  /** one sentence: what this value means, or what is assumed. `now`: where all the sliders stand */
  means: (v: number, now: Setting) => string;
  /** places on the track that have a name */
  marks: { at: number; text: string }[];
  /** the stretch the design has figures for, and what to call it */
  known?: [number, number, string];
  /** "the cold": who is to blame when it costs, and who to thank when it helps */
  blame: (v: number) => string;
}
/** the drag the check with long grass is worked out with; robot.json does not carry it */
export const LONG_GRASS = 0.3;

export function designOf(D: RobotData): Setting {
  // budget.py: "empty[0] + full_bin_g / 3", the bin is a third full on average
  return { temp: 20, health: 1, drag: D.assume.grass_drag, electronics: 1, pulls: D.assume.pulls, mass: D.centre[0] + D.assume.full_bin_g / 3 };
}
export const run = (R: RobotModel, s: Setting) => R.runHours(s);
export const same = (a: Setting, b: Setting) => (Object.keys(a) as KnobId[]).every((k) => Math.abs(a[k] - b[k]) < 1e-6);
export const goalOf = (D: RobotData): number => D.params.mission.hours;
export const statusOf = (D: RobotData, h: number): Status => { const g = goalOf(D); return h < g ? "fail" : (h - g) / g < D.assume.margin ? "warn" : "pass"; };
export const minutes = (h: number) => hours(Math.abs(h) * 3600);

export function knobs(D: RobotData, R: RobotModel): Knob[] {
  const o = designOf(D), A = D.assume, aged: number = D.params.battery.aged, empty = D.centre[0], full = empty + A.full_bin_g, kg = (g: number) => withUnit(g / 1000, "kg");
  // what the battery has to give for them: the converter in between keeps a part of it
  const watts = Object.values(D.params.electronics_w as Record<string, number>).reduce((a, b) => a + b, 0) / D.params.battery.converter, goal = goalOf(D);
  // every pull takes its time: more than this many do not fit into the two hours
  const h1 = R.energy({ ...o, pulls: 1 }).hours, most = Math.floor(goal / (goal - h1.search));
  const cold = (t: number) => 1 - R.available({ health: 1, temp: t }) / R.available({ health: 1, temp: 20 });
  return [
    { id: "temp", name: "Air temperature", subject: "The air temperature", min: -5, max: 35, step: 1, design: o.temp, entity: "param:battery.wh", known: [5, 20, "known: 5 to 20 °C"], say: (v) => withUnit(v, "C"),
      means: (v) => (v < 5 ? `Cold takes ${pct(cold(v))} of the charge. Below 5 °C this is a guess: the same line, carried on.` : v > 20 ? "Counted like 20 °C, a guess. What heat does has not been worked out." : v === 20 ? "Cold takes nothing here. The design has a figure for 5 and for 20 °C." : `Cold takes ${pct(cold(v))} of the charge.`),
      marks: [], blame: (v) => (v < o.temp ? "the cold" : "the warmth") },
    { id: "health", name: "What the battery still holds", subject: "What the battery still holds", min: Math.round((aged - 0.2) * 100) / 100, max: 1, step: 0.01, design: 1, entity: "part:battery", say: (v) => pct(v),
      means: (v) => (v > 0.995 ? "Like new." : v > aged + 0.005 ? "It has lost a little for good." : v > aged - 0.005 ? "What the design calls an aged battery." : "More worn than the design plans for."),
      marks: [{ at: aged, text: "aged" }], blame: () => "the worn battery" },
    { id: "drag", name: "Drag of the grass", subject: "The drag of the grass", min: 0.1, max: 0.4, step: 0.01, design: o.drag, entity: "param:energy.average", say: (v) => `${pct(v)} of the weight`,
      means: (v, now) => `${v < o.drag - 0.005 ? "Easier than the design expects" : v < o.drag + 0.005 ? "Normal grass, a guess of the design" : v < LONG_GRASS - 0.005 ? "Longer or wetter than normal" : "Long grass"}. It takes ${withUnit(Math.round(v * 9.81 * now.mass / 100) / 10, "N")} to keep it rolling.`,
      marks: [{ at: LONG_GRASS, text: "long grass" }], blame: (v) => (v > o.drag ? "the longer grass" : "the easier grass") },
    { id: "electronics", name: "Camera, computer and electronics", subject: "Everything electronic together", min: 0.5, max: 3, step: 0.1, design: 1, entity: "param:electronics_w.camera_and_computer", say: (v) => withUnit(Math.round(v * watts * 10) / 10, "W"),
      means: (v) => (Math.abs(v - 1) < 0.01 ? "What the design estimates, with the loss on the way from the battery. Nobody has measured it." : (v < 1 ? `${pct(v)} of what the design estimates.` : `${num(v)} times what the design estimates.`)),
      marks: [{ at: 2, text: "twice" }], blame: (v) => (v > 1 ? "the higher draw" : "the lower draw") },
    { id: "pulls", name: "Pulls with the screw in two hours", subject: "Pulling weeds", min: 0, max: most, step: 1, design: o.pulls, entity: "param:pull.seconds", say: (v) => num(v),
      means: (v) => { const left = R.energy({ ...o, pulls: v }).hours.search * 3600; return v >= most ? "No more fit into two hours: no time is left to search." : v === 0 ? "It only drives and looks." : `Leaves ${hours(left)} for the search. Some weeds need two pulls.`; },
      marks: [], blame: (v) => (v > o.pulls ? "pulling more" : "pulling less") },
    { id: "mass", name: "Weight, with the weeds in the bin", subject: "The weight of the robot", min: Math.floor((empty - 500) / 500) * 500, max: Math.ceil((full + 500) / 500) * 500, step: 10, design: o.mass, entity: "param:balance.full", say: kg,
      means: (v) => (Math.abs(v - o.mass) < 6 ? "The bin a third full, as on an average trip." : v < empty - 5 ? "Lighter than the design." : v < full - 5 ? "Between an empty and a full bin." : v < full + 6 ? "A full bin all the time." : "Heavier than with a full bin."),
      marks: [{ at: empty, text: "bin empty" }, { at: full, text: "bin full" }], blame: (v) => (v > o.mass ? "the extra weight" : "the lower weight") },
  ];
}

export interface Preset { id: string; name: string; what: string; set: Setting; more?: string }
export function presets(D: RobotData): Preset[] {
  const o = designOf(D), aged: number = D.params.battery.aged, full = D.centre[0] + D.assume.full_bin_g;
  return [
    { id: "spring", name: "Spring day, new battery", what: "20 °C, normal grass", set: o },
    { id: "frost", name: "The first frost", what: "0 °C, new battery", set: { ...o, temp: 0 }, more: "This counts the battery only. Whether the screw gets into frozen ground is another question." },
    { id: "summer", name: "Third summer, long grass", what: "25 °C, aged battery", set: { ...o, temp: 25, health: aged, drag: LONG_GRASS }, more: "“Third summer” is only a name for an aged battery. How fast this one ages is not known." },
    { id: "thirsty", name: "Computer twice as thirsty", what: "with all other electronics", set: { ...o, electronics: 2 }, more: "The draw of the electronics is the least certain number here, so this is the day to be ready for." },
    { id: "worst", name: "Aged, cold and long grass", what: "5 °C, bin always full", set: { ...o, temp: 5, health: aged, drag: LONG_GRASS, mass: full }, more: "This is the hardest day the design was checked for." },
  ];
}

/** one row of "what costs most": hours over the whole way of a slider, the others as chosen */
export interface Reach { knob: Knob; at: number[]; h: number[]; worst: number; best: number }
export function reaches(R: RobotModel, ks: Knob[], s: Setting, n = 120): Reach[] {
  return ks.map((knob) => {
    const at = Array.from({ length: n + 1 }, (_, i) => { const k = Math.round(((knob.max - knob.min) * (i / n)) / knob.step); return Math.min(knob.max, Number((knob.min + k * knob.step).toFixed(6))); });
    const h = at.map((v) => run(R, { ...s, [knob.id]: v }));
    let worst = 0, best = 0;
    h.forEach((x, i) => { if (x < h[worst] - 1e-9) worst = i; if (x > h[best] + 1e-9 || (Math.abs(x - h[best]) < 1e-9 && Math.abs(at[i] - knob.design) < Math.abs(at[best] - knob.design))) best = i; });
    return { knob, at, h, worst, best };
  }).sort((a, b) => b.h[b.best] - b.h[b.worst] - (a.h[a.best] - a.h[a.worst]));
}
/** the setting on a row that gives this many hours; of several, the one nearest to the design */
export function settingFor(r: Reach, hours: number): number {
  let i = 0;
  r.h.forEach((x, k) => { const d = Math.abs(x - hours) - Math.abs(r.h[i] - hours); if (d < -1e-9 || (Math.abs(d) < 1e-9 && Math.abs(r.at[k] - r.knob.design) < Math.abs(r.at[i] - r.knob.design))) i = k; });
  return r.at[i];
}
