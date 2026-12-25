/** What the pages of an open design share: its files with types, and which of its things belong to the subsystem on screen. */
import { useMemo } from "react";
import { entityIndex, useArtifact, useDesign, useGroup, type Chart, type Check, type GroupHere, type Manifest, type ToolRun } from "../../kit";

/** numbers.json: what the quick part of the program wrote down. A choice has `options`, a number has a range. */
export interface Param { value: number | string; start?: number | string; unit: string; lo?: number | null; hi?: number | null; step?: number | null; options?: (number | string)[]; title: string; note: string; group: string; confidence?: string; source?: string }
export interface Numbers { params: Record<string, Param>; quick_ms?: number }
/** knock_on.json: per result, how many per cent it moves when a number moves by one per cent. A choice only says that it moves something. */
export interface KnockOn { moves: Record<string, Record<string, number>>; skipped: string[] }

export const useNumbers = () => useArtifact<Numbers>("numbers.json").data;
export const useMoves = () => useArtifact<KnockOn>("knock_on.json").data;
export const useRuns = () => useArtifact<ToolRun[]>("runs.json");
export const useCharts = () => useArtifact<Chart[]>("charts.json");

export interface Here { manifest: Manifest | undefined; group: GroupHere | null; /** key of the subsystem on screen; "" on Build and for a design without subsystems */ key: string; /** filed under the subsystem on screen */ mine: (x: { group?: string }) => boolean; /** the design has subsystems, and this thing belongs to none of them */ loose: (x: { group?: string }) => boolean; checks: Check[] }
/** The subsystem on screen and what is filed under it. */
export function useHere(): Here {
  const { manifest } = useDesign(), group = useGroup(), key = group?.key ?? "";
  return useMemo(() => ({ manifest, group, key, mine: (x) => (x.group ?? "") === key, loose: (x) => !!key && !x.group, checks: group?.checks ?? (manifest?.checks ?? []).filter((c) => !c.group) }), [manifest, group, key]);
}

/** Everything a check speaks about: itself, the numbers and parts it names, its subsystem. */
export const touched = (c: Check): Set<string> => new Set([c.id, ...c.entities, ...(c.group ? [`group:${c.group}`] : []), ...(c.evidence.startsWith("run:") ? [c.evidence] : [])]);
/** Checks that rest on a run of a tool: they name it as their evidence, or the run says that it was for them. */
export const restsOn = (m: Manifest, r: ToolRun): Check[] => m.checks.filter((c) => c.evidence === r.id || r.entities.includes(c.id));
/** Subsystems a run was for. */
export function groupsOf(m: Manifest, r: ToolRun): Set<string> {
  const by = entityIndex(m).byId;
  return new Set([...r.entities.map((id) => by.get(id)?.group ?? ""), ...restsOn(m, r).map((c) => c.group)].filter(Boolean));
}

const UNITS: [RegExp, string][] = [[/_m3h$/, "m³/h"], [/_l_min$/, "l/min"], [/_m_s$/, "m/s"], [/_rad_s$/, "rad/s"], [/_nmm$/, "N mm"], [/_nm$/, "Nm"], [/_mpa$/, "MPa"], [/_gpa$/, "GPa"], [/_kpa$/, "kPa"], [/_pa$/, "Pa"], [/_mm2$/, "mm²"], [/_mm3$/, "mm³"], [/_mm$/, "mm"], [/_um$/, "µm"],
  [/_khz$/, "kHz"], [/_mhz$/, "MHz"], [/_ghz$/, "GHz"], [/_hz$/, "Hz"], [/_dbi$/, "dBi"], [/_db$/, "dB"], [/_kg$/, "kg"], [/_g$/, "g"], [/_n$/, "N"], [/_kn$/, "kN"], [/_mv$/, "mV"], [/_v$/, "V"], [/_ma$/, "mA"], [/_a$/, "A"], [/_mw$/, "mW"], [/_kw$/, "kW"], [/_w$/, "W"], [/_wh$/, "Wh"],
  [/_ohm$/, "ohm"], [/_c$/, "C"], [/_k$/, "K"], [/_k_w$/, "K/W"], [/_lm$/, "lm"], [/_lux$|_lx$/, "lx"], [/_deg$/, "deg"], [/_rpm$/, "rpm"], [/_pct$/, "%"], [/_ms$/, "ms"], [/_h$/, "h"], [/_s$/, "s"], [/_gbp$/, "GBP"], [/^rpm$/, "rpm"]];
/** Tools name their numbers with the unit at the end: "max_mpa" reads as "max" and "MPa". */
export function named(key: string): { label: string; unit: string } {
  const hit = UNITS.find(([r]) => r.test(key)), base = (hit && !hit[0].source.startsWith("^") ? key.replace(hit[0], "") : key).replace(/[_.]/g, " ").trim();
  return { label: base ? base.charAt(0).toUpperCase() + base.slice(1) : key, unit: hit?.[1] ?? "" };
}
