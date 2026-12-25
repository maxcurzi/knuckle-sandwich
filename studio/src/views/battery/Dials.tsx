/** One slider with its value, what the value means, and the places on its track that have a name. */
import { memo } from "react";
import { Commentable, Slider } from "../../kit";
import type { Knob } from "./sums";

/** the browser keeps the whole thumb on the track, so its middle stops half a thumb before the end; the marks do the same */
const THUMB = 14;
const place = (k: Knob, v: number) => (v - k.min) / (k.max - k.min);
const at = (f: number) => `calc(${THUMB / 2}px + ${f} * (100% - ${THUMB}px))`;

export const Dial = memo(function Dial({ knob: k, value, means, onChange }: { knob: Knob; value: number; /** what the value means, in a sentence */ means: string; onChange: (id: Knob["id"], v: number) => void }) {
  const moved = Math.abs(value - k.design) > k.step / 2;
  return (
    <Commentable entity={k.entity} className="bt-dial">
      <div className="bt-dial-top"><b>{k.name}</b><output data-moved={moved || undefined}>{k.say(value)}</output></div>
      <div className="bt-track">
        <Slider value={value} min={k.min} max={k.max} step={k.step} onChange={(v) => onChange(k.id, v)} label={`${k.name}, now ${k.say(value)}`} />
        <div className="bt-marks" aria-hidden="true">
          {k.known && <span className="bt-known" style={{ left: at(place(k, k.known[0])), width: `calc(${place(k, k.known[1]) - place(k, k.known[0])} * (100% - ${THUMB}px))` }}>{k.known[2]}</span>}
          {k.marks.map((m) => <span key={m.text} className="bt-mark" data-side={place(k, m.at) > 0.8 ? "end" : undefined} style={{ left: at(place(k, m.at)) }}>{m.text}</span>)}
          <svg className="bt-home" style={{ left: at(place(k, k.design)) }} viewBox="0 0 10 8" width="10" height="8"><path d="M5 0 10 8H0z" fill="currentColor" /></svg>
        </div>
      </div>
      <p className="k-note">{means}</p>
    </Commentable>
  );
});
