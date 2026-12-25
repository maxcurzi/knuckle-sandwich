/** How numbers and units are written everywhere in the studio. */
const UNIT: Record<string, string> = { C: "°C", degC: "°C", deg: "°", ohm: "Ω", GBP: "£", mm3: "mm³", "kg m2": "kg m²", "": "", Nm: "Nm", x: "×" };
export const unitText = (u?: string) => (u == null ? "" : UNIT[u] ?? u);

const nf = new Map<string, Intl.NumberFormat>();
function fmt(n: number, min: number, max: number) {
  const k = `${min}/${max}`;
  let f = nf.get(k);
  if (!f) nf.set(k, (f = new Intl.NumberFormat("en-GB", { minimumFractionDigits: min, maximumFractionDigits: max })));
  return f.format(n);
}

/** Three significant figures or so, without exponents unless there is no other way. */
export function num(x: number): string {
  if (!Number.isFinite(x)) return "–";
  const a = Math.abs(x);
  if (a === 0) return "0";
  if (a < 0.001 || a >= 1e7) { const [m, e] = x.toExponential(1).split("e"); return `${m.replace(/\.0$/, "").replace("-", "−")}×10${sup(Number(e))}`; }
  const s = a >= 100 ? fmt(x, 0, 0) : a >= 10 ? fmt(x, 0, 1) : a >= 1 ? fmt(x, 0, 2) : fmt(x, 0, a >= 0.1 ? 2 : a >= 0.01 ? 3 : 4);
  return s.replace("-", "−");
}
const SUP = "⁰¹²³⁴⁵⁶⁷⁸⁹";
const sup = (n: number) => (n < 0 ? "⁻" : "") + String(Math.abs(n)).split("").map((d) => SUP[Number(d)]).join("");

export function value(v: unknown): string {
  if (v == null) return "–";
  if (typeof v === "number") return num(v);
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (Array.isArray(v)) return v.map(value).join(", ");
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}
/** Money looks like money: whole pounds from a hundred up, pence below. `exact` keeps the pence, for a column that adds up. */
export function money(x: number | null | undefined, exact = false): string {
  if (x == null || !Number.isFinite(x)) return "?";
  const a = Math.abs(x), d = !exact && a >= 99.995 ? 0 : 2;
  return `${x < 0 ? "−" : ""}£${fmt(a, d, d)}`;
}
/** A long time as people say it, to the nearest minute: "6 h 39 min". */
export function hours(s: number): string {
  const m = Math.round(s / 60), h = Math.floor(m / 60);
  return h ? `${h} h${m % 60 ? ` ${m % 60} min` : ""}` : `${m} min`;
}
/** "£142", "0.52°", "3.1 Nm", "7 : 1" */
export function withUnit(v: unknown, unit?: string): string {
  const u = unitText(unit);
  if (u === "£" && typeof v === "number") return money(v);
  if (u === "s" && typeof v === "number" && v >= 600) return hours(v);
  const s = value(v);
  if (!u || s === "–") return s;
  if (u === "£") return `£${s}`;
  if (u === "°" || u === "%" || u === "×") return `${s}${u}`;
  return `${s} ${u}`;
}
export function delta(a: number, b: number, unit?: string): string {
  const d = b - a;
  const s = num(Math.abs(d)), u = unitText(unit);
  const body = u === "£" ? money(Math.abs(d)) : u === "°" || u === "%" ? `${s}${u}` : u ? `${s} ${u}` : s;
  return `${d > 0 ? "+" : "−"}${body}`;
}
export const pct = (x: number) => `${x < 0 ? "−" : ""}${Math.abs(x) < 0.0995 && x !== 0 ? fmt(Math.abs(x) * 100, 0, 1) : Math.round(Math.abs(x) * 100)}%`;
export function duration(s: number): string {
  if (s < 0.095) return `${Math.max(1, Math.round(s * 1000))} ms`;
  if (s < 9.95) return `${s.toFixed(1)} s`;
  if (s < 90) return `${Math.round(s)} s`;
  const m = Math.floor(s / 60), r = Math.round(s % 60);
  return r ? `${m} min ${r} s` : `${m} min`;
}
export function clock(ts: string): string {
  const d = new Date(ts);
  return Number.isNaN(+d) ? ts : d.toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}
export const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
