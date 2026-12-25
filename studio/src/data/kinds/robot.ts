/** A small garden robot that pulls weeds with a corkscrew. The slabs run from the tool at the top to the shell that covers it all; their heights follow what each group weighs. */
import { money, num, withUnit } from "../format";
import type { Fact, Kind, Layer } from "./types";

const layers: Layer[] = [
  { id: "load", word: "Pull", thing: "Corkscrew and its motor", does: "Pick a soil and a slope, and see whether the robot can pull there", bands: [], domains: ["model"], tone: "deep" },
  { id: "output", word: "Strength", thing: "Lift tower and foot", does: "What the printed parts carry, and which one gives first", bands: [], domains: ["mechanical-strength"], tone: "sheet" },
  { id: "reducer", word: "Lawn", thing: "Weed bin and paddle", does: "Two hours on the grass, one weed after the other", bands: [], domains: ["learning"], tone: "ink" },
  { id: "motor", word: "Balance", thing: "Chassis and wheels", does: "Weight against the screw's push, and when it tips", bands: [], domains: ["mechanical", "control"], tone: "sheet" },
  { id: "board", word: "Battery", thing: "Battery and its contacts", does: "Where the watt-hours go", bands: [], domains: ["electrical", "thermal"], tone: "hatch" },
  { id: "bay", word: "Aim", thing: "Camera and boards", does: "How close the screw must land", bands: [], domains: ["firmware"], tone: "ink" },
  { id: "cap", word: "Build", thing: "Shell and bumper", does: "Print it, buy the rest, put it together", bands: [], domains: ["print", "cost", "requirement"], tone: "deep" },
];
/** Three numbers per slab: metric, unit, what it says, element */
const NUMBERS: Record<string, [key: string, unit: string, label: string, id: string][]> = {
  load: [["pull_n", "N", "to lift a plug of moist soil", "param:pull.lift"], ["pull_depth_mm", "mm", "deep", "param:pull.to"], ["pull_s", "s", "per weed", "param:pull.seconds"]],
  output: [["tooth_mpa", "MPa", "in the gear teeth", "check:strength.tooth"], ["tooth_limit_mpa", "MPa", "is all damp nylon may carry", "param:material.nylon"], ["lift_most_n", "N", "is the most the lift can pull", "param:lift.most"]],
  reducer: [["weeds_2h", "", "weeds pulled in two hours", "param:mission.weeds"], ["after_retry_pct", "%", "come out within two tries", "param:mission.after_retry"], ["area_m2", "m²", "looked at", "param:mission.area"]],
  motor: [["mass_g", "g", "with an empty bin", "check:balance.weight"], ["tip_deg", "deg", "is where it tips over", "check:balance.tip"], ["pull_slope_deg", "deg", "is the steepest it pulls on", "param:pull.max_slope_deg"]],
  board: [["run_h", "h", "with a new battery", "check:battery.run_new_20"], ["average_w", "W", "on average", "param:energy.average"], ["battery_wh", "Wh", "in three cells", "param:battery.wh"]],
  bay: [["aim_error_mm", "mm", "assumed aiming error", "param:crown.error"], ["first_try_pct", "%", "of the first tries succeed", "param:mission.first_try"], ["bore_mm", "mm", "wide inside the corkscrew", "param:screw.inside_d"]],
  cap: [["print_h", "h", "on the printer", "param:print.hours"], ["print_g", "g", "of filament", "param:print.grams"], ["bom_gbp", "GBP", "of parts to buy", "param:cost.parts"]],
};

export const robot: Kind = {
  id: "robot", noun: "robot", layers,
  parts: [
    [/^part:(coil|shaft|disc|cap$|cradle|screw_motor|motor_gear$|sleeve|lower_race$|upper_race$|nuts|pivot_pins|guide_pins|shoe_)/, "load"],
    [/^part:(foot|side_|mast_top|guide_|crank|shim|screws|thrust|top_bearings|lift_motors|screw_gears|rod_feet|cover_|motor_gears|fins|flaps)/, "output"],
    [/^part:(bin|rear_door|door_|paddle)/, "reducer"],
    [/^part:(battery|bands|plungers|tongue|plug_holder|power)/, "board"],
    [/^part:(eye|board_wall|pi$|motor_board|rtk|face|pupils|lamps|range_|tool_plug|antenna|stalk)/, "bay"],
    [/^part:(shell|soft_mounts|bumper|start|stop)/, "cap"],
    [/^part:/, "motor"],
  ],
  rig: null,
  rules: [
    [/^(check|param):(strength|material|gears|shaft|cradle|lift|foot)\./, "output"],
    [/^(check|param):(pull|screw|soil)\./, "load"], [/^(check|param):(mission|bin|lawn)\./, "reducer"], [/^(check|param):(balance|wheel|drive|tipping)\./, "motor"],
    [/^(check|param):(battery|energy|rail|electronics_w)\./, "board"], [/^(check|param):(crown|aim|camera|software)\./, "bay"], [/^(check|param):(print|cost)\.|^(req|design|file|step):/, "cap"],
  ],
  rest: "motor",
  stuff: [
    [/^part:(rims|knuckle|disc|paddle$|crank$|battery_case|antenna_)/, "gear"], [/^part:(tyres|bumper|soft_mounts|flaps|face|pupils|eye_mount|shaft|motor_gear|screw_gears|paddle_|door_lever)/, "output"],
    [/^part:(drive|steer|crank_servo|lift_motors|screw_motor|paddle_servo|battery$|range_|tool_plug)/, "darksteel"], [/^part:(pi|motor_board|rtk|power|eye)$/, "board"], [/^part:(tub|deck|cradle|foot|side_|mast_top|guide_|shoe_|cover_)/, "carrier"],
    [/^part:(lamps|stop|start|antenna|stalk|tongue)/, "other"],
  ],
  bands: (l) => layers.map((L) => { const g = l?.mass_g?.[L.id]; return { layer: L.id, mm: null, z0: 0, z1: 0, size: g, unit: "g" }; }),
  facts(layer, m) {
    const ids = new Set(m.entities.map((e) => e.id));
    return NUMBERS[layer].flatMap(([key, unit, label, id]): Fact[] => { const x = m.metrics[key]; return x == null ? [] : [{ v: unit === "GBP" ? money(x) : num(x), unit: unit === "GBP" ? "" : unit === "deg" ? "°" : unit, label, id: ids.has(id) ? id : undefined }]; });
  },
  columns: true,
  short(m) {
    const M = m.metrics, out: [string, string, string][] = [];
    if (M.length_mm) out.push(["Size", `${num(M.length_mm)} × ${num(M.width_mm)} × ${num(M.height_mm)} mm`, "param:body.length"]);
    if (M.print_h) out.push(["Printing", `${withUnit(M.print_h, "h")}, ${num(M.plates)} plates`, "param:print.hours"]);
    if (M.bom_gbp) out.push(["Parts to buy", money(M.bom_gbp), "param:cost.parts"]);
    return out;
  },
  stage: { cut: 118, hero: "auto", arm: false, whole: true },
  readOnly: { say: "Read-only copy. Ask Claude to change the robot's numbers.", phone: false, always: "Claude reads your comments before the next change." },
  called: "Robot",
  noSteps: "From models and simulations",
  shouts: "robot",
};
