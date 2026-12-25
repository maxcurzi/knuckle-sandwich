// Generated from knuckle/schema.py by studio/scripts/gen_types.py. Do not edit by hand.

export type Confidence = "datasheet" | "measured" | "vendor" | "calculated" | "estimate" | "unknown";
export type Status = "pass" | "warn" | "fail" | "unknown";
export type Domain = "mechanical" | "electrical" | "thermal" | "fluid" | "electromagnetic" | "optical" | "acoustic" | "chemical" | "control" | "learning" | "software" | "safety" | "print" | "making" | "cost" | "model";
export type Role = "fixed" | "motor" | "planet" | "disc" | "output" | "encoder_gear";

export interface Ask {
  key: string;
  label: string;
  unit: string;
  sense: "max" | "min" | "is";
  wanted: number;
  check: string;
  note: string;
  assumed: boolean;
}

export interface Requirements {
}

export interface JointRequirements {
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
  recipe: string;
  asks: Ask[];
  requirements: Requirements;
  params: Record<string, unknown>;
  locks: Lock[];
  program: Record<string, string>;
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

export interface Motion {
  driver: string;
  kind: "turn" | "slide";
  axis: [number, number, number];
  origin: [number, number, number];
  ratio: number;
  curve: [number, number][];
  carried_by: string;
}

export interface Part {
  id: string;
  name: string;
  kind: "printed" | "cut" | "made" | "bought" | "module" | "wire" | "fastener";
  role: Role;
  index: number;
  qty: number;
  material: string;
  mass_g: number;
  files: Record<string, string>;
  places: number[][];
  transform: number[];
  explode: [number, number, number];
  print: Record<string, unknown>;
  library_id: string;
  group: string;
  colour: string;
  motion: Motion | null;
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
  domain: Domain;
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
  group: string;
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
  group: string;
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

export interface GroupFact {
  entity: string;
  label: string;
}

export interface Group {
  key: string;
  title: string;
  word: string;
  does: string;
  facts: GroupFact[];
}

export interface Link {
  id: string;
  a: string;
  b: string;
  carries: "force" | "motion" | "power" | "signal" | "heat" | "fluid" | "air" | "light" | "sound" | "radio" | "material" | "data";
  label: string;
  entity: string;
}

export interface Block {
  id: string;
  title: string;
  group: string;
  does: string;
  entities: string[];
}

export interface Driver {
  key: string;
  title: string;
  turns: number;
  rpm: number;
}

export interface Series {
  name: string;
  y: (number | null)[];
  quiet: boolean;
}

export interface Chart {
  id: string;
  title: string;
  kind: "line" | "scatter" | "bars";
  x_label: string;
  x_unit: string;
  x: (number | string)[];
  x_log: boolean;
  y_label: string;
  y_unit: string;
  y_log: boolean;
  series: Series[];
  marks: Record<string, unknown>[];
  group: string;
  how: string;
  entities: string[];
}

export interface ToolRun {
  id: string;
  tool: string;
  engine: string;
  title: string;
  seconds: number;
  cached: boolean;
  inputs: Record<string, unknown>;
  outputs: Record<string, unknown>;
  warnings: string[];
  files: Record<string, string>;
  entities: string[];
}

export interface Attempt {
  n: number;
  ts: string;
  what: string;
  program: string;
  params: Record<string, unknown>;
  fails: string[];
  limits: Record<string, number>;
  at_least: string[];
  asks: Record<string, number>;
  by: "agent" | "search" | "engineer";
  score: number | null;
  variants_tried: number;
  seconds: number;
  kept: boolean;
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
  kind: "open" | "joint" | "robot";
  asks: Ask[];
  groups: Group[];
  blocks: Block[];
  links: Link[];
  drivers: Driver[];
  parts: Part[];
  box_mm: number[][];
}

/** Every requirement field, in the order the schema lists them. */
export const REQUIREMENT_KEYS = [] as const;

/** Order of the plant parameters in the Rust core's C interface. */
export const PLANT_KEYS = ["v_bus", "i_peak", "i_cont", "R", "L", "Kt", "pole_pairs", "J_rotor", "b_rotor", "tc_rotor", "alpha_cu", "ratio", "eta", "tc_out", "ts_out", "vs_stribeck", "b_out", "backlash", "k_out", "c_out", "J_out", "arm_m", "arm_l", "arm_J", "payload_m", "g", "C_w", "R_wh", "C_h", "R_ha", "T_amb", "T_w_max", "T_h_max", "enc_motor_bits", "enc_out_bits", "enc_delay", "dt_ctrl"] as const;
