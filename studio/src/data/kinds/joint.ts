/** One robotic joint: an axial sandwich, output side first. */
import { money, num, unitText, withUnit } from "../format";
import { headline } from "../metrics";
import type { Fact, Kind, Layer } from "./types";

const layers: Layer[] = [
  { id: "load", word: "Swing", thing: "Arm and payload", does: "Move the joint and see how it responds", bands: [], domains: ["model"], tone: "deep" },
  { id: "output", word: "Strength", thing: "Output flange and bearing", does: "Where it bends, and how much strength is left", bands: ["output"], domains: ["mechanical-strength"], tone: "sheet" },
  { id: "reducer", word: "Gears", thing: "Gearbox", does: "Teeth, play, friction and fits", bands: ["reducer"], domains: ["mechanical", "sizing"], tone: "ink" },
  { id: "motor", word: "Control", thing: "Motor", does: "Torque, heat and the loops around them", bands: ["mount", "motor"], domains: ["control", "thermal"], tone: "sheet" },
  { id: "board", word: "Wiring", thing: "Circuit carrier", does: "Modules, channels and every wire", bands: ["bay_front", "board"], domains: ["electrical", "wiring"], tone: "hatch" },
  { id: "bay", word: "Brain", thing: "Electronics bay", does: "Firmware and what it learned", bands: ["bay_rear"], domains: ["firmware", "learning"], tone: "ink" },
  { id: "cap", word: "Build", thing: "Rear cap", does: "Print, buy, solder, put together", bands: ["rear_cap"], domains: ["print", "cost", "build", "assembly", "requirements", "requirement"], tone: "deep" },
];

export const joint: Kind = {
  id: "joint", noun: "joint", layers,
  parts: [
    [/^part:(test_arm|payload|bench_stand|screws_(arm|payload|stand)|inserts_payload)/, "load"],
    [/^part:(motor|mount|housing$|magnet_(motor|cup)|encoder_magnet|bearing_rear)/, "motor"],
    [/^part:(output|planet_carrier|pin_plate|hub_cap|front_|face_plate|bearing_(front|output|nose)|preload|sensor_|pinion|encoder_pinion|bearing_pinion|magnet_output)/, "output"],
    [/^part:(sun|planet|ring|disc|eccentric|roller|shaft|nose)/, "reducer"],
    [/^part:carrier/, "board"],
    [/^part:(rear_cap|screw|insert|dowel|nut|washer|standoff)/, "cap"],
  ],
  rig: /^part:(test_arm|payload|bench_stand|screws_(arm|payload|stand)|inserts_payload)/,
  rules: [
    // strength is told apart from gear geometry by its id, since both are "mechanical"
    [/^check:(stress|strength|stiffness|tilt|bearing|repair\.fuse)/, "output"],
    [/^req:|^check:(pack|build|guide|bom|print|cost)\./, "cap"],
    [/^module:mcu$/, "bay"], [/^(net|wire|pin|module):/, "board"],
    [/^(param|check):(motor|driver|i_peak|i_cont|thermal|control|elec\.(current|voltage))/, "motor"],
    // the housing's plastic belongs to what gets hot in it, the fuse to the flange it sits in
    [/^param:material\.housing/, "motor"], [/^param:fuse\./, "output"],
    [/^param:(reducer|friction|bearing|material|gears)/, "reducer"], [/^param:mcu/, "bay"],
  ],
  rest: "reducer",
  /** Real thickness of every layer from layout.json. The load has none. */
  bands: (l) => layers.map((L) => {
    const zs = L.bands.map((b) => l?.z[b]).filter((z): z is [number, number] => !!z);
    if (!zs.length) return { layer: L.id, mm: null, z0: 0, z1: 0 };
    const z0 = Math.min(...zs.map((z) => z[0])), z1 = Math.max(...zs.map((z) => z[1]));
    return { layer: L.id, mm: z1 - z0, z0, z1 };
  }),
  facts(layer, m, size, layersOf) {
    const M = m.metrics, R = m.intent.requirements, out: Fact[] = [], ids = new Set(m.entities.map((e) => e.id));
    const add = (x: number | null | undefined, unit: string, label: string, id?: string) => { if (x != null && Number.isFinite(x)) out.push({ v: unit === "GBP" ? money(x) : num(x), unit: unit === "GBP" ? "" : unitText(unit), label, id: id && ids.has(id) ? id : undefined }); };
    const count = (r: RegExp) => { const n = m.entities.filter((e) => r.test(e.id)).length; return n || null; };
    if (layer === "load") { add(R.payload_kg * 1000, "g", `on a ${num(R.arm_length_m * 1000)} mm arm`, "req:payload_kg"); add(headline(m, "speed_min_rad_s"), "rad/s", "under load"); add(R.torque_peak_nm, "Nm", "wanted at the peak", "req:torque_peak_nm"); }
    if (layer === "output") { add(headline(m, "torque_peak_nm"), "Nm", "at the peak"); add(headline(m, "torque_cont_nm"), "Nm", "continuous"); add(m.checks.filter((c) => layersOf(c)[0] === layer || c.id.startsWith("check:stress")).length || null, "", "strength checks"); }
    if (layer === "reducer") { add(size?.ratio ?? M.ratio, ": 1", size?.reducer_type ?? "gear ratio", "param:reducer.ratio"); if (size?.reducer.zs) out.push({ v: [size.reducer.zs, size.reducer.zp, size.reducer.zr].map(num).join(", "), unit: "", label: "sun, planet and ring teeth" }); add(headline(m, "backlash_max_deg"), "deg", "of play when new"); }
    if (layer === "motor") { add(size?.i_cont_a, "A", "continuous"); add(size?.i_peak_a, "A", "at the peak"); add(M.pm_deg ?? M.phase_margin_deg, "deg", "phase margin, worst joint"); add(M.tw_max_c ?? M.winding_c, "C", "hottest winding"); }
    if (layer === "board") { add(count(/^wire:/), "", "wires, cut and pressed in"); add(count(/^module:/), "", "boards and parts"); add(R.bus_v, "V", "supply", "req:bus_v"); }
    if (layer === "bay") { add(M.swingup_success, "%", "of swing-ups land"); add(M.track_rms_mrad, "mrad", "tracking error"); add(count(/^block:/), "", "blocks of firmware and models"); }
    if (layer === "cap") { add(M.print_h, "h", "on the printer"); add(headline(m, "bom_max_gbp"), "GBP", "of parts and filament"); add(M.print_g, "g", "of plastic"); }
    return out;
  },
  short: (m, size) => [["Supply", withUnit(m.intent.requirements.bus_v, "V"), "req:bus_v"], ...(size ? [["Gearbox", `${num(size.ratio)} : 1, ${size.reducer_type}`, "param:reducer.ratio"] as [string, string, string]] : []),
    ...(m.metrics.print_h == null ? [] : [["Printing", withUnit(m.metrics.print_h, "h"), m.entities.some((e) => e.id === "check:print.time") ? "check:print.time" : "param:print.layer_mm"] as [string, string, string]])],
  stage: { cut: 44, arm: true },
  readOnly: { say: "Read-only copy. Start the server to talk to Knuckle.", phone: true },
  recipe: "joint", called: "Robot joint",
  order: "Describe the joint: what it moves, how strong, how small, what you can print and solder",
  noSteps: "No build recorded",
  shouts: "layer",
};
