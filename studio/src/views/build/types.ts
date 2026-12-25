/** Shapes of bom.json, print.json and guide.json, as the bom, print and guide stages write them. Newer fields are optional: older builds do not have them. */
export interface BomLine {
  id: string; category: string; item: string; library_id: string; qty: number; spare_qty: number; buy_qty: number; unit: string; unit_price_gbp: number | null;
  line_gbp: number | null; needed_gbp: number | null; price_missing: boolean; supplier: string; url: string; stock_note: string; confidence: string; used_in: string[]; note: string; risk?: number;
}
export interface Bom {
  lines: BomLine[]; filament: { material: string; name: string; grams: number; spare_g: number; buy_g: number; price_gbp_kg: number; line_gbp: number; source: string; note: string }[];
  totals: { parts_needed_gbp: number; parts_with_spares_gbp: number; filament_gbp: number; total_gbp: number; filament_g: number; lines: number; lines_without_price: number; unpriced: string[]; note: string; shipping_note?: string };
  measure_on_arrival: { item: string; library_id: string; what: string }[]; stock_caveats: { item: string; library_id: string; note: string; risk: number }[]; issues: string[]; assumptions: Record<string, string>;
  /** what to keep in a drawer because it wears or burns; not in the total */
  spares_for_repair?: { lines: { library_id: string; item: string; qty: number; unit_price_gbp: number | null; line_gbp: number | null; why: string }[]; total_gbp?: number; note?: string };
  not_bought?: unknown[];
}
export interface PlatePart { part: string; label: string; grams_estimate: number; orientation: string; notes: string[]; settings: Record<string, unknown>; bbox_mm: number[] }
export interface Plate {
  index: number; name: string; material: string; seconds: number; time_text: string; grams: number; bed_type: string; bed_temp_c: number; nozzle_temp_c: number; layer_height_mm: number; infill_pattern: string;
  file: string; project: string; thumbnail: string; validated: boolean; slicer_warning: string; parts: PlatePart[];
}
export interface PrintFile {
  printer: string; slicer: string; bed_type: string; nozzle_mm: number; first: string; plates: Plate[];
  coupon: { plate: number; how: string; tests: { id: string; feature: string; sizes_mm: unknown; look_for: string; use: string; sets: string }[] };
  totals: { plates: number; seconds: number; time_text: string; grams_by_material: Record<string, number> }; warnings: string[];
  spares?: { plates: number[]; time_text: string; grams_by_material: Record<string, number>; note: string };
}
export interface GuideStep {
  id: string; n: number; phase: string; workspace: string; title: string; instructions: string[]; installs: string[]; parts_shown: string[]; wires_shown: string[];
  parts_highlighted: string[]; wires_highlighted: string[]; explode: { azimuth_deg: number; elevation_deg: number; target_mm: [number, number, number]; distance_mm: number; explode_amount: number };
  tools: string[]; fasteners: { id: string; name: string; qty: number; library_id: string }[]; minutes: number; check: string; warnings: string[]; measure: string[]; needs: string[];
}
export interface Guide { title: string; notice?: string; steps: GuideStep[]; bench_tests: { id: string; title: string; verifies: string[]; tools: string[]; how: string[]; expected: string; pass_if: string; minutes: number }[]; tools: string[]; minutes_total: number; phases: string[]; issues: string[]; solder_rule: string }
