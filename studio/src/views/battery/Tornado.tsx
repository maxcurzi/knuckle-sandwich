/** What costs most: one bar per slider, from the hours at its worst end to the hours at its best, the others as chosen. A bar is a slider itself: tap it or drag along it. */
import { useRef, useState } from "react";
import { Figure, linear, num, useSize, withUnit } from "../../kit";
import { settingFor, type KnobId, type Reach, type Setting } from "./sums";

const ROW = 84, FOOT = 30, BAR = 44;
export function Tornado({ rows, now, goal, set, span, onChange }: { /** the largest difference first */ rows: Reach[]; now: number; goal: number; set: Setting; span: number; onChange: (id: KnobId, v: number) => void }) {
  const [box, w] = useSize<HTMLDivElement>(), [held, setHeld] = useState<string[] | null>(null);
  // while a finger is on a bar the rows stay where they are
  const order = held ?? rows.map((r) => r.knob.id), H = rows.length * ROW, x = linear(0, span, 50, Math.max(60, w - 52), w > 560 ? 9 : 4, false);
  const words = (r: Reach, i: number) => r.knob.say(r.at[i]);
  return (
    <Figure entity="plot:battery.tornado" title={<>Hours with one thing changed, the rest as you set it</>} sub="Tap a bar or drag along it: that slider goes there."
      table={() => ({ head: [{ label: "Changed" }, { label: "Worst at" }, { label: "Hours there", unit: "h" }, { label: "Best at" }, { label: "Hours there", unit: "h" }], rows: rows.map((r) => [r.knob.name, words(r, r.worst), r.h[r.worst], words(r, r.best), r.h[r.best]]) })}>
      <div className="bt-tor" ref={box} style={{ height: H + FOOT }}>
        {w > 0 && <>
          <svg width={w} height={H + FOOT} aria-hidden="true">
            {x.ticks.map((t) => <g key={t}><path className="g" d={`M${x(t)} 0V${H}`} /><text x={x(t)} y={H + 20} textAnchor="middle">{t === goal ? `${num(t)} h` : num(t)}</text></g>)}
            <path className="goal" d={`M${x(goal)} 0V${H + 5}`} />
          </svg>
          {rows.map((r) => <Row key={r.knob.id} r={r} y={order.indexOf(r.knob.id) * ROW} x={x} w={w} now={now} set={set[r.knob.id]} words={words} onChange={onChange} onHold={(on) => setHeld(on ? order : null)} />)}
        </>}
      </div>
      <p className="k-note">The heavy line is the two hours asked for. The upright block on each bar is where you are now, {withUnit(now, "h")}.</p>
    </Figure>
  );
}
interface RowProps { r: Reach; y: number; x: ReturnType<typeof linear>; w: number; now: number; set: number; words: (r: Reach, i: number) => string; onChange: (id: KnobId, v: number) => void; onHold: (on: boolean) => void }
function Row({ r, y, x, w, now, set, words, onChange, onHold }: RowProps) {
  const down = useRef<{ x: number; y: number; drag: boolean } | null>(null), k = r.knob, a = x(r.h[r.worst]), b = x(r.h[r.best]), mid = BAR / 2;
  const go = (e: { clientX: number; currentTarget: Element }) => onChange(k.id, settingFor(r, x.invert(Math.min(b, Math.max(a, e.clientX - e.currentTarget.getBoundingClientRect().left)))));
  const to = (dir: number) => { // one key press is a twentieth of the way, always towards more hours or fewer
    const up = Math.sign(r.at[r.best] - r.at[r.worst]) || 1, stride = Math.max(k.step, Math.round((k.max - k.min) / 20 / k.step) * k.step);
    onChange(k.id, Number(Math.min(k.max, Math.max(k.min, set + dir * up * stride)).toFixed(6)));
  };
  return (
    <div className="bt-row" style={{ transform: `translateY(${y}px)`, height: ROW }}>
      <div className="bt-row-t"><b>{k.name}</b><span className="k-note">{words(r, r.worst)} to {words(r, r.best)}</span></div>
      <svg width={w} height={BAR} role="slider" tabIndex={0} aria-label={`${k.name}: hours on one battery`} aria-valuemin={Number(r.h[r.worst].toFixed(2))} aria-valuemax={Number(r.h[r.best].toFixed(2))} aria-valuenow={Number(now.toFixed(2))} aria-valuetext={`${withUnit(now, "h")} at ${k.say(set)}`}
        onPointerDown={(e) => { down.current = { x: e.clientX, y: e.clientY, drag: false }; onHold(true); }}
        onPointerMove={(e) => { const d = down.current; if (!d) return; if (!d.drag && Math.abs(e.clientX - d.x) > 6) { d.drag = true; e.currentTarget.setPointerCapture(e.pointerId); } if (d.drag) go(e); }}
        onPointerUp={(e) => { if (down.current) go(e); down.current = null; onHold(false); }} onPointerCancel={() => { down.current = null; onHold(false); }} onPointerLeave={() => { if (down.current && !down.current.drag) { down.current = null; onHold(false); } }}
        onKeyDown={(e) => { const d = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1 }[e.key]; if (d) { e.preventDefault(); to(d); } else if (e.key === "Home") { e.preventDefault(); onChange(k.id, r.at[r.worst]); } else if (e.key === "End") { e.preventDefault(); onChange(k.id, r.at[r.best]); } }}>
        <rect className="hit" width={w} height={BAR} />
        <rect className="bar" x={a} y={mid - 9} width={Math.max(2, b - a)} height={18} />
        <text x={a - 7} y={mid + 4.5} textAnchor="end">{withUnit(r.h[r.worst], "h")}</text><text x={b + 7} y={mid + 4.5}>{withUnit(r.h[r.best], "h")}</text>
        <rect className="thumb" x={x(now) - 6} y={mid - 14} width={12} height={28} />
      </svg>
    </div>
  );
}
