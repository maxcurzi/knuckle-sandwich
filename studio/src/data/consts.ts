import type { JointRequirements } from "./schema";
export { PLANT_KEYS } from "./schema";
/** The fifteen things a joint is asked for, in the order they are listed. The compiler refuses a list that lacks one. */
const JOINT: Record<keyof JointRequirements, true> = { torque_peak_nm: true, torque_peak_s: true, torque_cont_nm: true, speed_min_rad_s: true, bus_v: true, od_max_mm: true, length_max_mm: true, mass_max_g: true, backlash_max_deg: true, bom_max_gbp: true, ambient_c: true, arm_length_m: true, payload_kg: true, can_bus: true, output_encoder: true };
export const REQUIREMENT_KEYS_LIST = Object.keys(JOINT) as (keyof JointRequirements)[];
export { beyond, CONFIDENCE_LABEL, isOver, sortChecks, STATUS_LABEL, STATUS_ORDER, statusText } from "./types";
