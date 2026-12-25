/** Three real numbers per layer: for its poster, its page head and its empty state. Whatever the pipeline did not say is simply left out. */
import { money, num, unitText } from "./format";
import { layersOf, type LayerId } from "./layers";
import { headline } from "./metrics";
import type { DesignPoint, Manifest } from "./types";

export interface Fact { v: string; unit: string; label: string; id?: string }
export function layerFacts(layer: LayerId, m: Manifest | undefined, size?: DesignPoint): Fact[] {
  if (!m) return [];
  const M = m.metrics, R = m.intent.requirements, out: Fact[] = [], ids = new Set(m.entities.map((e) => e.id));
  const add = (x: number | null | undefined, unit: string, label: string, id?: string) => { if (x != null && Number.isFinite(x)) out.push({ v: unit === "GBP" ? money(x) : num(x), unit: unit === "GBP" ? "" : unitText(unit), label, id: id && ids.has(id) ? id : undefined }); };
  const count = (r: RegExp) => { const n = m.entities.filter((e) => r.test(e.id)).length; return n || null; };
  if (layer === "load") { add(R.payload_kg * 1000, "g", `on a ${num(R.arm_length_m * 1000)} mm arm`, "req:payload_kg"); add(headline(m, "speed_min_rad_s"), "rad/s", "under load"); add(R.torque_peak_nm, "Nm", "wanted at the peak", "req:torque_peak_nm"); }
  if (layer === "output") { add(headline(m, "torque_peak_nm"), "Nm", "at the peak"); add(headline(m, "torque_cont_nm"), "Nm", "for ever"); add(m.checks.filter((c) => layersOf(c)[0] === layer || c.id.startsWith("check:stress")).length || null, "", "strength checks"); }
  if (layer === "reducer") { add(size?.ratio ?? M.ratio, ": 1", size?.reducer_type ?? "gear ratio", "param:reducer.ratio"); if (size?.reducer.zs) out.push({ v: [size.reducer.zs, size.reducer.zp, size.reducer.zr].map(num).join(", "), unit: "", label: "sun, planet and ring teeth" }); add(headline(m, "backlash_max_deg"), "deg", "of play when new"); }
  if (layer === "motor") { add(size?.i_cont_a, "A", "for ever"); add(size?.i_peak_a, "A", "at the peak"); add(M.pm_deg ?? M.phase_margin_deg, "deg", "phase margin, worst joint"); add(M.tw_max_c ?? M.winding_c, "C", "hottest winding"); }
  if (layer === "board") { add(count(/^wire:/), "", "wires, cut and pressed in"); add(count(/^module:/), "", "boards and parts"); add(R.bus_v, "V", "supply", "req:bus_v"); }
  if (layer === "bay") { add(M.swingup_success, "%", "of swing-ups land"); add(M.track_rms_mrad, "mrad", "tracking error"); add(count(/^block:/), "", "blocks of firmware and models"); }
  if (layer === "cap") { add(M.print_h, "h", "on the printer"); add(headline(m, "bom_max_gbp"), "GBP", "of parts and filament"); add(M.print_g, "g", "of plastic"); }
  return out.slice(0, 3);
}
/** True for every design so far, and said on every screen. */
export const NOT_REAL_YET = "Worked out, not measured. Nothing has run on real hardware yet.";
