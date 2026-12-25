/** The nine links between the servos and the weed: what they are called, what they do, where they sit, and what each slider does to them.
 *  All loads and limits come from R.strength(); nothing here knows a number of its own. */
import type { RobotData, RobotModel, Status } from "../../kit";

export type DialId = "spindle" | "lift" | "release" | "width" | "safety";
export type Dials = Record<DialId, number>;
/** the three ways force runs through the machine, one after the other in every pull */
export type Way3 = "twist" | "pull" | "push";
export type LinkId = "gear" | "leaf" | "shaft" | "hole" | "bolt" | "sleeve" | "pin" | "rod" | "bearing";
export type Load = ReturnType<RobotModel["strength"]>["rows"][number];

export const WAYS: Record<Way3, { slot: number; name: string; act: string; say: string; /** the same in one line, for a phone */ line: string }> = {
  twist: { slot: 1, name: "Twist", act: "Screw in", say: "The twist runs from the servo through two printed gears into the shaft, and through one bolt into the corkscrew.", line: "The servo twists the corkscrew in, through two gears." },
  pull: { slot: 0, name: "Pull", act: "Pull out", say: "The pull runs up the corkscrew into the bearing and the cradle, over two pins, and back down both lead screws into the foot.", line: "The pull goes up the corkscrew and down into the foot." },
  push: { slot: 2, name: "Push-off", act: "Wind off", say: "The screw turns backwards over the bin. A small leaf on the disc catches a rib, so the disc winds down and pushes the weed off.", line: "The screw turns back, and the disc pushes the weed off." },
};
export const WAY_OF: Partial<Record<DialId, Way3>> = { spindle: "twist", lift: "pull", release: "push", width: "twist" };

export interface Link {
  id: LinkId; check: string; name: string; /** where there is little room */ short: string; does: string; way: Way3;
  /** toned by how full this link is */
  parts: string[];
  /** also solid while the camera is close: what it works against */
  with: string[];
  /** a sentence or two for whoever taps the bar */
  tell: (D: RobotData) => string; gives: string;
}
const part = (...s: string[]) => s.map((x) => `part:${x}`), pc = (x: number) => `${Math.round(x * 100)}%`;
export const LINKS: Link[] = [
  { id: "gear", check: "check:strength.tooth", name: "Teeth of the corkscrew gears", short: "gear teeth", does: "Hand the servo's twist to the screw.", way: "twist", parts: part("shaft", "motor_gear"), with: part("sleeve", "screw_motor"),
    tell: (D) => `The sum lets a single tooth of the small gear take the whole twist, and trusts only ${pc(D.assume.face_fit)} of its width, because printed gears never touch all along.`, gives: "A tooth would crack at its root, and the screw would stop turning." },
  { id: "leaf", check: "check:strength.leaf", name: "Leaf of the release disc", short: "disc leaf", does: "Holds the disc while the weed comes off.", way: "push", parts: part("disc"), with: part("coil"),
    tell: () => "It is a springy strip on the edge of the disc. When the screw turns backwards, the strip has to stop the whole disc from turning along.", gives: "The leaf would fold over. The disc would then turn along with the screw, and the weed would stay on." },
  { id: "shaft", check: "check:shaft.layers", name: "Shaft, between its printed layers", short: "shaft layers", does: "Carries twist and pull to the corkscrew.", way: "pull", parts: part("shaft"), with: part("coil", "lower_race", "upper_race"),
    tell: () => "A printed part is weakest between two layers. The sum takes the thinnest spot, at the bolt hole, and lets twist and pull come at the same time. In a real pull they come one after the other.", gives: "The shaft would come apart in two rings, like a stack of coins." },
  { id: "hole", check: "check:shaft.squeeze", name: "Bolt hole in the shaft", short: "bolt hole", does: "Plastic that the steel bolt leans on.", way: "pull", parts: part("shaft"), with: part("coil"),
    tell: () => "The bolt is much harder than the plastic around it. Both the twist and the pull press it against the wall of its hole.", gives: "The hole would grow longer and the corkscrew would get loose." },
  { id: "bolt", check: "check:shaft.bolt", name: "Steel bolt through the shaft", short: "steel bolt", does: "Locks the corkscrew into the plastic.", way: "pull", parts: part("coil"), with: part("shaft"),
    tell: (D) => `One stainless bolt, ${D.params.shaft.bolt_d} mm thick, goes right through the corkscrew's steel shank. Twist and pull try to cut it on both sides.`, gives: "The bolt would be cut, and the corkscrew could stay in the lawn." },
  { id: "sleeve", check: "check:strength.sleeve", name: "Glue around the toothed sleeve", short: "glued sleeve", does: "Holds a metal sleeve in the printed gear.", way: "twist", parts: part("sleeve"), with: part("screw_motor"),
    tell: () => "The servo's own teeth are too fine to print, so a bought metal sleeve is glued into the small gear. Only the glue is counted. The notches that also hold it are extra.", gives: "The glue would let go, and the servo would turn without the gear." },
  { id: "pin", check: "check:cradle.pin", name: "Pivot pins in the cradle", short: "pivot pins", does: "Two steel pins, each with half the pull.", way: "pull", parts: part("pivot_pins_1", "pivot_pins_2"), with: part("shoe_r", "shoe_l", "screws_1", "screws_2"),
    tell: () => "The screw and its servo hang in a printed cradle on two short pins, and the cradle tips on them. The weak spot is the plastic around them: a pin that is pulled sideways starts to tilt in its hole.", gives: "The hole would widen, the pin would lean, and the corkscrew would no longer stand upright." },
  { id: "rod", check: "check:strength.rod_foot", name: "Feet under the lead screws", short: "lead screw feet", does: "Thin floors that take the push down.", way: "pull", parts: part("rod_feet_1", "rod_feet_2"), with: part("screws_1", "screws_2", "thrust_1", "thrust_2"),
    tell: (D) => `When the lift pulls up, both lead screws push down just as hard. Each one stands on a printed floor ${D.params.shaft.rod_foot[1]} mm thick.`, gives: "The lead screw would punch through its floor, and the lift would lose its grip." },
  { id: "bearing", check: "check:shaft.bearing", name: "Ball bearing under the gear", short: "ball bearing", does: "Carries the pull, and lets the screw turn.", way: "pull", parts: part("lower_race"), with: part("shaft"),
    tell: () => "It is a bought bearing, made for turning. Being pulled along its axis is not what it is for, so the limit here is half of what the maker allows at rest.", gives: "The balls would press dents into their track, and the screw would run rough." },
];
export const linkOf = (id: string | undefined) => LINKS.find((l) => l.id === id);
export const CHAIN = [...new Set(LINKS.flatMap((l) => l.parts))];
export const NINE = new Set(LINKS.map((l) => l.check));

/** over: past the limit. warn: less than a tenth left, as in the pipeline's own checks */
export const statusOf = (share: number): Status => (share > 1 ? "fail" : share > 0.9 ? "warn" : "pass");
/** 1.5 is the reserve that the allowed loads in robot.json already contain; R.strength() counts from there */
export const designOf = (D: RobotData): Dials => ({ spindle: D.params.screw.spindle_limit, lift: D.params.lift.pull_limit, release: D.params.screw.release_limit, width: D.params.gears.screw_width, safety: 1.5 });

export interface DialSpec { id: DialId; name: string; unit: string; entity: string; min: number; max: number; step: number }
/** Torque sliders end where the servo itself ends: at the torque that stops it. */
export const dialsOf = (D: RobotData): DialSpec[] => [
  { id: "spindle", name: "Torque limit of the corkscrew", unit: "Nm", entity: "param:screw.spindle_limit", min: 0.6, max: D.params.servos.spindle.stall, step: 0.1 },
  { id: "lift", name: "Torque limit of each lift servo", unit: "Nm", entity: "param:lift.pull_limit", min: 0.1, max: Math.floor(D.params.servos.lift.stall * 20) / 20, step: 0.05 },
  { id: "release", name: "Torque limit for winding off", unit: "Nm", entity: "param:screw.release_limit", min: 0.2, max: D.params.screw.spindle_limit, step: 0.05 },
  { id: "width", name: "Width of the corkscrew gears", unit: "mm", entity: "param:gears.screw_width", min: 4, max: 16, step: 0.2 },
  { id: "safety", name: "Reserve on the printed plastic", unit: "x", entity: "param:material.nylon", min: 1, max: 3, step: 0.1 },
];

export interface Edge { /** the setting at which the first link is exactly full; null: none is, anywhere on the slider */ at: number | null; link: LinkId | null; /** true: too much above it. false: too much below it */ above: boolean;
  /** no setting on this slider will do: `link` is over its limit even at `at`, the gentle end */ never: boolean }
/** For every slider: which links it moves, and where the first of them is full. Everything else stays where the reader has put it. Found by trying, so it can never
 *  disagree with the sums. */
export function edges(R: RobotModel, now: Dials, specs: DialSpec[]): Record<DialId, Edge & { moves: LinkId[]; each: Partial<Record<LinkId, number>> }> {
  const share = (o: Dials) => Object.fromEntries(R.strength(o).rows.map((r) => [r.id, r.share])) as Record<LinkId, number>;
  return Object.fromEntries(specs.map((s) => {
    const lo = share({ ...now, [s.id]: s.min }), hi = share({ ...now, [s.id]: s.max }), above = s.id !== "width";
    const moves = LINKS.map((l) => l.id).filter((id) => Math.abs(hi[id] - lo[id]) > 1e-9), each: Partial<Record<LinkId, number>> = {};
    for (const id of moves) {
      if (lo[id] > 1 === hi[id] > 1) continue;
      let a = s.min, b = s.max; const low = lo[id] > 1;
      for (let i = 0; i < 26; i++) { const m = (a + b) / 2; if (share({ ...now, [s.id]: m })[id] > 1 === low) a = m; else b = m; }
      each[id] = (a + b) / 2;
    }
    const found = Object.entries(each).sort((p, q) => (above ? p[1] - q[1] : q[1] - p[1]))[0] as [LinkId, number] | undefined;
    // already too much at the gentle end of the slider: nowhere on it is every link inside its limit. The fullest one there is named
    const gentle = above ? lo : hi, worst = [...moves].sort((p, q) => gentle[q] - gentle[p])[0], never = worst != null && gentle[worst] > 1;
    return [s.id, { ...(never ? { at: above ? s.min : s.max, link: worst } : { at: found?.[1] ?? null, link: found?.[0] ?? null }), above, never, moves, each }];
  })) as ReturnType<typeof edges>;
}
