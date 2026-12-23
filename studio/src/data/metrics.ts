/** Plain names, units and "which way is better" for the headline numbers. Unknown keys still show, just without a judgement. */
import type { Check, Manifest, Requirements } from "./types";

export interface MetricInfo { label: string; unit: string; better?: "more" | "less" }
export const METRICS: Record<string, MetricInfo> = {
  torque_peak_nm: { label: "Peak torque", unit: "Nm", better: "more" },
  torque_cont_nm: { label: "Continuous torque", unit: "Nm", better: "more" },
  speed_rad_s: { label: "Speed under load", unit: "rad/s", better: "more" },
  ratio: { label: "Gear ratio", unit: ": 1" },
  od_mm: { label: "Diameter", unit: "mm", better: "less" },
  length_mm: { label: "Length", unit: "mm", better: "less" },
  mass_g: { label: "Mass", unit: "g", better: "less" },
  backlash_deg: { label: "Play at the output", unit: "deg", better: "less" },
  bom_gbp: { label: "Parts cost", unit: "GBP", better: "less" },
  efficiency: { label: "Gearbox efficiency", unit: "", better: "more" },
  winding_c: { label: "Winding temperature", unit: "C", better: "less" },
  tw_max_c: { label: "Hottest winding", unit: "C", better: "less" },
  print_h: { label: "Printing time", unit: "h", better: "less" },
  print_g: { label: "Plastic used", unit: "g", better: "less" },
  phase_margin_deg: { label: "Phase margin", unit: "deg", better: "more" },
  pm_deg: { label: "Phase margin", unit: "deg", better: "more" },
  track_rms_mrad: { label: "Tracking error", unit: "mrad", better: "less" },
  swingup_success: { label: "Swing-up success", unit: "", better: "more" },
  checks_failed: { label: "Failing checks", unit: "", better: "less" },
  checks_fail: { label: "Failing checks", unit: "", better: "less" },
  checks_unknown: { label: "Checks without an answer", unit: "", better: "less" },
};
const SUFFIX: [RegExp, string][] = [[/_nm$/, "Nm"], [/_mm$/, "mm"], [/_deg$/, "deg"], [/_gbp$/, "GBP"], [/_g$/, "g"], [/_c$/, "C"], [/_h$/, "h"], [/_rad_s$/, "rad/s"], [/_mpa$/, "MPa"], [/_s$/, "s"], [/_hz$/, "Hz"], [/_a$/, "A"], [/_w$/, "W"], [/_kb$/, "kB"], [/_pct$/, "%"]];
export function metricInfo(key: string): MetricInfo {
  const known = METRICS[key];
  if (known) return known;
  const hit = SUFFIX.find(([r]) => r.test(key));
  const base = (hit ? key.replace(hit[0], "") : key).replace(/_/g, " ");
  return { label: base.charAt(0).toUpperCase() + base.slice(1), unit: hit?.[1] ?? "" };
}

interface ReqRow { key: keyof Requirements; label: string; unit: string; sense: "max" | "min"; metric: string[] }
const ROWS: ReqRow[] = [
  { key: "torque_peak_nm", label: "Peak torque", unit: "Nm", sense: "min", metric: ["torque_peak_nm"] },
  { key: "torque_cont_nm", label: "Continuous torque", unit: "Nm", sense: "min", metric: ["torque_cont_nm"] },
  { key: "speed_min_rad_s", label: "Speed under load", unit: "rad/s", sense: "min", metric: ["speed_rad_s", "speed_min_rad_s", "speed_max_rad_s"] },
  { key: "backlash_max_deg", label: "Play at the output", unit: "deg", sense: "max", metric: ["backlash_deg"] },
  { key: "od_max_mm", label: "Diameter", unit: "mm", sense: "max", metric: ["od_mm"] },
  { key: "length_max_mm", label: "Length", unit: "mm", sense: "max", metric: ["length_mm"] },
  { key: "mass_max_g", label: "Mass", unit: "g", sense: "max", metric: ["mass_g"] },
  { key: "bom_max_gbp", label: "Parts cost", unit: "GBP", sense: "max", metric: ["bom_gbp"] },
];
export interface Achieved { key: string; id: string; label: string; unit: string; sense: "max" | "min"; wanted: number; got: number | null; margin: number | null; status: Check["status"]; check?: Check }
/** Requirement against result. The check that names the requirement wins; a bare metric is the fallback; otherwise it says it does not know. */
export function achieved(m: Manifest): Achieved[] {
  return ROWS.map((r) => {
    const id = `req:${r.key}`, wanted = m.intent.requirements[r.key] as number;
    // stages add checks in build order, so the last match is the most refined answer
    const c = m.checks.findLast((c) => c.entities.includes(id) && c.value != null && c.limit != null && c.limit === wanted && c.sense === r.sense);
    const got = c?.value ?? r.metric.map((k) => m.metrics[k]).find((v) => v != null) ?? null;
    const margin = got == null || !wanted ? null : r.sense === "max" ? (wanted - got) / wanted : (got - wanted) / wanted;
    return { key: r.key, id, label: r.label, unit: r.unit, sense: r.sense, wanted, got, margin, check: c,
      status: c?.status ?? (got == null || wanted == null ? "unknown" : (r.sense === "max" ? got <= wanted : got >= wanted) ? "pass" : "fail") };
  });
}

/** The pipeline's own summary of the release: true, but it repeats what the other checks say. */
const GATE = "check:pack.release";
const housekeeping = (c: Check) => /^check:(pack|build)\./.test(c.id);
export interface Release { ok: boolean; fails: Check[]; unknowns: Check[]; warns: Check[]; broken: { name: string; error: string }[]; total: number }
export function release(m: Manifest): Release {
  const all = m.checks.filter((c) => c.id !== GATE);
  const by = (s: Check["status"]) => all.filter((c) => c.status === s).sort((a, b) => Number(housekeeping(a)) - Number(housekeeping(b)) || (a.margin ?? 0) - (b.margin ?? 0));
  const fails = by("fail"), unknowns = by("unknown");
  const broken = m.stages.filter((s) => !s.ok).map((s) => ({ name: s.name, error: s.error }));
  // never greener than the pipeline: release_ok must be 1 AND nothing may be failing here
  return { ok: m.metrics.release_ok === 1 && !fails.length && !broken.length, fails, unknowns, warns: by("warn"), broken, total: all.length };
}
