/** Magnitude over phase on one frequency axis, with the margins drawn where they are read. */
import { useMemo, useState } from "react";
import { num } from "../data/format";
import type { BodeData } from "../data/types";
import { extent, Figure, niceStep } from "./core";
import { colorOf, LineBody, type LineSeries } from "./LinePlot";

const wrapTicks = (lo: number, hi: number) => { const s = Math.max(45, Math.ceil(niceStep(hi - lo, 4) / 45) * 45); const out = []; for (let v = Math.ceil(lo / s) * s; v <= hi; v += s) out.push(v); return out; };

/** Give `before` (another variant's curve) to draw it in grey behind. `whose` says which joint the margins belong to: "this joint". */
export function BodePair({ data, before, height = 380, whose }: { data: BodeData; before?: BodeData; height?: number; whose?: string }) {
  const [cur, setCur] = useState<number | null>(null);
  const m = data.margins ?? {};
  const mk = useMemo(() => {
    const resample = (b: BodeData, k: "mag_db" | "phase_deg") => (b.w.length === data.w.length ? b[k] : data.w.map((w) => { const i = b.w.findIndex((x) => x >= w); return i < 0 ? NaN : b[k][i]; }));
    const s = (k: "mag_db" | "phase_deg"): LineSeries[] => [...(before ? [{ name: "Before", y: resample(before, k), quiet: true }] : []), { name: before ? "Now" : data.title, y: data[k], slot: 0 }];
    return { mag: s("mag_db"), ph: s("phase_deg") };
  }, [data, before]);
  const [p0, p1] = extent(data.phase_deg);
  // past -270 a pure delay runs away for ever and squeezes the part that matters
  const dom: [number, number] = [Math.max(-270, Math.min(-190, p0 - 10)), Math.max(-80, p1 + 10)];
  const gc = m.w_gc ?? undefined;
  const xAxis = { label: "Frequency", unit: "rad/s", log: true };
  return (
    <Figure entity={data.id} title={data.title} legend={mk.mag.map((s, i) => ({ name: s.name, color: colorOf(s, i) }))}
      sub={[m.pm_deg != null && `${num(m.pm_deg)}° phase margin${whose ? ` on ${whose}` : ""}`, m.gm_db != null && `${num(m.gm_db)} dB gain margin`, gc && `crossover at ${num(gc)} rad/s (${num(gc / (2 * Math.PI))} Hz)`].filter(Boolean).join(", ")}
      table={() => ({ head: [{ label: "Frequency", unit: "rad/s" }, { label: "Magnitude", unit: "dB" }, { label: "Phase", unit: "deg" }], rows: data.w.map((w, i) => [w, data.mag_db[i], data.phase_deg[i]]) })}>
      <div style={{ display: "grid", gap: 2 }}>
        <LineBody entity={data.id} x={data.w} xAxis={xAxis} yAxis={{ label: "Magnitude", unit: "dB" }} series={mk.mag} height={Math.round(height * 0.52)} hideX cursor={cur} onCursor={setCur}
          marks={[{ y: 0 }, ...(gc ? [{ x: gc, label: "Crossover" }] : [])]} />
        <LineBody entity={data.id} pins={false} x={data.w} xAxis={xAxis} yAxis={{ label: "Phase", unit: "deg", domain: dom, ticks: wrapTicks(dom[0], dom[1]) }} series={mk.ph} height={Math.round(height * 0.48) + 22} cursor={cur} onCursor={setCur}
          marks={[{ y: -180, label: "−180°" }, ...(gc ? [{ x: gc, label: m.pm_deg != null ? `${num(m.pm_deg)}° left` : undefined, y: m.pm_deg != null ? -180 + Math.min(m.pm_deg / 2, 22) : undefined }] : [])]} />
      </div>
    </Figure>
  );
}
