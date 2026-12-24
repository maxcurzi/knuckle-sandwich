/** What the electronics view reads, and the lookups it needs again and again. Shapes follow knuckle/elec (electronics.json, placement.json, wire_sheet.json). */
import type { Electronics, Module, Net, Wire } from "../../kit";

export interface PlacedPad { pin: string; label: string; x: number; y: number; net: string | null; wire_mm?: number }
export interface PlacedModule { key: string; id: string; title: string; role: string; ref: string; side: "front" | "rear"; x: number; y: number; theta: number; body: [number, number][]; size: [number, number, number]; pads: PlacedPad[]; name: string; notes?: string[] }
export interface Placement { radius: number; screws: { x: number; y: number; r: number; hole: number }[]; modules: PlacedModule[]; through_holes: { id: string; x: number; y: number; net: string; drill: number; d: number }[] }

export interface Bend { x: number; y: number; s_mm: number; turn_deg?: number; kind?: string; face: string }
export interface Piece {
  piece: string; wire_ids: string[]; net: string; diameter_mm: number; cut_mm: number; faces: string[]; face: string; kind: string; step: number;
  from: { node: string; pin: string | null; text: string }; to: { node: string; pin: string | null; text: string }; solder_at: string[]; /** which part of the job it belongs to; older files leave it out */ phase?: string;
  path: { x: number; y: number; face: string }[]; bends: Bend[]; near_nets: string[]; notes: string[];
  check_after: { beep: [string, string][]; no_beep: [string, string][] };
}
export interface WireSheet {
  unit: string; wire: string; solder_tail_mm: number; phases: { id: string; title: string; face_up: string; text: string }[]; pieces: Piece[];
  final_continuity?: { beep: [string, string][]; no_beep_pairs_of_nets: [string, string][]; note: string };
  totals: { pieces: number; cut_mm_total: number; by_diameter_mm: Record<string, number> };
}
export interface ElectricalFile {
  bus_path?: Record<string, Record<string, Record<string, number | string>>>;
  phase_wire?: Record<string, { r_mohm: number; l_nh: number; wires: string[] }>;
  spice?: { ok: boolean; v_mean: number; v_min: number; v_max: number; ripple_pp_v: number; i_supply_mean_a: number; i_cap_rms_a: number; duty: number; f_pwm_hz: number; pulse_a: number; v_tvs_max: number };
  operating_point?: { i_bus_cont: number; i_bus_peak: number; p_cont_w: number; p_peak_w: number; i_ph_cont_rms: number; i_ph_peak_amp: number; V: number; eta_drv: number };
  driver?: { i_cont_rms_limit_a: number; i_peak_limit_a: number; v_min: number; v_max: number };
}
export interface SpiceTrace { t_ms: number[]; vd: number[] }

export const KIND_COLOR: Record<string, string> = { power: "var(--s2)", ground: "var(--ink-3)", phase: "var(--s1)", signal: "var(--s3)" };
export const KIND_WORD: Record<string, string> = { power: "Supply", ground: "Ground", phase: "Motor phase", signal: "Signal" };
/** connectors.json: what plugs in, where, and which way round */
export interface Plug { xy: [number, number]; mating?: string; keyed?: string; i_max_a?: number }
/** Signals the netlist and the firmware pin map name differently. */
export const PIN_MAP_ALIAS: Record<string, string> = { SSI_CSN: "ENC_CSN", SSI_CLK: "ENC_CLK", SSI_DO: "ENC_DO", SDA: "I2C_SDA", SCL: "I2C_SCL" };

export interface Index {
  el: Electronics;
  net: Map<string, Net>; module: Map<string, Module>; wire: Map<string, Wire>;
  /** "driver.VM" -> net id */
  netOfPin: Map<string, string>;
  wiresOfNet: Map<string, Wire[]>;
  /** net id -> module ids on it */
  modulesOfNet: Map<string, string[]>;
  netsOfModule: Map<string, string[]>;
}
export function indexOf(el: Electronics): Index {
  const net = new Map(el.nets.map((n) => [n.id, n])), module = new Map(el.modules.map((m) => [m.id, m])), wire = new Map(el.wires.map((w) => [w.id, w]));
  const netOfPin = new Map<string, string>(), wiresOfNet = new Map<string, Wire[]>(), modulesOfNet = new Map<string, string[]>(), netsOfModule = new Map<string, string[]>();
  for (const n of el.nets) {
    const mods = new Set<string>();
    for (const p of n.pins) { netOfPin.set(p, n.id); const m = `module:${p.split(".")[0]}`; mods.add(m); const a = netsOfModule.get(m) ?? []; if (!a.includes(n.id)) a.push(n.id); netsOfModule.set(m, a); }
    modulesOfNet.set(n.id, [...mods]);
  }
  for (const w of el.wires) { const a = wiresOfNet.get(w.net) ?? []; a.push(w); wiresOfNet.set(w.net, a); }
  return { el, net, module, wire, netOfPin, wiresOfNet, modulesOfNet, netsOfModule };
}

export interface Lit { net: string | null; module: string | null; wire: string | null }
/** What an id lights up: a net lights its wires and pins, a wire its net, a pin its net, a module itself. */
export function litOf(ix: Index, id: string | null | undefined): Lit {
  const none: Lit = { net: null, module: null, wire: null };
  if (!id) return none;
  if (id.startsWith("net:")) return ix.net.has(id) ? { net: id, module: null, wire: null } : none;
  if (id.startsWith("wire:")) { const w = ix.wire.get(id); return w ? { net: w.net, module: null, wire: id } : none; }
  if (id.startsWith("pin:")) { const k = id.slice(4); const n = ix.netOfPin.get(k); return { net: n ?? null, module: `module:${k.split(".")[0]}`, wire: null }; }
  if (id.startsWith("module:")) return ix.module.has(id) ? { net: null, module: id, wire: null } : none;
  return none;
}
export const moduleKey = (id: string) => id.slice(7);
/** Pin names of the module that belong to the net. */
export const pinsOnNet = (ix: Index, net: string, module: string) => (ix.net.get(net)?.pins ?? []).filter((p) => p.startsWith(`${moduleKey(module)}.`)).map((p) => p.split(".")[1]);
export const netName = (id: string) => id.slice(4);
/** What is printed beside the hole: the netlist calls it Z, the sensor board says CSN. */
export const padLabel = (p: Placement | undefined, module: string, pin: string) => p?.modules.find((x) => x.key === module)?.pads.find((q) => q.pin === pin)?.label || pin;
/** "enc.VCC" in a table: "U3 VCC", by the mark that is printed on the carrier and used in the drawings and on the bench. */
export const pinRef = (node: string, p: Placement | undefined) => { const [m, pin] = node.split("."), mod = p?.modules.find((x) => x.key === m); return !pin || !mod?.ref ? node : `${mod.ref} ${padLabel(p, m, pin)}`; };
/** "enc.VCC" as somebody at the bench reads it: "VCC on U3". Holes and junctions keep their mark. */
export const spot = (node: string, p: Placement | undefined) => { const [m, pin] = node.split("."); if (!pin) return /^H/.test(m) ? `hole ${m}` : /^T/.test(m) ? `junction ${m}` : m; return `${padLabel(p, m, pin)} on ${p?.modules.find((x) => x.key === m)?.ref ?? m}`; };
