/** stress.json, as the stress stage writes it. The fuse is there when the design has a part that is meant to break. */
export interface StressLegend { file: string; quantity: string; unit: string; min: number; max: number; colormap?: string; allowable_xy?: number; allowable_z?: number; note?: string }
export interface Break { part: string; what: string; breaks_at_nm: number; method: string }
export interface StressFile {
  legends: Record<string, StressLegend>;
  parts: Record<string, Record<string, unknown>>;
  loads?: Record<string, number>; required_safety_factors?: Record<string, number>;
  fuse?: { part: string; breaks_at_nm: number; range_nm?: [number, number]; torque_peak_nm?: number; torque_required_nm?: number; order?: Break[]; basis?: string };
}
