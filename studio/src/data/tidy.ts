/** The pipeline's sentences, in the words of the studio: file names become the place on the page where the thing is shown, units are written like all
 *  the others, part names lose their underscores. Ids, values, formulas and the working of a check are left exactly as they came. */
import type { Manifest } from "./types";

const PLACES: [RegExp, string][] = [
  [/^Open print\.json\.\s*/, ""],
  [/\(the full text with the steps is in guide\.json, bench_tests\)/g, "(the steps are under “Test on the bench”)"],
  [/\(print\.json, coupon\.tests has the rule for each one\)/g, "(the table “Reading the fit test” has the rule for each one)"],
  [/\((plates\/)([\w.]+)\)/g, "(the file $2 in the Print section)"],
  [/\bin print\.json\b/g, "in the Print section"],
  [/\(bom\.csv\)/g, "(the Buy section)"],
  [/\bin stress\.json \(thermal scenarios\)/g, "on the Strength page"],
  [/, see parts\/heat_ring\.dxf/g, "; the outline is under “Take the files”"],
  [/\(encoder\.([a-z_]+)_mm\)/g, "($1)"],
  [/ estimate k_out\b/g, " estimate"],
];
const UNITS: [RegExp, string][] = [[/(\d[\d.,]*) GBP\b/g, "£$1"], [/(\d) (?:deg)?C\b(?![/\w])/g, "$1 °C"], [/(\d) deg\b/g, "$1°"], [/\bmm3\b/g, "mm³"], [/\bm2K\b/g, "m²K"]];
/** planet_1, preload_shim: but not param:plant.tc_out, not a file, not a symbol like k_out */
const NAMES = /(?<![:./\w])[a-z]{2,}(?:_[a-z0-9]+)+(?![./\w]|:\w)/g;
const run = (s: string, by: [RegExp, string][]) => by.reduce((a, [r, to]) => a.replace(r, to), s);

/** A sentence somebody reads. */
export const plainly = (s: string) => run(run(s, PLACES), UNITS).replace(NAMES, (w) => w.replace(/_/g, " "));
const LISTS = ["asks", "groups", "blocks", "links", "drivers", "parts", "box_mm"] as const;
export function tidy(m: Manifest): Manifest {
  // files written before open designs do not have the lists
  for (const k of LISTS) m[k] ??= [] as never;
  const HOW = "How it was worked out:";
  for (const c of m.checks) { c.title = plainly(c.title); const at = c.method.indexOf(HOW); if (at > 0) c.method = plainly(c.method.slice(0, at)) + c.method.slice(at); }
  for (const e of m.entities) { e.title = e.title && plainly(e.title); if (e.note && /^(part|module|wire|step|req|param|check):/.test(e.id)) { const at = e.note.indexOf(HOW); e.note = run(run(at > 0 ? e.note.slice(0, at) : e.note, PLACES), UNITS) + (at > 0 ? e.note.slice(at) : ""); } }
  return m;
}
