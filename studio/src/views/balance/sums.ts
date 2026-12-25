/** The questions this page asks of the robot's hand calculations (R, from robot.json), and the words for the answers. */
import type { RobotData, RobotModel, Way } from "../../kit";

export const clamp = (x: number, a: number, b: number) => Math.min(b, Math.max(a, x));
export const deg = (r: number) => (r * 180) / Math.PI, rad = (d: number) => (d * Math.PI) / 180;
/** degrees, 0 up to 360 */
export const round360 = (h: number) => ((h % 360) + 360) % 360;
/** Headings say which way of the robot points down the slope. Its nose is at 270, so the nose itself points this far away from straight down. */
export const noseOff = (heading: number) => { const d = round360(270 - heading); return d > 180 ? d - 360 : d; };

/** what it goes over, in the order of `OUT` in fall.ts */
export const OVER = ["its side", "its back", "its side", "its nose"];
export function noseWords(heading: number): string {
  const a = Math.abs(noseOff(heading));
  return a <= 5 ? "Nose straight down the slope" : a >= 175 ? "Nose straight up the slope" : Math.abs(a - 90) <= 5 ? "Straight across the slope" : a < 90 ? "Nose down, at an angle" : "Nose up, at an angle";
}

/** the three things the design wants room for, in degrees of slope: they add up to R.tipNeeded */
export function neededParts(D: RobotData): { slope: number; bump: number; stop: number } {
  return { slope: D.assume.steepest, bump: deg(Math.atan(D.assume.bump / (2 * D.params.wheel.y))), stop: deg(Math.atan(D.assume.stop_g)) };
}
/** the slope at which it goes over in the direction where that happens first */
export function weakest(R: RobotModel, load: number): { heading: number; angle: number } {
  let heading = 0, angle = Infinity;
  for (let h = 0; h < 360; h += 1) { const a = R.tipAngle(load, h); if (a < angle) { angle = a; heading = h; } }
  return { heading, angle };
}
/** the bin content with which its weakest direction is best */
export function steadiest(R: RobotModel, full: number): { load: number; angle: number } {
  let load = 0, angle = 0;
  for (let l = 0; l <= full; l += 10) { const a = weakest(R, l).angle; if (a > angle) { angle = a; load = l; } }
  return { load, angle };
}

/** Newtons the robot can press the screw down with before any pair of wheels comes off the ground. R.pushRoom looks at the uphill pair only; near the level the
 *  pair at the light end of the robot, its back, can go first, whichever way it points. Where the design's own checks look, both say the same. */
export function push(R: RobotModel, grams: number, slope: number, way: Way): number {
  if (way !== "across") return Math.min(R.pushRoom(grams, slope, way), R.pushRoom(grams, -slope, way === "up" ? "down" : "up"));
  const flat = Math.cos(rad(slope));
  return Math.min(R.pushRoom(grams, slope, "across"), R.pushRoom(grams, 0, "down") * flat, R.pushRoom(grams, 0, "up") * flat);
}
/** Firmest soil, in kPa, in which the first turn needs no more than this push. null: more than the softest soil here allows; Infinity: every soil here will do. */
export function firmest(D: RobotData, R: RobotModel, newton: number): number | null {
  const { start_push: n, shear_kpa: k } = D.params.soil as { start_push: number[]; shear_kpa: number[] };
  return newton < n[0] ? null : newton >= n[n.length - 1] ? Infinity : R.interp(newton, n, k);
}
/** The lightest robot, in grams, with `times` the push this soil needs. null: none up to `most` */
export function lightest(R: RobotModel, kpa: number, slope: number, way: Way, times: number, least: number, most: number): number | null {
  for (let g = least; g <= most; g += 5) if (push(R, g, slope, way) >= times * R.startPush(kpa)) return g;
  return null;
}

/** kPa under each of the four wheels, standing on the level, by the design's own rule for `check:wheel.pressure` */
export function onTurf(D: RobotData, R: RobotModel, grams: number, load: number) {
  const [m0, x0, y0] = D.centre, w = D.params.wheel, r = w.d / 2, wide: number = w.width, long = 2 * Math.sqrt(r * r - (r - D.assume.tyre_sag) ** 2);
  const C = R.centre(1000), bin = (C[2] * C[0] - y0 * m0) / 1000; // how far back the bin's content sits
  const all = grams + load, x = (x0 * grams) / all, y = (y0 * grams + bin * load) / all;
  const wheels = ([[-1, -1], [1, -1], [-1, 1], [1, 1]] as const).map(([sx, sy]) => ({ sx, sy, kpa: ((all / 4) * (1 + (sx * x) / w.x) * (1 + (sy * y) / w.y) * 9.81) / (wide * long) }));
  return { wheels, most: Math.max(...wheels.map((q) => q.kpa)), wide, long };
}
