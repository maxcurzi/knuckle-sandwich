/** learn.json, as far as this view reads it. Written by knuckle/recipes/joint/stages/learn.py. */
export interface Marks { success: number; failures: number; rms_median: number; rms_p95: number; rms_worst: number; peak_worst: number; settle_median_s: number | null; settle_worst_s: number | null; rms_iq: number; max_iq: number; current_jerk: number; hottest_winding_c: number }
export interface Hard { success: boolean; rms_err: number; gravity_nm: number; friction_nm: number; play_deg: number; load_loss: number }
/** the tracking exam split by what the episode asked for */
export interface Kind { kind: string; episodes: number; policy_success: number; classic_success: number; policy_rms_median: number; classic_rms_median: number; policy_rms_p95: number; classic_rms_p95: number; policy_peak_worst: number; classic_peak_worst: number; policy_better: number }
/** an episode in which the network did badly next to the classic */
export interface Worse { policy_rms: number; classic_rms: number; policy_peak: number; classic_peak: number; policy_ok: boolean; classic_ok: boolean; one_move: boolean; move_rad: number; push_nm: number; gravity_nm: number; friction_nm: number; play_deg: number }
/** hard pushes on a heavily loaded arm */
export interface Shove { episodes: number; policy_success: number; classic_success: number; policy_peak_worst: number; classic_peak_worst: number; policy_peak_median: number; classic_peak_median: number }
export interface Trace { joint: string; payload_kg: number; friction_nm: number; play_deg: number; t: number[]; ref: number[]; push_nm?: number[]; runs: Record<"policy" | "classic", { q: number[]; iq: number[]; w: number[]; goal?: number }> }
export interface TaskReport {
  title: string; rate_hz: number; current_limit_a: number; payload_kg: [number, number];
  training: { seconds: number; samples: number; steps_per_s: number; physics_steps_per_s: number; to_95: { seconds: number; samples: number } | null; envs: number; threads: number };
  curve: { iter: number; samples: number; seconds: number; success: number; rms_median: number; reward: number }[];
  exam: { exam_episodes: number; policy: Marks; classic: Marks; head_to_head: { only_policy: number; only_classic: number; neither: number; policy_more_accurate: number }; by_kind?: Kind[]; worse_for_policy?: Worse[]; shove?: Shove };
  hardest_for_policy: Hard[]; hardest_for_classic: Hard[]; by_friction: { friction_nm: [number, number]; episodes: number; policy_success: number; classic_success: number; policy_rms: number; classic_rms: number }[];
  classic_gains_raw: number[]; classic_tuning_s: number; traces: Trace[];
}
export interface LearnFile { tasks: Partial<Record<"swingup" | "track", TaskReport>>; method: { training: string; exam: string; never_seen: string; seen_by_the_policy: Record<string, string>; classical: Record<string, string> }; browser?: Record<string, number | string> | null }
