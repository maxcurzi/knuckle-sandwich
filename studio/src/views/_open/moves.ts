/** What moves when a number is turned. The pipeline turned every number by 2 % and wrote down by how much each result moved. From that the browser works out
 *  bigger turns as a power law: right for small ones, rough for big ones, and always labelled as worked out here. */
import { entityIndex, isOver, pct, withUnit, type Check, type Entity, type Manifest } from "../../kit";
import type { KnockOn, Numbers, Param } from "./data";

export interface Turn { /** new value over old value */ r: number; from: number; to: number; /** "10% more", "one more" */ words: string; outside: boolean }
/** A turn of a param by about a tenth. Things that are counted go by whole ones. */
export function turnOf(p: Param, dir: 1 | -1): Turn | null {
  if (typeof p.value !== "number" || !p.value || p.options?.length) return null;
  const v = p.value, tenth = Math.abs(v) * 0.1, whole = (p.step ?? 0) >= 1 && Number.isInteger(v), by = whole ? Math.max(p.step!, Math.round(tenth / p.step!) * p.step!) : tenth, to = v + dir * by;
  if (to / v <= 0) return null;
  const single = whole && !p.unit && by === 1;
  return { r: to / v, from: v, to, words: single ? (dir > 0 ? "one more" : "one less") : `${pct(Math.abs(to / v - 1))} ${dir > 0 ? "more" : "less"}`, outside: (p.lo != null && to < p.lo) || (p.hi != null && to > p.hi) };
}
/** The new value of a result; `e` is per cent per per cent. */
export const after = (v: number, e: number, r: number) => v + Math.abs(v) * (r ** e - 1);
/** How far apart, in words: shares of the old value, but degrees and decibels as they are. */
export function shift(v: number, w: number, unit: string): string {
  const d = w - v, up = d > 0;
  if (/^(C|degC|dB|dBi|dBm|dBA)$/.test(unit) || !v) return `${withUnit(Number(Math.abs(d).toPrecision(2)), unit)} ${up ? "more" : "less"}`;
  const s = Math.abs(d / v); return s < 0.0005 ? "hardly moves" : `${pct(s)} ${up ? "more" : "less"}`;
}
export interface Move { id: string; title: string; unit: string; e: number; /** the pipeline only knows that it moves, not how far: a choice, or a zero on one side */ blind: boolean; value: number | null; check?: Check }
const numeric = (x: unknown): x is number => typeof x === "number" && Number.isFinite(x);

/** Everything that moves with one param, the strongest first. Limits that move with a brief are left out. */
export function movesOf(m: Manifest, k: KnockOn | undefined, key: string, p: Param): Move[] {
  const id = `param:${key}`, by = entityIndex(m), out: Move[] = [];
  for (const [q, row] of Object.entries(k?.moves ?? {})) {
    const e = row[id]; if (!e) continue;
    const check = by.checkById.get(q), ent: Entity | undefined = by.byId.get(q), v = check ? check.value : numeric(ent?.value) ? ent!.value as number : null;
    if (!check && !ent) continue;
    out.push({ id: q, title: check?.title ?? ent!.title, unit: check?.unit ?? ent!.unit, e, value: v, check, blind: !!p.options?.length || !v || !numeric(p.value) || !p.value });
  }
  return out.sort((a, b) => Number(!!b.check) - Number(!!a.check) || Math.abs(b.e) - Math.abs(a.e));
}
const holds = (c: Check, v: number) => c.limit == null || c.sense === "info" || (c.sense === "min" ? v >= c.limit : v <= c.limit);
export const verdict = (c: Check, v: number): "" | "then it would pass" | "then it would fail" => { if (c.limit == null || c.sense === "info" || c.value == null) return ""; const now = c.status !== "fail" && !isOver(c), then = holds(c, v); return now === then ? "" : then ? "then it would pass" : "then it would fail"; };

export interface Way { key: string; p: Param; e: number; to: number | null; /** where it ends when its range is too small */ range: "inside" | "outside"; /** other checks that would fail then */ breaks: Check[]; /** others that fail already, and more so then */ worse: Check[] }
/** For one check: which numbers move it, and how far each one alone would have to go to meet the limit. */
export function ways(m: Manifest, k: KnockOn | undefined, n: Numbers | undefined, c: Check): Way[] {
  const row = k?.moves[c.id] ?? {}, out: Way[] = [];
  for (const [id, e] of Object.entries(row)) {
    const key = id.replace(/^param:/, ""), p = n?.params[key]; if (!id.startsWith("param:") || !p || !e) continue;
    let to: number | null = null;
    if (numeric(p.value) && p.value && !p.options?.length && c.value && c.limit && c.value * c.limit > 0) {
      // a hair past the limit, so that rounding does not leave it just short; and never more than four times or a quarter
      const s = Math.sign(c.value), aim = c.sense === "min" ? c.limit * (1 + 0.002 * s) : c.limit * (1 - 0.002 * s), r = (1 + (aim - c.value) / Math.abs(c.value)) ** (1 / e);
      if (Number.isFinite(r) && r > 0.25 && r < 4) { to = p.value * r; if ((p.step ?? 0) >= 1) to = (r > 1 ? Math.ceil : Math.floor)(to / p.step! - 1e-9) * p.step!; }
    }
    const out_ = to != null && ((p.lo != null && to < p.lo * (1 - 1e-9)) || (p.hi != null && to > p.hi * (1 + 1e-9)));
    const r = to != null ? to / (p.value as number) : 1;
    const breaks = to == null ? [] : m.checks.filter((x) => x.id !== c.id && x.value && k?.moves[x.id]?.[id] && verdict(x, after(x.value, k.moves[x.id][id], r)) === "then it would fail");
    const far = (x: Check, v: number) => (x.sense === "min" ? x.limit! - v : v - x.limit!), fails = (x: Check) => x.status === "fail" && x.limit != null && x.sense !== "info";
    const worse = to == null ? [] : m.checks.filter((x) => x.id !== c.id && fails(x) && x.value && k?.moves[x.id]?.[id] && far(x, after(x.value, k.moves[x.id][id], r)) > far(x, x.value) + 0.005 * Math.abs(x.limit!));
    out.push({ key, p, e, to, range: out_ ? "outside" : "inside", breaks, worse });
  }
  return out.sort((a, b) => Math.abs(b.e) - Math.abs(a.e));
}
