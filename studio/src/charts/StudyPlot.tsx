/** Draw a study from its rows alone: one swept number gives small line charts, two or more give a scatter. The table next to it holds everything. */
import { useMemo } from "react";
import type { Study } from "../data/types";
import { LinePlot } from "./LinePlot";
import { Scatter } from "./Scatter";

const isNum = (s: Study, key: string) => s.rows.length > 0 && s.rows.every((r) => typeof r[key] === "number");
export function StudyPlot({ study: s }: { study: Study }) {
  const plan = useMemo(() => {
    const nums = s.columns.filter((c) => isNum(s, c.key));
    if (s.rows.length < 3 || nums.length < 2) return null;
    // the swept column: the one whose values are the parameter's values
    const swept = s.params.map((p) => nums.find((c) => s.rows.every((r) => (p.values as unknown[]).includes(r[c.key])))).filter((c) => !!c);
    const rest = nums.filter((c) => !swept.includes(c));
    if (swept.length === 1 && rest.length) {
      const rows = [...s.rows].sort((a, b) => (a[swept[0].key] as number) - (b[swept[0].key] as number));
      return { kind: "sweep" as const, x: swept[0], xs: rows.map((r) => r[swept[0].key] as number), ys: rest.slice(0, 2).map((c) => ({ c, y: rows.map((r) => r[c.key] as number) })), best: s.best != null ? (s.rows[s.best]?.[swept[0].key] as number) : undefined };
    }
    return rest.length >= 2 ? { kind: "cloud" as const, x: rest[0], y: rest[1] } : null;
  }, [s]);
  if (!plan) return null;
  if (plan.kind === "sweep") return <>{plan.ys.map(({ c, y }) => (
    <LinePlot key={c.key} title={c.label} x={plan.xs} xAxis={{ label: plan.x.label, unit: plan.x.unit }} yAxis={{ unit: c.unit }} series={[{ name: c.label, y }]} dots height={150} marks={plan.best != null ? [{ x: plan.best, label: "picked" }] : []} />
  ))}</>;
  return <Scatter title={`${plan.y.label} against ${plan.x.label.toLowerCase()}`} height={240} xAxis={{ label: plan.x.label, unit: plan.x.unit }} yAxis={{ label: plan.y.label, unit: plan.y.unit }}
    points={s.rows.map((r, i) => ({ x: r[plan.x.key] as number, y: r[plan.y.key] as number, name: i === s.best ? "Picked" : `Try ${i + 1}`, chosen: i === s.best }))} />;
}
