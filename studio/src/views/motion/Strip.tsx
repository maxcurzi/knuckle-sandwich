/** The live joint in miniature. It sticks to the top of the page once the big one has scrolled away, so a gain you turn or a law you write
 *  is seen to act, wherever you are on this long page. */
import { useEffect, useRef, useState } from "react";
import { useCommentable } from "../../kit";
import { bring, Fast, inkFor, sheetOf } from "./bits";
import { setRig, useRig, type Twin } from "./twin";

const WHO = { cascade: "Cascade", learned: "Learned", classic: "Tuned classic", code: "Your law", off: "Motor off" } as const;
export function Strip({ twin }: { twin: Twin }) {
  const [on, set] = useState(false), cv = useRef<HTMLCanvasElement>(null), { who, paused, job, fault } = useRig();
  useEffect(() => {
    const el = document.querySelector(".mo-stage"); if (!el) return;
    const io = new IntersectionObserver(([e]) => set(!e.isIntersecting && e.boundingClientRect.bottom < (e.rootBounds?.bottom ?? innerHeight) / 2), { threshold: 0.12 });
    io.observe(el);
    return () => io.disconnect();
  }, []);
  useEffect(() => {
    if (!on) return;
    const put = () => {
      const c = cv.current, f = twin.frame; if (!c || !f) return;
      const [g, w, h] = sheetOf(c), k = inkFor(c), q = f.state[3], to = job === "swing" ? Math.PI : job === "follow" ? f.ref : useRig.getState().target, x = w / 2, y = h / 2, R = Math.min(w, h) / 2 - 3;
      const ray = (a: number, r: number) => { g.beginPath(); g.moveTo(x, y); g.lineTo(x + r * Math.sin(a), y + r * Math.cos(a)); g.stroke(); };
      g.strokeStyle = k.is("rule-strong"); g.lineWidth = 1.5; g.beginPath(); g.arc(x, y, R, 0, 7); g.stroke();
      g.strokeStyle = k.is("ink"); g.lineWidth = 1.5; g.setLineDash([4, 3]); ray(to, R); g.setLineDash([]);
      g.strokeStyle = g.fillStyle = k.is("s1"); g.lineWidth = 5; ray(q, R - 6); g.beginPath(); g.arc(x + (R - 6) * Math.sin(q), y + (R - 6) * Math.cos(q), 5, 0, 7); g.fill();
      g.fillStyle = k.is("ink"); g.beginPath(); g.arc(x, y, 4, 0, 7); g.fill();
    };
    put(); twin.on.add(put);
    return () => { twin.on.delete(put); };
  }, [on, twin, job]);
  const n = (i: number, d: number, k = 1) => () => { const v = twin.frame?.state[i]; return v == null ? "–" : (v * k).toFixed(d).replace(/^-(0\.?0*)$/, "$1").replace("-", "−"); };
  return (
    <div className="mo-strip" data-on={on || undefined} inert={!on}>
      <div className="mo-strip-in">
        <canvas ref={cv} aria-hidden="true" />
        <button className="mo-strip-who" onClick={() => bring("mo-top")} title="Back to the live joint"><b>{fault ? "Switched off" : WHO[who]}</b><small>{paused ? "paused" : "live, up there"}</small></button>
        <Small id="signal:q" name="Angle" unit="°" read={n(3, 1, 180 / Math.PI)} />
        <Small id="signal:iq" name="Current" unit="A" read={n(5, 2)} />
        <Small id="signal:tau_out" name="Torque" unit="Nm" read={n(9, 2)} wide />
        <Small id="signal:Tw" name="Winding" unit="°C" read={n(7, 0)} wide />
        <span className="mo-strip-do"><button className="k-btn small" onClick={() => { setRig({ paused: false }); twin.send({ type: "shove", tau: 2, seconds: 0.1 }); }}>Shove</button><button className="k-btn small" onClick={() => bring("mo-top")}>Up</button></span>
      </div>
    </div>
  );
}
function Small({ id, name, unit, read, wide }: { id: string; name: string; unit: string; read: () => string; wide?: boolean }) {
  const { props } = useCommentable(id);
  return <span {...props} role="button" className="mo-strip-n" data-wide={wide || undefined}><small>{name}</small><b><Fast read={read} />{unit === "°" ? "°" : ` ${unit}`}</b></span>;
}
