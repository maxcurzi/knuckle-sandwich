/** Plain names, units and "which way is better" for the headline numbers. Unknown keys still show, just without a judgement. */
import { KIND } from "./layers";
import { isOver, type Check, type Manifest, type Requirements } from "./types";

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
  parts: { label: "Parts in all", unit: "" },
};
const SUFFIX: [RegExp, string][] = [[/_nm$/, "Nm"], [/_mm$/, "mm"], [/_deg$/, "deg"], [/_gbp$/, "GBP"], [/_g$/, "g"], [/_c$/, "C"], [/_h$/, "h"], [/_rad_s$/, "rad/s"], [/_mpa$/, "MPa"], [/_s$/, "s"], [/_hz$/, "Hz"], [/_a$/, "A"], [/_w$/, "W"], [/_kb$/, "kB"], [/_pct$/, "%"]];
/** An open design brings the title and the unit of its numbers with it; which way is better is told by the check on it, if there is one. */
export function metricInfo(key: string, m: Manifest | undefined = KIND.design): MetricInfo {
  const c = m?.checks.find((x) => x.id === key), e = m?.entities.find((x) => x.id === `num:${key}`);
  if (c || e) return { label: c?.title ?? e!.title, unit: c?.unit ?? e!.unit, better: METRICS[key]?.better ?? (c && c.sense !== "info" ? (c.sense === "min" ? "more" : "less") : undefined) };
  const known = METRICS[key];
  if (known) return known;
  const hit = SUFFIX.find(([r]) => r.test(key));
  const base = (hit ? key.replace(hit[0], "") : key).replace(/_/g, " ");
  return { label: base.charAt(0).toUpperCase() + base.slice(1), unit: hit?.[1] ?? "" };
}

const nice = (k: string) => { const s = k.replace(/[._]/g, " "); return s.charAt(0).toUpperCase() + s.slice(1); };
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
export interface Achieved { key: string; id: string; label: string; unit: string; sense: "max" | "min"; wanted: number; got: number | null; margin: number | null; status: Check["status"]; check?: Check; /** the agent filled this in, the brief did not say it */ assumed?: boolean; note?: string }
type Asked = Manifest["asks"][number];
/** The check that answers an ask. The program names it with `answers`; the manifest shows it by a metric of the check's name, the ask's limit and its sense. */
function answerTo(m: Manifest, a: Asked): Check | undefined {
  const about = m.checks.filter((c) => c.id === a.check || c.entities.includes(`req:${a.key}`)), same = (c: Check) => c.limit === a.wanted && c.sense === a.sense;
  return about.find((c) => c.id === a.check) ?? about.find((c) => same(c) && c.id in m.metrics) ?? about.find((c) => same(c) && c.unit === a.unit) ?? about.find((c) => c.id === `check:asked.${a.key}`);
}
/** What the brief states as a fact: the design has to live with it, so there is nothing to compare. */
export const given = (m: Manifest): Asked[] => m.asks.filter((a) => a.sense === "is");
/** Requirement against result. The check that names the requirement wins; a bare metric is the fallback; otherwise it says it does not know. */
export function achieved(m: Manifest): Achieved[] {
  // a design that is not a joint names what was asked for, and its checks say which of it they answer
  if (m.asks.length || m.kind === "open") return m.asks.filter((a) => a.sense !== "is").map((a) => {
    const c = answerTo(m, a), got = c?.value ?? null, sense = a.sense as "max" | "min";
    return { key: a.key, id: `req:${a.key}`, label: a.label || nice(a.key), unit: a.unit, sense, wanted: a.wanted, got, check: c, margin: got == null || !a.wanted ? null : (sense === "max" ? a.wanted - got : got - a.wanted) / Math.abs(a.wanted), status: c?.status ?? "unknown", assumed: a.assumed, note: a.note };
  });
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

/** The number for a requirement that every page shows. Several steps work out the same thing, each with more detail; the last one counts, and `others` names the rest. */
export function headline(m: Manifest, key: keyof Requirements): number | null { return achieved(m).find((a) => a.key === key)?.got ?? null; }
/** The same question answered by other steps: same requirement, same limit, another number. */
export function others(m: Manifest, c: Check): Check[] {
  const req = c.entities.find((e) => e.startsWith("req:"));
  return !req || c.limit == null ? [] : m.checks.filter((x) => x.id !== c.id && x.entities.includes(req) && x.limit === c.limit && x.sense === c.sense && x.unit === c.unit && x.value != null);
}
/** Metric names whose number is the answer to a requirement: they are read through `headline`, so no two pages can disagree. */
const SAME: Partial<Record<string, keyof Requirements>> = Object.fromEntries(ROWS.flatMap((r) => r.metric.map((k) => [k, r.key])));
export const metricValue = (m: Manifest, key: string): number | null => (SAME[key] && m.kind !== "open" ? headline(m, SAME[key]!) : null) ?? m.metrics[key] ?? null;

/** The pipeline's own summary of the release: true, but it repeats what the other checks say. So it is never counted. */
const GATE = "check:pack.release";
export const gateOf = (m: Manifest) => m.checks.find((c) => c.id === GATE);
export const counted = (m: Manifest) => m.checks.filter((c) => c.id !== GATE);
const housekeeping = (c: Check) => /^check:(pack|build)\./.test(c.id);
export interface Release { ok: boolean; fails: Check[]; unknowns: Check[]; /** warnings past their own limit, worst first */ over: Check[]; /** all other warnings */ warns: Check[]; broken: { name: string; error: string }[]; /** passes only: a warning is not a pass */ passed: number; total: number }
export function release(m: Manifest): Release {
  const all = counted(m);
  const by = (s: Check["status"]) => all.filter((c) => c.status === s).sort((a, b) => Number(housekeeping(a)) - Number(housekeeping(b)) || (a.margin ?? 0) - (b.margin ?? 0));
  const fails = by("fail"), unknowns = by("unknown"), warns = by("warn");
  const broken = m.stages.filter((s) => !s.ok).map((s) => ({ name: s.name, error: s.error }));
  // never greener than the pipeline: release_ok must be 1 AND nothing may be failing here
  return { ok: m.metrics.release_ok === 1 && !fails.length && !broken.length, fails, unknowns, over: warns.filter(isOver), warns: warns.filter((c) => !isOver(c)), broken, passed: by("pass").length, total: all.length };
}
/** The words a name is known by: "Sag of the guide rods" and "Guide rod, 8 mm" share "guide" and "rod". */
const words = (s: string) => new Set(s.toLowerCase().split(/[^a-z]+/).filter((w) => w.length > 2 && !SMALL.has(w)).map((w) => w.replace(/s$/, "")));
const SMALL = new Set(["the", "and", "for", "with", "from", "part", "check", "under", "over"]);
/** The part a check is about when it names none: the one of its group whose name says the same, otherwise the heaviest one that is drawn. */
function about(m: Manifest, c: Check): string | undefined {
  if (!c.group) return undefined;
  const say = words(`${c.title} ${c.id.slice(6)}`), like = (p: Manifest["parts"][number]) => [...words(`${p.name} ${p.id.slice(5)}`)].filter((w) => say.has(w)).length;
  return m.parts.filter((p) => p.group === c.group).sort((a, b) => like(b) - like(a) || Number(!!b.files.glb) - Number(!!a.files.glb) || b.mass_g * b.qty - a.mass_g * a.qty)[0]?.id;
}
/** Failing checks by the part each one is about: the first part it names. A check of an open design that names none stands at the part of its group it speaks of.
 *  Checks that are about no part at all are left out. */
export function troubled(m: Manifest): Map<string, Check[]> {
  const out = new Map<string, Check[]>();
  for (const c of release(m).fails) {
    const part = c.entities.find((e) => /^(part|module):/.test(e)) ?? about(m, c);
    if (part) out.set(part, [...(out.get(part) ?? []), c]);
  }
  return out;
}
