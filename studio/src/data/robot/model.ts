/** The hand calculations of robots/dentist (budget/budget.py, pull/run.py and mission/crown.py) once more, so that a page can redo them while somebody
 *  moves a slider. The numbers all come from robot.json; the formulas are compared with the Python originals by tests/test_dentist_studio.py, which loads this
 *  file straight into Node: keep it free of imports and of syntax that only a TypeScript compiler understands. */

type Num = Record<string, number>;
export interface Servo extends Num { volts: number; stall: number; stall_a: number; no_load_a: number }
/** robot.json: every number the calculations need. `params` is robots/dentist/params.toml, `assume` the table ASSUME of the budget. */
export interface RobotData {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any -- params.toml has a dozen tables; the ones used here are named below
  params: any;
  assume: Num;
  /** grams and the centre of gravity in mm (x right, y back, z up from the ground) with an empty bin */
  centre: [number, number, number, number];
  parts: Num;
  tipping: { heading_deg: number[]; limit_deg: number; empty: number[]; full: number[] };
  energy: { use_wh: Num; total_wh: number; average_w: number; hours: Num; joules_per_pull: number; seconds_per_pull: number; available_wh: Num; run_hours: Num };
  crown: { radius_mm: [number, number]; own_share: number; root_holds: number } & Record<string, unknown>;
  pull: { joules: number; seconds: number; masses: Num };
  /** soil strength in kPa, torque the screw servo needs there in Nm */
  need: [number, number][];
  /** metres ahead of the screw at which the robot measures the weed for the last time: from there it drives without looking again */
  near_look_m: number;
}
export type Way = "up" | "down" | "across";
/** when the coil has a crown: whole inside the wire, by the share of it that is inside, or as soon as its middle is */
export type CrownRule = "clipped" | "line" | "centre";
export interface Hours { search: number; look: number; pull: number; trips: number }
export interface Watts { driving: number; steering: number; pulling: number; computer: number; other: number }
export interface Use { mass: number; drag: number; pulls: number; electronics?: number }
export interface Cell { health: number; temp: number }
export interface Load { id: string; value: number; limit: number; unit: string; share: number }

export function robotModel(D: RobotData) {
  const p = D.params, A = D.assume, G = 9.81, PI = Math.PI, rad = (d: number) => d * PI / 180, deg = (r: number) => r * 180 / PI;
  const small: Servo = p.servos.small;
  const amps = (s: Servo, t: number) => s.no_load_a + (s.stall_a - s.no_load_a) * t / s.stall;
  const driveTorque = (mass: number, drag: number, slope: number) => mass / 1000 * G * (drag * Math.cos(rad(slope)) + Math.sin(rad(slope))) * p.wheel.d / 2000 / 4;
  const patchLen = () => { const r = p.wheel.d / 2; return 2 * Math.sqrt(r * r - (r - A.tyre_sag) ** 2); };
  let mean = 0; // mean distance from the middle of the tyre's patch
  { const a = p.wheel.width, b = patchLen(), n = 61;
    for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) mean += Math.hypot(a * (i / (n - 1) - .5), b * (j / (n - 1) - .5)) / n / n; }
  const scrubTorque = (mass: number) => .6 * mass / 4000 * G * mean / 1000;

  /** Watt-hours of two hours, by consumer. `electronics`: how many times the estimated draw of camera and computer. */
  function energy({ mass, drag, pulls, electronics = 1 }: Use): { wh: Watts; total: number; hours: Hours } {
    const e: Num = p.electronics_w, conv = p.battery.converter, hours = p.mission.hours, six = (t: number) => small.volts * amps(small, t) / conv;
    const pullH = pulls * D.pull.seconds / 3600, tripH = pulls / A.per_load * (A.trip_m / .30 + 14) / 3600, lookH = pulls * A.look_s / 3600;
    const searchH = hours - pullH - tripH - lookH, rolling = searchH + tripH + lookH / 2;
    const rest = Object.entries(e).reduce((s, [k, v]) => k === "camera_and_computer" ? s : s + v, 0);
    const wh = {
      driving: 4 * six(driveTorque(mass, drag, 0)) * rolling, steering: 4 * six(scrubTorque(mass)) * rolling / 6, pulling: pulls * D.pull.joules / 3600,
      computer: electronics * e.camera_and_computer * hours / conv, other: electronics * rest * hours / conv };
    return { wh, total: Object.values(wh).reduce((a, b) => a + b, 0), hours: { search: searchH, look: lookH, pull: pullH, trips: tripH } };
  }
  /** what cold leaves of the battery: a straight line through 20 °C and 5 °C */
  const cold = (t: number) => t >= 20 ? 1 : 1 - (1 - A.cold) * (20 - t) / 15;
  const available = ({ health, temp }: Cell): number => p.battery.wh * p.battery.usable * health * cold(temp);
  const runHours = (o: Use & Cell): number => p.mission.hours * available(o) / energy(o).total;

  /** weight and centre of gravity with `load` grams in the bin */
  function centre(load: number): [number, number, number, number] {
    const [m, x, y, z] = D.centre, w = m + load, mix = (a: number, b: number) => (a * m + b * load) / w;
    return [w, mix(x, 0), mix(y, 88), mix(z, 75)];
  }
  /** slope at which the robot rolls over towards a heading in degrees: 0 right, 90 back, 180 left, 270 front */
  function tipAngle(load: number, heading: number): number {
    const [, x, y, z] = centre(load), dx = Math.cos(rad(heading)), dy = Math.sin(rad(heading)), w = p.wheel;
    return Math.min(...[[w.x - x, dx], [w.x + x, -dx], [w.y - y, dy], [w.y + y, -dy]].filter((q) => q[1] > 1e-9).map(([room, d]) => deg(Math.atan(room / (z * d)))));
  }
  /** the steepest slope it drives on, plus one wheel on a bump, plus a hard stop */
  const tipNeeded: number = A.steepest + deg(Math.atan(A.bump / (2 * p.wheel.y))) + deg(Math.atan(A.stop_g));

  const interp = (x: number, xs: number[], ys: number[]): number => {
    if (x <= xs[0]) return ys[0];
    for (let i = 1; i < xs.length; i++) if (x <= xs[i]) return ys[i - 1] + (ys[i] - ys[i - 1]) * (x - xs[i - 1]) / (xs[i] - xs[i - 1]);
    return ys[ys.length - 1];
  };
  /** N to press the first turn of the screw into soil of this strength */
  const startPush = (kpa: number): number => interp(kpa, p.soil.shear_kpa, p.soil.start_push);
  /** N the robot can push down with before its uphill wheels lift */
  function pushRoom(grams: number, slope: number, way: Way): number {
    const a = D.pull.masses, free = (p.lift.stroke_on_mast - p.screw.depth) / 1000, screw = p.screw.mass / 1000, wx = p.wheel.x / 1000, wy = p.wheel.y / 1000;
    const parts = [[4 * a.m_wheel, 0, p.wheel.d / 2000], [a.m_mast, -.007, .107], [a.m_carriage, -.018, .135 - free], [screw, 0, .05 - free]];
    parts.push([grams / 1000 - parts.reduce((s, q) => s + q[0], 0), a.com_y, a.com_z]);
    const at = (i: number) => parts.reduce((s, q) => s + q[0] * q[i], 0) / (grams / 1000), y = at(1), h = at(2), s = Math.sin(rad(slope)), k = Math.cos(rad(slope));
    const [arm, half] = way === "across" ? [wx, wx] : way === "up" ? [wy - y, wy] : [wy + y, wy];
    return grams / 1000 * G * Math.min(k, (k * arm - s * h) / half);
  }

  // ---- parts that carry the pull
  function pushForce(torque: number): number { // one lead screw with little friction, the bad case here
    const d = A.screw_mean_d, lead = p.lift.lead, mu = A.screw_mu_low / Math.cos(rad(15));
    return torque * 2000 / d * (PI * d - mu * lead) / (lead + PI * mu * d);
  }
  function shaftStress(pull: number, torque: number): number {
    const s = p.shaft, ro = s.outside_d / 2, ri = s.bore / 2;
    let area = PI * (ro ** 2 - ri ** 2), polar = PI / 2 * (ro ** 4 - ri ** 4);
    for (const [wide, deep] of [s.head_seat, s.nut_seat]) for (const [w, a, b] of [[wide, ro - deep, ro], [s.bolt_hole, ri, ro - deep]]) { area -= w * (b - a); polar -= w * (b ** 3 - a ** 3) / 3; }
    const pulled = pull / area, twisted = torque * 1000 * ro / polar;
    return pulled / 2 + Math.sqrt((pulled / 2) ** 2 + twisted ** 2);
  }
  function boltSqueeze(pull: number, torque: number): number {
    const s = p.shaft, ro = s.outside_d / 2, ri = s.bore / 2, seat = ro - s.nut_seat[1];
    const strips = [[s.bolt_d, ri, ro - s.head_seat[1]], [s.bolt_d, ri, seat], [s.nut[0], seat, seat + s.nut[1]]];
    const area = strips.reduce((q, [w, a, b]) => q + w * (b - a), 0), second = strips.reduce((q, [w, a, b]) => q + w * (b ** 3 - a ** 3) / 3, 0);
    return Math.hypot(pull / area, torque * 1000 * Math.max(...strips.map((q) => q[2])) / second);
  }
  const pinHolds = (d: number, deep: number, lever: number, squeeze: number) => { const r = 2 * lever / deep + 1; return squeeze * d * deep * (Math.sqrt(r * r + 1) - r); };
  /** Load over limit for every part in the pull's way. spindle, lift, release: torque limits in Nm; width: of the corkscrew gears in mm; safety: 1.5 is what the budget uses. */
  function strength({ spindle, lift, release, width, safety }: { spindle: number; lift: number; release: number; width: number; safety: number }): { pull: number; rows: Load[] } {
    const g = p.gears, sc = p.screw, s = p.shaft, cr = p.cradle, k = 1.5 / safety; // the allowed stresses in ASSUME already contain a 1.5
    const pull = 2 * pushForce(lift), twist = spindle * sc.gear, atLeaf = release * sc.gear * .9 * 1000 / sc.leaf.reach, [rod, floor] = s.rod_foot, [sd, sl] = s.motor_sleeve;
    const tooth = spindle * 1000 / (g.screw_module * g.screw_small / 2) / (width * A.face_fit * g.screw_module * g.screw_shape);
    const rows: [string, number, number, string][] = [
      ["gear", tooth, A.tooth_mpa * k, "MPa"],
      ["leaf", atLeaf * sc.leaf.offset / (sc.leaf.tall * sc.leaf.wide ** 2 / 6) + atLeaf / (sc.leaf.tall * sc.leaf.wide), A.tooth_mpa * k, "MPa"],
      ["shaft", shaftStress(pull, twist), A.nylon_layers_mpa * k, "MPa"],
      ["hole", boltSqueeze(pull, twist), A.nylon_mpa * k, "MPa"],
      ["bolt", Math.hypot(pull / 2, twist * 1000 / s.shank) / (5.03 * (s.bolt_d / 3) ** 2), A.bolt_shear_mpa, "MPa"],
      ["sleeve", spindle * 1000 / (PI * sd * sl * sd / 2), A.epoxy_shear_mpa, "MPa"],
      ["pin", pull / 2, pinHolds(cr.pin_d, cr.pin_in_cradle, cr.pin_to_shoe, A.nylon_mpa * k), "N"],
      ["rod", pull / 2 / (PI * rod * floor), A.nylon_shear_mpa * k, "MPa"],
      ["bearing", pull, A.bearing_n, "N"]];
    return { pull, rows: rows.map(([id, value, limit, unit]) => ({ id, value, limit, unit, share: value / limit })) };
  }
  /** Firmest soil in kPa whose twist the screw servo can still turn, from pulls simulated without a torque limit. It knows only the soils in `need`: below what the softest
   *  asks for and above what the firmest asks for it answers with that soil, so compare the torque with `need` before you say it in words. */
  const soilFor = (torque: number): number => interp(torque, D.need.map((q) => q[1]), D.need.map((q) => q[0]));

  /** 0 to 1: does the coil take a crown of this radius that it misses by `off` mm? `bore` is a radius here. Rules as in mission/crown.py. */
  function grip(off: number, crown: number, bore: number, rule: CrownRule): number {
    return rule === "clipped" ? +(off + crown <= bore) : rule === "centre" ? +(off <= bore) : Math.min(1, Math.max(0, (bore - off) / crown));
  }
  /** Share of weeds out at the first try and after a second one. error: one-axis aiming error in mm, bore: inside width of the screw in mm, rnd: random numbers 0..1 */
  function hits({ error, bore, rule, own = D.crown.own_share, n = 40000, rnd }: { error: number; bore: number; rule: CrownRule; own?: number; n?: number; rnd: () => number }): [number, number] {
    const normal = () => Math.sqrt(-2 * Math.log(1 - rnd())) * Math.cos(2 * PI * rnd()), [lo, hi] = D.crown.radius_mm;
    let first = 0, both = 0;
    for (let i = 0; i < n; i++) {
      const crown = lo + (hi - lo) * rnd(), so = error * Math.sqrt(own), sl = error * Math.sqrt(1 - own), ox = normal() * so, oy = normal() * so;
      const lose = () => 1 - D.crown.root_holds * grip(Math.hypot(ox + normal() * sl, oy + normal() * sl), crown, bore / 2, rule), a = lose();
      first += 1 - a; both += 1 - a * lose();
    }
    return [first / n, both / n];
  }
  return { energy, available, runHours, tipAngle, tipNeeded, centre, startPush, pushRoom, strength, soilFor, grip, hits, interp };
}
export type RobotModel = ReturnType<typeof robotModel>;
