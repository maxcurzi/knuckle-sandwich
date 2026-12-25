/** The files that robots/dentist/studio.py writes next to the manifest, and the hooks that read them. */
import { useMemo } from "react";
import { useArtifact } from "../store";
import { robotModel, type RobotData, type Way } from "./model";

/** robot.json with the calculations on top. `R` is null until the file is there. */
export function useRobot() {
  const { data, error } = useArtifact<RobotData>("robot.json");
  const model = useMemo(() => (data ? robotModel(data) : null), [data]);
  return { D: data ?? null, R: model, error };
}

/** pulls-<grass>.json: one simulated weed pull for every soil, slope and bump on offer. Nothing between them is guessed. */
export interface Pulls {
  grass: "wet" | "slippery" | "dry"; grip: number; steps: number; spindle_limit: number;
  /** what the whole numbers in `line` were multiplied with */
  scale: Record<LineKey, number>;
  soil: number[]; slope: [number, Way][]; bump: number[]; runs: Pull[];
}
export type LineKey = "depth" | "pull" | "twist" | "foot_hold" | "yaw" | "tilt" | "foot_load" | "spindle" | "w0" | "w1" | "w2" | "w3" | "t";
export interface Pull {
  /** kPa, degrees, which way the nose points, mm that the ground under the foot stands higher than under the wheels */
  soil: number; slope: number; way: Way; bump: number;
  /** holds, or how it went wrong: tips, turns, stalls, slides … with the depth in mm where it did */
  outcome: string; fails_at_mm: number | null;
  /** the worst of the whole pull; null when the robot tipped before the screw turned */
  yaw_deg: number | null; tilt_deg: number | null; slide_mm: number | null; push_n: number | null; pull_n: number | null; foot_load_n: number | null; edge_kpa: number | null;
  servo_nm: number | null; twist_nm: number | null; hold_over_twist: number | null; depth_mm: number | null; wheels_off: number | null;
  /** `steps` samples along the pull, whole numbers: divide by `scale`; t is in tenths of a second */
  line: Record<LineKey, number[]>;
}

/** lawn.json: simulated outings of two hours, on several lawns and in several conditions */
export interface Outing {
  pulled: number; tried: number; pulls: number; first_try: number; after_retry: number; seen_m2: number; battery_wh: number; metres: number; fell_on_lawn: number; /** still on the grass at the end; null: nobody counted */ left_lying: number | null; too_firm: number;
  docked: boolean; minutes: Record<string, number>;
}
export interface Lawn {
  scenarios: { name: string; runs: Outing[]; soil_kpa: number; soil_spread: number; holds_up_to_kpa: number }[];
  handover: Record<string, { loads: number; weeds: number; lost: number; /** loads after which the bin was emptied: one that has lost a weed ends there */ emptied: number; loads_with_one_left_inside: number; most_left_inside: number }>;
}
/** replay.json: one of those outings, second by second. Centimetres and degrees; states are indices into `states`. */
export interface Replay {
  about: string; seed: number; crown_error_mm: number; sample_s: number; states: string[];
  x: number[]; y: number[]; heading: number[]; state: number[];
  /** every ten seconds */
  battery_pct: number[]; bin_ml: number[];
  /** second at which it came out (null: still there); every try as [second, 1 if the root came out] */
  weeds: { x: number; y: number; pulled: number | null; tries: [number, 0 | 1][] }[];
  /** seconds at which it dug where no weed stood */
  needless: number[];
  lawn: { outline: [number, number][]; bed: [number, number][]; trunk: [number, number, number]; canopy_radius: number; dock: [number, number, number]; drop: [number, number, number]; objects: [number, number, ...number[]][];
    /** the corners of the mat, where the weeds lie on it at the end, and where one still lies on the grass */
    mat: [number, number][]; heaps: [number, number][]; lying: [number, number][] };
}
/** plates.json: what lies on the printer's bed, seen from above, with the slicer's numbers */
export interface Plates {
  bed: [number, number]; no_print: [number, number];
  plates: { file: string; filament: string; hours: number; grams: number; support_g: number; tall: number; edge_mm: number; parts: { name: string; tall: number; rings: number[][] }[] }[];
}
export interface Shopping {
  rows: { part: string; qty: number; each_gbp: number; gbp: number; stock: string; read: string; url: string; vat?: string; cheaper: string; cheaper_gbp: number; cheaper_url?: string; cheaper_loses: string }[];
  total_gbp: number; cheaper_total_gbp: number; not_priced: string[];
}
