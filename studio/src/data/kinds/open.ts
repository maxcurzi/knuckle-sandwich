/** Any design at all. Its slabs are its own groups, in the order the program names them, with "Build" below: what it costs, how it is printed or cut, and how it
 *  goes together. So the layers are made from the manifest and there is one Kind object for each manifest. */
import { money, num, plural, unitText, withUnit } from "../format";
import { beyond, sortChecks, type Check, type Entity, type Group, type Manifest } from "../types";
import type { Band, Fact, Filed, Kind, Layer, LayerId } from "./types";

/** Which places of the stack a design with this many groups takes. Every skin prints its places light and dark in turn; these picks keep that, down to Build. */
const PLACES: Record<number, LayerId[]> = {
  1: ["load"], 2: ["output", "reducer"], 3: ["load", "output", "reducer"], 4: ["output", "reducer", "motor", "bay"], 5: ["load", "output", "reducer", "motor", "bay"], 6: ["load", "output", "reducer", "motor", "board", "bay"],
};
const TONE: Record<LayerId, Layer["tone"]> = { load: "deep", output: "sheet", reducer: "ink", motor: "sheet", board: "hatch", bay: "ink", cap: "deep" };
/** Money, printing, the steps and the files: always on Build, whatever group they name. */
const BUILD = new Set(["cost", "print", "making", "requirement", "file"]);
const cap: Layer = { id: "cap", word: "Build", thing: "Parts and steps", does: "Print it, buy the rest, put it together", bands: [], domains: [...BUILD], tone: TONE.cap, group: "" };
/** a program without groups still has parts: they lie in one slab of their own */
const WHOLE: Group = { key: "", title: "The whole thing", word: "Design", does: "Everything in one piece: its parts, its numbers and its checks", facts: [] };

const cache = new WeakMap<Manifest, Kind>();
/** The kind for one design. Without a manifest (still loading, or nothing built yet) there is only Build. */
export function open(m?: Manifest): Kind {
  if (!m) return EMPTY;
  let k = cache.get(m);
  if (!k) cache.set(m, (k = make(m)));
  return k;
}

const isBuild = (x: Filed) => BUILD.has(x.domain) || /^(req|step|file|design):/.test(x.id);
const said = (e: Pick<Entity, "value" | "unit">): { v: string; unit: string } | null => {
  if (typeof e.value !== "number" || !Number.isFinite(e.value)) return typeof e.value === "string" && e.value.length < 18 && e.value ? { v: e.value, unit: "" } : null;
  return e.unit === "GBP" ? { v: money(e.value), unit: "" } : { v: num(e.value), unit: unitText(e.unit) };
};

function make(m: Manifest): Kind {
  const groups = (m.groups.length ? m.groups : m.parts.length || m.checks.length ? [WHOLE] : []).slice(0, 6), lone = !m.groups.length;
  const places = PLACES[groups.length] ?? [], at = new Map(groups.map((g, i) => [g.key, places[i]])), byPlace = new Map(groups.map((g, i) => [places[i], g]));
  // everything the manifest files under a group, so that a bare id is enough to ask with
  const groupOf = new Map<string, string>();
  for (const x of [...m.entities, ...m.checks, ...m.parts, ...m.blocks]) if (x.group) groupOf.set(x.id, x.group);
  for (const g of m.groups) groupOf.set(`group:${g.key}`, g.key);
  const byId = new Map(m.entities.map((e) => [e.id, e])), checkById = new Map(m.checks.map((c) => [c.id, c]));
  const file = (x: Filed): LayerId => (isBuild(x) ? "cap" : at.get(x.group || groupOf.get(x.id) || "") ?? (lone && places[0] && !x.id.startsWith("run:") ? places[0] : "cap"));
  const parts = (g: Group) => m.parts.filter((p) => (lone ? true : p.group === g.key)), grams = (g: Group) => parts(g).reduce((a, p) => a + p.mass_g * p.qty, 0);
  const mass = groups.map(grams), allKnown = mass.length > 1 && mass.every((x) => x > 0);
  const layers: Layer[] = groups.map((g, i) => ({ id: places[i], word: g.word || g.title.split(" ")[0], thing: g.title, does: g.does || `What the ${g.title.toLowerCase()} is made of, and what it has to stand`, bands: [], domains: [], tone: TONE[places[i]], group: g.key }));
  /** a number many others and many checks lean on says the most about its group */
  const weight = new Map<string, number>();
  for (const e of m.entities) for (const d of e.depends_on) weight.set(d, (weight.get(d) ?? 0) + 1);
  for (const c of m.checks) for (const d of c.entities) weight.set(d, (weight.get(d) ?? 0) + 2);

  const kind: Kind = {
    ...EMPTY, layers: [...layers, { ...cap, does: buildSays(m) }], design: m, groupOf: (l) => byPlace.get(l), file, rest: "cap",
    // a slab is as heavy as its group. When a mass is missing the slabs are the same height, and nothing is said about weight
    bands: () => [...groups.map((g, i): Band => ({ layer: places[i], mm: null, z0: 0, z1: 0, ...(allKnown ? { size: mass[i], unit: "g" } : null) })), { layer: "cap", mm: null, z0: 0, z1: 0 }],
    even: 0.45,
    facts(layer, _m, _size, layersOf) {
      const out: Fact[] = [], g = byPlace.get(layer), has = new Set<string>();
      const add = (x: { v: string; unit: string } | null, label: string, id: string) => { if (x && out.length < 3 && !has.has(id)) { has.add(id); out.push({ ...x, label, id: byId.has(id) || checkById.has(id) ? id : undefined }); } };
      if (layer === "cap") {
        const M = m.metrics, made = m.parts.filter((p) => ["printed", "cut", "made"].includes(p.kind)).reduce((a, p) => a + p.qty, 0), steps = m.entities.filter((e) => e.id.startsWith("step:")).length, printed = m.parts.filter((p) => p.kind === "printed").reduce((a, p) => a + p.mass_g * p.qty, 0);
        if (M.bom_gbp) out.push({ v: money(M.bom_gbp), unit: "", label: "to buy it all", id: byId.has("check:cost.priced") ? "check:cost.priced" : undefined });
        if (printed) out.push({ v: num(printed), unit: "g", label: "to print" }); else if (made) out.push({ v: String(made), unit: "", label: made === 1 ? "part to make" : "parts to make" });
        if (steps) out.push({ v: String(steps), unit: "", label: steps === 1 ? "step to put it together" : "steps to put it together", id: "step:1" }); else if (m.parts.length) out.push({ v: num(M.parts ?? m.parts.length), unit: "", label: "parts in all" });
        return out;
      }
      for (const f of g?.facts ?? []) { const id = f.entity, e = byId.get(id), c = checkById.get(id); add(e?.value != null ? said(e) : c ? said(c) ?? answer(c) : null, f.label || (e?.title ?? c?.title ?? "").toLowerCase(), id); }
      if (out.length) return out;
      // the program names no numbers for this slab: its tightest check, then the numbers the most hangs on
      const checks = sortChecks(m.checks.filter((c) => layersOf(c).includes(layer) && c.value != null && c.limit != null && c.sense !== "info"));
      if (checks[0]) add(said(checks[0]), asked(checks[0]), checks[0].id);
      const mine = m.entities.filter((e) => /^(num|param):/.test(e.id) && file(e) === layer && typeof e.value === "number").sort((a, b) => Number(b.id.startsWith("num:")) - Number(a.id.startsWith("num:")) || (weight.get(b.id) ?? 0) - (weight.get(a.id) ?? 0));
      for (const e of mine) add(said(e), e.title.charAt(0).toLowerCase() + e.title.slice(1), e.id);
      if (checks[1]) add(said(checks[1]), asked(checks[1]), checks[1].id);
      return out;
    },
    short(m) {
      const M = m.metrics, out: [string, string, string][] = [], b = boxOf(m);
      if (b) out.push(["Size", b, `design:${m.design}`]);
      if (M.mass_g) out.push(["Mass", withUnit(M.mass_g, "g"), byId.has("num:mass_g") ? "num:mass_g" : `design:${m.design}`]);
      if (M.bom_gbp) out.push(["Cost", money(M.bom_gbp), byId.has("check:cost.priced") ? "check:cost.priced" : `design:${m.design}`]);
      return out;
    },
  };
  return kind;
}
/** a check that is only yes or no */
const answer = (c: Check) => (c.limit == null && (c.status === "pass" || c.status === "fail") ? { v: c.status === "pass" ? "Yes" : "No", unit: "" } : null);
const asked = (c: Check) => `${c.title.charAt(0).toLowerCase()}${c.title.slice(1)}, ${beyond(c) ? "allowed: " : ""}${c.sense === "min" ? "at least" : "at most"} ${withUnit(c.limit, c.unit)}`;
/** The outside of the model, longest side first. */
export function boxOf(m: Manifest): string | null {
  if (m.box_mm.length !== 2) return null;
  const s = m.box_mm[1].map((x, i) => x - m.box_mm[0][i]);
  if (!s.every((x) => Number.isFinite(x) && x >= 0) || !Math.max(...s)) return null;
  return `${s.map((x) => num(x >= 100 ? Math.round(x) : Math.round(x * 10) / 10)).join(" × ")} mm`;
}
function buildSays(m: Manifest): string {
  const n = (k: string[]) => m.parts.filter((p) => k.includes(p.kind)).reduce((a, p) => a + p.qty, 0), pr = n(["printed"]), cut = n(["cut"]), made = n(["made"]), buy = m.parts.length ? m.parts.filter((p) => ["bought", "module", "fastener", "wire"].includes(p.kind)).length : 0;
  const w = [pr ? `Print ${plural(pr, "part")}` : "", cut ? `cut ${cut}` : "", made ? `make ${made}` : "", buy ? `buy ${plural(buy, "thing")}` : ""].filter(Boolean);
  if (!w.length) return cap.does;
  const s = [...w, "put it together"], t = `${s.slice(0, -1).join(", ")} and ${s.at(-1)}`;
  return t.charAt(0).toUpperCase() + t.slice(1);
}

const EMPTY: Kind = {
  id: "open", noun: "design", layers: [cap], parts: [], rig: null, rules: [], rest: "cap",
  bands: () => [{ layer: "cap", mm: null, z0: 0, z1: 0 }],
  facts: () => [], short: () => [],
  stage: { cut: 0.5, hero: "auto", arm: false, whole: true },
  readOnly: { say: "Read-only copy. Start the server to talk to Knuckle.", phone: true },
  called: "Design",
  noSteps: "No build recorded",
  shouts: "open",
};
