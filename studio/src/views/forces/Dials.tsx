/** The five things that may be changed. Under every slider: how far it can go before the first link is full, and one plain sentence about where it stands now. */
import type { ReactNode } from "react";
import { Commentable, num, Slider, withUnit } from "../../kit";
import { linkOf, type DialId, type Dials as Values, type DialSpec } from "./chain";
import type { Moved } from "./Links";

export function Dials({ specs, now, design, moved, say, onChange }: { specs: DialSpec[]; now: Values; design: Values; moved: Moved; say: (id: DialId) => ReactNode; onChange: (id: DialId, v: number) => void }) {
  return <div className="fo-dials">{specs.map((s) => {
    const v = now[s.id], e = moved[s.id], at = (x: number) => (x - s.min) / (s.max - s.min), text = (x: number) => (s.id === "safety" ? `${num(x)}×` : withUnit(x, s.unit));
    const step = (k: number) => { const n = Math.round((v + k * s.step) / s.step) * s.step; onChange(s.id, Math.min(s.max, Math.max(s.min, Math.round(n * 1000) / 1000))); };
    const over = e.never || (e.at != null && (e.above ? v > e.at : v < e.at)), first = e.link && linkOf(e.link)!.short;
    return (
      <div className="fo-dial" key={s.id} data-over={over || undefined}>
        <div className="fo-dial-top"><Commentable as="span" look="inline" entity={s.entity}>{s.name}</Commentable><output className="k-num">{text(v)}</output></div>
        <div className="fo-dial-row">
          <button className="fo-step" aria-label={`${s.name}: less`} disabled={v <= s.min} onClick={() => step(-1)}>−</button>
          <div className="fo-slide">
            <Slider label={s.name} min={s.min} max={s.max} step={s.step} value={v} onChange={(x) => onChange(s.id, Math.round(x * 1000) / 1000)} />
            <span className="fo-scale" aria-hidden="true">
              {e.at != null && <i className="fo-zone" style={e.above ? { left: `${at(e.at) * 100}%`, right: 0 } : { left: 0, right: `${(1 - at(e.at)) * 100}%` }} />}
              <i className="fo-mark" style={{ left: `${at(design[s.id]) * 100}%` }} />
            </span>
          </div>
          <button className="fo-step" aria-label={`${s.name}: more`} disabled={v >= s.max} onClick={() => step(1)}>+</button>
        </div>
        <p className="fo-say">{say(s.id)}</p>
        <p className="k-note fo-first">{e.at == null ? "No part gets full on this slider." : e.never ? <>Even <b className="k-num">{text(e.at)}</b> is too {e.above ? "much" : "narrow"}: {first}.</> : <>{e.above ? "Too much above" : "Too narrow below"} <b className="k-num">{text(e.at)}</b>: {first}.</>}</p>
      </div>
    );
  })}</div>;
}
