/** One result against what is asked for, as a bar with a tick. The same rule as the design's checks: less than a tenth to spare is a warning. */
import type { ReactNode } from "react";
import { Commentable, StatusMark, withUnit, type Status } from "../../kit";

export const judge = (value: number, limit: number, sense: "min" | "max", margin: number): Status => {
  const room = sense === "min" ? value / limit - 1 : 1 - value / limit;
  return room < 0 ? "fail" : room < margin ? "warn" : "pass";
};
const SAY: Record<Status, string> = { pass: "enough room", warn: "close", fail: "not enough", unknown: "not known" };
export function Meter({ entity, name, value, limit, unit, sense, margin, top, note }: { entity: string; name: string; value: number; limit: number; unit: string; sense: "min" | "max"; margin: number; top: number; note?: ReactNode }) {
  const s = judge(value, limit, sense, margin), pc = (v: number) => `${Math.min(100, (v / top) * 100).toFixed(2)}%`;
  return (
    <Commentable entity={entity} className="ba-meter">
      <div className="ba-meter-top"><span>{name}</span><b>{withUnit(value, unit)}</b></div>
      <div className="ba-track" aria-hidden="true"><i style={{ width: pc(value) }} /><u style={{ left: pc(limit) }} /></div>
      <div className="ba-meter-under"><span className="k-note">{sense === "min" ? "at least" : "at most"} {withUnit(limit, unit)}{note}</span><StatusMark status={s} label={s === "fail" && sense === "max" ? "too much" : SAY[s]} /></div>
    </Commentable>
  );
}
