/** Shapes of the files the gearbox view reads: pareto.json (size stage), stress.json (stress stage), mechanics.json (mechanics stage). */
export interface Candidate {
  id: string; family: "planetary" | "cycloidal"; motor: string; driver: string; reducer_type: string; ratio: number;
  reducer: Record<string, number>; material_gears: string; material_housing: string; material_carrier: string;
  metrics: Record<string, number>; limits: Record<string, string>; violations: Record<string, number>;
  score: number; margin: number; terms: Record<string, number>;
}
export interface Death { family: string; requirement: string; reason: string; count: number; share: number; fails_alone: number; closest_shortfall: number | null }
export interface ParetoFile {
  feasible: boolean; best: string; candidates: Candidate[]; pareto: string[]; top: string[]; deaths: Death[];
  stats: { space: number; variants_valid: number; variants_total: number; rows_exact: number; seconds: number; pareto_total: number; [k: string]: number };
  weights: Record<string, number>; infeasible: { requirement?: string; note?: string; [k: string]: unknown } | null;
  space: { motors: string[]; reducer_types: string[]; materials: string[]; excluded_motors: Record<string, string>; note: string };
}
export interface StressLegend { file: string; quantity: string; unit: string; min: number; max: number; colormap?: string }
export interface StressFile {
  legends: Record<string, StressLegend>;
  parts: Record<string, Record<string, unknown>>;
  loads?: Record<string, number>; required_safety_factors?: Record<string, number>;
  thermal?: Record<string, unknown>;
}
export interface MechFile {
  mass_total_g?: number; backlash_deg?: number | null; backlash?: Record<string, number>; transmission_error_arcmin?: number | null;
  interference?: { poses: number; pairs_overlapping: Record<string, number>; press_fits_mm3: Record<string, number>; below_noise: { ids: string[]; volume_mm3: number }[]; noise_mm3: number };
  min_gap_mm?: Record<string, number>; walls_mm?: Record<string, { min: number; at: unknown }>;
  tilting?: Record<string, unknown>;
  insertion?: { name: string; worst_mm3: number; between: string[]; at_mm: unknown }[];
  access?: { name: string; blocked_mm3: number; by: string }[];
  inertia?: Record<string, number | string>;
}
