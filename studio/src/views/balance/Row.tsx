/** One control: its name, its value in words, a slider as wide as the page, and marks that say what lies along the way. */
import type { ReactNode } from "react";
import { Slider } from "../../kit";

export interface Mark { at: number; say: string; strong?: boolean }
export function Row({ name, value, now, min, max, step, onChange, marks = [], children }: { name: string; value: number; /** the value as the reader sees it */ now: ReactNode; min: number; max: number; step: number; onChange: (v: number) => void; marks?: Mark[]; children?: ReactNode }) {
  const at = (v: number) => (v - min) / (max - min);
  return (
    <div className="ba-row">
      <div className="ba-row-top"><span>{name}</span><output>{now}</output></div>
      <Slider value={value} min={min} max={max} step={step} onChange={onChange} label={name} />
      {marks.length > 0 && <div className="ba-marks" aria-hidden="true">{marks.filter((m) => m.at >= min).map((m) => { const p = Math.min(1, at(m.at)), left = p > 0.62 || (!m.strong && p > 0.28); return <span key={m.say} className={`${m.strong ? "strong" : ""} ${left ? "left" : ""}`} style={{ left: `calc(7px + (100% - 14px) * ${p.toFixed(4)})` }}>{m.say}</span>; })}</div>}
      {children}
    </div>
  );
}
