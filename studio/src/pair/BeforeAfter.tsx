/** Before/after over metrics and checks of two variants. Used on proposal cards and on the full comparison sheet. */
import type { Check, Manifest } from "../data/types";
import { delta, num, unitText, withUnit } from "../data/format";
import { metricInfo, metricValue } from "../data/metrics";
import { StatusMark } from "./bits";
import { useCommentable } from "./Commentable";

const same = (a: number, b: number) => Math.abs(a - b) <= 5e-4 * Math.max(Math.abs(a), Math.abs(b), 1e-9);
const HIDE = new Set(["release_ok", "checks_pass", "checks_warn", "stages_ok", "stages_missing"]);

export interface MetricChange { key: string; label: string; unit: string; a: number | null; b: number | null; verdict: "good" | "bad" | "flat" | "" }
export function metricChanges(a: Manifest, b: Manifest): MetricChange[] {
  const keys = [...new Set([...Object.keys(a.metrics), ...Object.keys(b.metrics)])].filter((k) => !HIDE.has(k));
  return keys.map((key) => {
    const i = metricInfo(key), x = metricValue(a, key), y = metricValue(b, key);
    const verdict = x == null || y == null ? "" : same(x, y) ? "flat" : !i.better ? "" : (y > x) === (i.better === "more") ? "good" : "bad";
    return { key, label: i.label, unit: i.unit, a: x, b: y, verdict };
  });
}
export interface CheckChange { id: string; a?: Check; b?: Check; moved: boolean; turned: boolean }
export function checkChanges(a: Manifest, b: Manifest): CheckChange[] {
  const A = new Map(a.checks.map((c) => [c.id, c])), B = new Map(b.checks.map((c) => [c.id, c]));
  return [...new Set([...A.keys(), ...B.keys()])].map((id) => {
    const x = A.get(id), y = B.get(id);
    const turned = x?.status !== y?.status;
    return { id, a: x, b: y, turned, moved: turned || (x?.value == null) !== (y?.value == null) || (x?.value != null && y?.value != null && !same(x.value, y.value)) };
  });
}

function MetricRow({ c }: { c: MetricChange }) {
  return (
    <tr>
      <td>{c.label}</td>
      <td className="was">{withUnit(c.a, c.unit)}</td>
      <td className="now">{withUnit(c.b, c.unit)}</td>
      <td className={c.verdict || undefined}>{c.a == null || c.b == null ? "" : c.verdict === "flat" ? "same" : <>{delta(c.a, c.b, c.unit)}{c.verdict && <small>{c.verdict === "good" ? "better" : "worse"}</small>}</>}</td>
    </tr>
  );
}
function CheckRow({ c }: { c: CheckChange }) {
  const { props } = useCommentable(c.id);
  const k = (c.b ?? c.a)!;
  const v = (x?: Check) => (x ? <span className="st"><StatusMark status={x.status} bare /> {x.value == null ? "" : num(x.value)}</span> : "not checked");
  return (
    <tr {...props}>
      <td>{k.title}{k.limit != null && <span className="k-note"> ({k.sense === "min" ? "at least" : "at most"} {withUnit(k.limit, k.unit)})</span>}</td>
      <td className="was">{v(c.a)}</td>
      <td className="now">{v(c.b)}</td>
      <td>{c.a?.value != null && c.b?.value != null && c.moved && !same(c.a.value, c.b.value) ? delta(c.a.value, c.b.value, unitText(k.unit)) : c.turned ? "changed" : <span className="flat">same</span>}</td>
    </tr>
  );
}

interface Props { a: Manifest; b: Manifest; aName?: string; bName?: string; /** leave out rows that did not move */ changedOnly?: boolean }
export function MetricsTable({ a, b, aName = "Now", bName = "Proposed", changedOnly }: Props) {
  const rows = metricChanges(a, b).filter((c) => !changedOnly || c.verdict !== "flat");
  if (!rows.length) return <p className="k-note">No headline number moves.</p>;
  return (
    <div className="k-scroll"><table className="ba">
      <thead><tr><th>Number</th><th>{aName}</th><th>{bName}</th><th>Change</th></tr></thead>
      <tbody>{rows.map((c) => <MetricRow key={c.key} c={c} />)}</tbody>
    </table></div>
  );
}
export function ChecksTable({ a, b, aName = "Now", bName = "Proposed", changedOnly }: Props) {
  const rank = (c: CheckChange) => (c.b?.status === "fail" ? -1 : c.turned ? 0 : c.moved ? 1 : 2);
  const rows = checkChanges(a, b).filter((c) => !changedOnly || c.moved).sort((x, y) => rank(x) - rank(y));
  if (!rows.length) return <p className="k-note">No check moves.</p>;
  return (
    <div className="k-scroll"><table className="ba">
      <thead><tr><th>Check</th><th>{aName}</th><th>{bName}</th><th>Change</th></tr></thead>
      <tbody>{rows.map((c) => <CheckRow key={c.id} c={c} />)}</tbody>
    </table></div>
  );
}
