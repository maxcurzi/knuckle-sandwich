/** A live oscilloscope. Push samples from a simulation loop; it draws on canvas once per frame and costs nothing while still.
 *
 *   const buf = useMemo(() => new ScopeBuffer(2, 20000), []);
 *   buf.push(t, [target, measured]);                       // from your physics loop, as often as you like
 *   <Scope entity="plot:live.angle" title="Angle" unit="rad" buffer={buf} window={5} series={[{ name: "Target", quiet: true }, { name: "Measured" }]} />
 */
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { num, unitText } from "../data/format";
import { useStore } from "../data/store";
import { useSelected } from "../pair/entity";
import { Figure, linear, Pin, pinTo, Tip, twoTicks, usePlotPins, useSize, type Scale } from "./core";
import { colorOf } from "./LinePlot";

export class ScopeBuffer {
  readonly t: Float64Array; readonly y: Float32Array[]; n = 0; head = 0; version = 0;
  constructor(readonly channels: number, readonly size = 16384) { this.t = new Float64Array(size); this.y = Array.from({ length: channels }, () => new Float32Array(size)); }
  push(t: number, v: ArrayLike<number>) {
    this.t[this.head] = t;
    for (let c = 0; c < this.channels; c++) this.y[c][this.head] = v[c];
    this.head = (this.head + 1) % this.size; if (this.n < this.size) this.n++; this.version++;
  }
  clear() { this.n = 0; this.head = 0; this.version++; }
  /** i = 0 is the oldest sample kept */
  at(i: number) { return (this.head - this.n + i + this.size) % this.size; }
  get last() { return this.n ? this.t[this.at(this.n - 1)] : 0; }
  /** first sample index with time >= t */
  find(t: number) { let lo = 0, hi = this.n; while (lo < hi) { const m = (lo + hi) >> 1; if (this.t[this.at(m)] < t) lo = m + 1; else hi = m; } return lo; }
}
export interface ScopeProps {
  entity?: string; title: ReactNode; sub?: ReactNode; unit: string; buffer: ScopeBuffer;
  series: { name: string; slot?: number; quiet?: boolean }[];
  /** seconds on screen */
  window?: number;
  /** fixed y range; otherwise it follows the data and never jitters inwards */
  domain?: [number, number];
  height?: number; tools?: ReactNode;
}
/** Labels of one axis with as many decimals as its step needs: a zoomed-in axis must not read 0.8, 0.8, 0.8. */
const tickText = (ticks: number[]) => { const step = ticks.length > 1 ? Math.abs(ticks[1] - ticks[0]) : 0, d = step ? Math.max(0, -Math.floor(Math.log10(step) + 1e-9)) : 0; return (t: number) => (Math.abs(t) >= 1000 ? num(t) : String(Number(t.toFixed(Math.min(6, d)))).replace("-", "−")); };
export function Scope({ entity, title, sub, unit, buffer, series, window: span = 5, domain, height = 180, tools }: ScopeProps) {
  const [ref, w] = useSize<HTMLDivElement>();
  const canvas = useRef<HTMLCanvasElement>(null);
  const geo = useRef<{ sx: Scale; sy: Scale; t0: number } | null>(null);
  const px = useRef<number | null>(null);
  const [read, setRead] = useState<{ x: number; t: number; v: number[] } | null>(null);
  const [, bump] = useState(0);
  const placed = usePlotPins(entity);
  const sel = useSelected(), anchor = useStore((s) => s.anchor);
  const colors = useMemo(() => series.map((s, i) => colorOf(s, i)), [series]);
  const L = 46, R = 12, T = 20, B = 30, H = height;

  useEffect(() => {
    const cv = canvas.current;
    if (!cv || !w) return;
    const ctx = cv.getContext("2d")!;
    const dpr = Math.min(2, devicePixelRatio || 1);
    cv.width = Math.round(w * dpr); cv.height = Math.round(H * dpr);
    let raf = 0, seen = -1, lo = Infinity, hi = -Infinity, theme = "", pal: Record<string, string> = {}, slow = 0;
    const css = (v: string) => getComputedStyle(cv).getPropertyValue(v.slice(4, -1)).trim();
    const paint = () => {
      raf = requestAnimationFrame(paint);
      const look = document.documentElement.dataset, th = `${look.skin}/${look.theme}/${"quiet" in look}/${matchMedia("(prefers-color-scheme: dark)").matches}`;
      if (th !== theme) { theme = th; pal = Object.fromEntries(["var(--grid)", "var(--axis)", "var(--ink-2)", "var(--ink)", "var(--sheet-up)", "var(--quiet)", ...colors].map((c) => [c, css(c)])); seen = -1; }
      if (buffer.version === seen) return;
      seen = buffer.version;
      const t1 = Math.max(buffer.last, span), t0 = t1 - span, i0 = Math.max(0, buffer.find(t0) - 1);
      let a = Infinity, b = -Infinity;
      for (const y of buffer.y) for (let i = i0; i < buffer.n; i++) { const v = y[buffer.at(i)]; if (v < a) a = v; if (v > b) b = v; }
      if (domain) [lo, hi] = domain;
      else if (a <= b) {
        const pad = (b - a) * 0.08 || 0.5;
        lo = a < lo ? a - pad : lo + (a - pad - lo) * 0.02; hi = b > hi ? b + pad : hi + (b + pad - hi) * 0.02;
      }
      if (!(lo < hi)) { lo = -1; hi = 1; }
      const sx = linear(t0, t1, L, w - R, Math.max(3, Math.floor(w / 100)), false), sy = twoTicks(lo, hi, H - B, T, Math.max(2, Math.floor((H - T - B) / 26)));
      geo.current = { sx, sy, t0 };
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, H);
      ctx.font = `500 12px ${getComputedStyle(cv).fontFamily}`; ctx.fillStyle = pal["var(--ink-2)"]; ctx.lineWidth = 1; ctx.strokeStyle = pal["var(--grid)"];
      ctx.textAlign = "right"; ctx.textBaseline = "middle";
      const yText = tickText(sy.ticks), xText = tickText(sx.ticks);
      for (const t of sy.ticks) { const y = Math.round(sy(t)) + 0.5; ctx.beginPath(); ctx.moveTo(L, y); ctx.lineTo(w - R, y); ctx.stroke(); ctx.fillText(yText(t), L - 7, y); }
      ctx.textAlign = "center"; ctx.textBaseline = "alphabetic";
      for (const t of sx.ticks) if (sx(t) > L + 6 && sx(t) < w - R - 6) ctx.fillText(xText(t), sx(t), H - B + 16);
      ctx.strokeStyle = pal["var(--axis)"]; ctx.beginPath(); ctx.moveTo(L, H - B + 0.5); ctx.lineTo(w - R, H - B + 0.5); ctx.stroke();
      ctx.save(); ctx.beginPath(); ctx.rect(L, T - 4, w - L - R, H - T - B + 8); ctx.clip();
      ctx.lineJoin = "round"; ctx.lineCap = "round";
      const step = Math.max(1, Math.floor((buffer.n - i0) / ((w - L - R) * 2)));
      buffer.y.forEach((y, c) => {
        ctx.strokeStyle = pal[colors[c]] || "#888"; ctx.lineWidth = series[c]?.quiet ? 1.75 : 2; ctx.beginPath();
        for (let i = i0; i < buffer.n; i += step) { const k = buffer.at(i); const X = sx(buffer.t[k]), Y = sy(y[k]); if (i === i0) ctx.moveTo(X, Y); else ctx.lineTo(X, Y); }
        ctx.stroke();
      });
      ctx.restore();
      if (px.current != null) readAt(px.current);
      if (++slow % 12 === 0 && placed.length) bump((v) => v + 1);
    };
    const readAt = (x: number) => {
      const g = geo.current; if (!g || !buffer.n) return;
      const i = Math.min(buffer.n - 1, buffer.find(g.sx.invert(x))), k = buffer.at(i);
      setRead({ x: g.sx(buffer.t[k]), t: buffer.t[k], v: buffer.y.map((y) => y[k]) });
    };
    (cv as unknown as { readAt: (x: number) => void }).readAt = readAt;
    raf = requestAnimationFrame(paint);
    return () => cancelAnimationFrame(raf);
  }, [w, H, buffer, span, domain?.[0], domain?.[1], colors, series, placed.length]);

  const g = geo.current;
  const inView = (x: number) => g && x >= g.sx.domain[0] && x <= g.sx.domain[1];
  const live = entity && sel === entity && anchor.plot;
  const pin = () => { if (entity && read) pinTo(entity, read.t, read.v[Math.max(0, series.findIndex((s) => !s.quiet))]); };
  return (
    <Figure entity={entity} title={title} sub={sub} tools={tools} legend={series.map((s, i) => ({ name: s.name, color: colors[i] }))}
      table={() => ({ head: [{ label: "Time", unit: "s" }, ...series.map((s) => ({ label: s.name, unit }))], rows: Array.from({ length: buffer.n }, (_, i) => { const k = buffer.at(i); return [buffer.t[k], ...buffer.y.map((y) => y[k])]; }) })}>
      <div ref={ref} className={`plot ${entity ? "pick" : ""}`} style={{ height: H }} role="group" aria-label={`Live plot of ${series.map((s) => s.name).join(", ")} in ${unitText(unit)}`}
        onPointerMove={(e) => { const x = e.clientX - e.currentTarget.getBoundingClientRect().left; px.current = x; (canvas.current as unknown as { readAt?: (x: number) => void })?.readAt?.(x); }}
        onPointerLeave={() => { px.current = null; setRead(null); }} onClick={pin}>
        <canvas ref={canvas} style={{ width: w, height: H }} />
        <span className="scope-unit">{unitText(unit)}</span><span className="scope-t">Time, s</span>
        {read && <div style={{ position: "absolute", left: read.x, top: T, bottom: B, width: 1, background: "var(--ink)", pointerEvents: "none" }} />}
        {g && placed.filter((q) => inView(q.x)).map((q) => <Pin key={q.id} x={g.sx(q.x)} y={g.sy(q.y)} n={q.n} onClick={() => pinTo(entity!, q.x, q.y)} label="Open the comment pinned here" />)}
        {g && live && inView(live[0]) && <Pin live x={g.sx(live[0])} y={g.sy(live[1])} label="New comment here" />}
        {read && <Tip x={read.x} y={T + 4} w={w} title={`${read.t.toFixed(2)} s`} rows={series.map((s, i) => ({ name: s.name, color: colors[i], text: `${num(read.v[i])} ${unitText(unit)}` }))} />}
      </div>
    </Figure>
  );
}
