/** repair.json, written by the guide step. Read tolerantly: the file is young, and half a repair plan is better than none. */
export interface Symptom { id: string; title: string; notice: string; /** why to stop at once; empty when it can wait */ stop: string; likely: { fault: string; chance: "common" | "possible" | "rare" }[]; tell: string[] }
export interface Fault {
  id: string; title: string; part: string; why: string; confirm: string[];
  swap: { minutes: number | null; basis: string; screws: number | null; tools: string[]; steps: { text: string; step?: string }[] };
  print?: { minutes: number | null; grams: number | null; material: string; plate: string }; price: number | null; spare: string; sacrificial: boolean;
}
export interface RepairModule { id: string; title: string; parts: string[]; connectors: string[]; minutes: number | null; screws: number | null }
export interface Repair {
  symptoms: Symptom[]; faults: Fault[]; modules: RepairModule[];
  fuse: { part: string; why: string; breaks: number | null; basis: string; protects: string[] } | null;
  totals: { tools: string[]; screws: { name: string; count: number }[]; /** a part id where the plan names one, else words */ glued: { what: string; to: string }[]; soldered: { where: string; swaps: string }[] };
}
type Raw = Record<string, unknown>;
const text = (v: unknown): string => (v == null || v === false ? "" : typeof v === "string" ? v : typeof v === "object" ? String((v as Raw).text ?? (v as Raw).title ?? (v as Raw).where ?? (v as Raw).id ?? "") : String(v));
const list = (v: unknown): unknown[] => (Array.isArray(v) ? v : v == null || v === "" ? [] : [v]), texts = (v: unknown) => list(v).map(text).filter(Boolean);
const count = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null), obj = (v: unknown): Raw => (v && typeof v === "object" ? (v as Raw) : {});
/** "1 plugs" is how a program counts */
const proper = (s: string) => s.replace(/\b1 (plug|screw|piece|part|board|wire|minute)s\b/g, "1 $1").replace(/[\s.]+$/, "");
const spares = (v: unknown) => { const n = typeof v === "number" ? v : /^\d+$/.test(text(v)) ? Number(text(v)) : null; return n == null ? proper(text(v)) : n === 0 ? "no spare is planned" : n === 1 ? "one is in the drawer" : `${n} are in the drawer`; };
/** parts may be named "sun" or "part:sun" */
const id = (v: unknown) => { const s = text(v); return !s || s.includes(":") ? s : `part:${s}`; };

export function readRepair(raw: unknown): Repair {
  const r = obj(raw), t = obj(r.totals), f = r.fuse ? obj(r.fuse) : null, CH = ["common", "possible", "rare"];
  return {
    symptoms: list(r.symptoms).map(obj).map((s) => ({
      id: text(s.id), title: text(s.title), notice: text(s.notice), stop: s.stop_now === true ? "Switch it off before you go on." : text(s.stop_now), tell: texts(s.tell_apart),
      likely: list(s.likely).map(obj).map((l) => ({ fault: text(l.fault), chance: (CH.includes(String(l.chance)) ? l.chance : "possible") as "common" })).sort((a, b) => CH.indexOf(a.chance) - CH.indexOf(b.chance)),
    })),
    faults: list(r.faults).map(obj).map((x) => {
      const w = obj(x.swap), p = x.print ? obj(x.print) : null;
      return { id: text(x.id), title: text(x.title), part: id(x.part), why: text(x.why), confirm: texts(x.confirm), price: count(x.price_gbp), sacrificial: x.sacrificial === true, spare: x.spare === true ? "keep one in the drawer" : x.spare === false ? "" : spares(x.spare),
        swap: { minutes: count(w.minutes), basis: proper(text(w.minutes_basis)), screws: count(w.screws), tools: texts(w.tools), steps: list(w.steps).map((s) => (typeof s === "string" ? { text: s } : { text: text(s), step: text(obj(s).step) || undefined })) },
        print: p ? { minutes: count(p.minutes), grams: count(p.grams), material: text(p.material), plate: text(p.plate) } : undefined };
    }),
    modules: list(r.modules).map(obj).map((m) => ({ id: text(m.id), title: text(m.title), parts: list(m.parts).map(id), connectors: texts(m.connectors), minutes: count(m.minutes_out), screws: count(m.screws_out) })),
    fuse: f && (f.part || f.why) ? { part: id(f.part), why: text(f.why), breaks: count(f.breaks_at_nm), basis: text(f.breaks_at_basis), protects: list(f.protects).map(id) } : null,
    totals: { tools: texts(t.tools), screws: list(t.screw_types).map(obj).map((s) => ({ name: text(s.name), count: count(s.count) ?? 0 })), glued: list(t.glued).map((g) => (typeof g === "string" ? { what: g, to: "" } : { what: text(obj(g).part) || text(g), to: text(obj(g).to) })).filter((g) => g.what), soldered: list(t.soldered).map((s) => (typeof s === "string" ? { where: s, swaps: "" } : { where: text(obj(s).where), swaps: text(obj(s).swaps_with) })) },
  };
}
