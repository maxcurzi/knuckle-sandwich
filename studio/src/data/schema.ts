// Generated from knuckle/schema.py by studio/scripts/gen_types.py. Do not edit by hand.

export type Confidence = "datasheet" | "measured" | "vendor" | "calculated" | "estimate" | "unknown";
export type Status = "pass" | "warn" | "fail" | "unknown";
export type Role = "fixed" | "motor" | "planet" | "disc" | "output" | "encoder_gear";

export interface Requirements {
  torque_peak_nm: number;
  torque_peak_s: number;
  torque_cont_nm: number;
  speed_min_rad_s: number;
  bus_v: number;
  od_max_mm: number;
  length_max_mm: number;
  mass_max_g: number;
  backlash_max_deg: number;
  bom_max_gbp: number;
  ambient_c: number;
  arm_length_m: number;
  payload_kg: number;
  can_bus: boolean;
  output_encoder: boolean;
}

export interface Lock {
  target: string;
  value: unknown;
  reason: string;
  by: string;
}

export interface DesignIntent {
  name: string;
  title: string;
  brief: string;
  requirements: Requirements;
  params: Record<string, unknown>;
  locks: Lock[];
}

export interface DesignPoint {
  motor: string;
  driver: string;
  mcu: string;
  reducer_type: "planetary" | "cycloidal";
  ratio: number;
  reducer: Record<string, number>;
  bearings: Record<string, string>;
  material_gears: string;
  material_housing: string;
  material_carrier: string;
  i_peak_a: number;
  i_cont_a: number;
  predicted: Record<string, number>;
  search: Record<string, unknown>;
}

export interface Layout {
  od_mm: number;
  length_mm: number;
  z: Record<string, [number, number]>;
  board_radius_mm: number;
  board_thickness_mm: number;
  board_keepouts: Record<string, number>[];
  board_front_height_mm: number;
  board_rear_height_mm: number;
  motor_wire_exit: [number, number];
  encoder_axis_mm: [number, number];
  output_encoder: Record<string, number>;
}

export interface Part {
  id: string;
  name: string;
  kind: "printed" | "bought" | "module" | "wire" | "fastener";
  role: Role;
  index: number;
  qty: number;
  material: string;
  mass_g: number;
  files: Record<string, string>;
  transform: number[];
  explode: [number, number, number];
  print: Record<string, unknown>;
  library_id: string;
}

export interface Sourced {
  value: number;
  unit: string;
  confidence: Confidence;
  source: string;
  rand: [number, number] | null;
}

export interface Plant {
  params: Record<string, Sourced>;
}

export interface Module {
  id: string;
  library_id: string;
  side: "front" | "rear";
  x: number;
  y: number;
  rot_deg: number;
  pins: Record<string, [number, number]>;
}

export interface Net {
  id: string;
  pins: string[];
  wire_mm: number;
  current_a: number;
  kind: "power" | "phase" | "signal" | "ground";
}

export interface Wire {
  id: string;
  net: string;
  side: "front" | "rear";
  path: [number, number][];
  a: string;
  b: string;
  cut_mm: number;
  r_mohm: number;
  rise_k: number;
}

export interface Electronics {
  modules: Module[];
  nets: Net[];
  wires: Wire[];
  pin_map: Record<string, string>;
  drc: Record<string, unknown>;
}

export interface Check {
  id: string;
  domain: "mechanical" | "electrical" | "thermal" | "control" | "learning" | "print" | "cost" | "model";
  title: string;
  value: number | null;
  limit: number | null;
  unit: string;
  sense: "max" | "min" | "info";
  status: Status;
  margin: number | null;
  method: string;
  confidence: Confidence;
  entities: string[];
  evidence: string;
}

export interface Entity {
  id: string;
  title: string;
  domain: string;
  value: unknown;
  unit: string;
  note: string;
  confidence: Confidence | null;
  source: string;
  depends_on: string[];
}

export interface Anchor {
  point: [number, number, number] | null;
  plot: [number, number] | null;
}

export interface Message {
  author: "engineer" | "knuckle";
  ts: string;
  text: string;
  kind: "comment" | "explain" | "study" | "proposal" | "flag";
  ref: string;
}

export interface Thread {
  id: string;
  entity: string;
  anchor: Anchor;
  variant: string;
  status: "open" | "working" | "answered" | "resolved";
  messages: Message[];
}

export interface StageRecord {
  name: string;
  key: string;
  seconds: number;
  cached: boolean;
  ok: boolean;
  error: string;
}

export interface Ask {
  key: string;
  label: string;
  unit: string;
  sense: "max" | "min";
  wanted: number;
  check: string;
}

export interface Manifest {
  design: string;
  variant: string;
  parent: string;
  title: string;
  created: string;
  intent: DesignIntent;
  metrics: Record<string, number>;
  checks: Check[];
  entities: Entity[];
  stages: StageRecord[];
  files: Record<string, string>;
  kind: "joint" | "robot";
  asks: Ask[];
}

/** Every requirement field, in the order the schema lists them. */
export const REQUIREMENT_KEYS = ["torque_peak_nm", "torque_peak_s", "torque_cont_nm", "speed_min_rad_s", "bus_v", "od_max_mm", "length_max_mm", "mass_max_g", "backlash_max_deg", "bom_max_gbp", "ambient_c", "arm_length_m", "payload_kg", "can_bus", "output_encoder"] as const;

/** Order of the plant parameters in the Rust core's C interface. */
export const PLANT_KEYS = ["v_bus", "i_peak", "i_cont", "R", "L", "Kt", "pole_pairs", "J_rotor", "b_rotor", "tc_rotor", "alpha_cu", "ratio", "eta", "tc_out", "ts_out", "vs_stribeck", "b_out", "backlash", "k_out", "c_out", "J_out", "arm_m", "arm_l", "arm_J", "payload_m", "g", "C_w", "R_wh", "C_h", "R_ha", "T_amb", "T_w_max", "T_h_max", "enc_motor_bits", "enc_out_bits", "enc_delay", "dt_ctrl"] as const;
