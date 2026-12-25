/** The picture at the top: the robot drives along a lawn whose length is counted in hours, and stands where the battery sends it home. A flag marks the hours asked for.
 *  React draws the lawn; the robot, its wheels and the flowers it has passed move outside React, and only while something moves. */
import { useEffect, useMemo, useRef } from "react";
import { calm, hours as clock, useSize, withUnit, type Status } from "../../kit";
import type { Setting } from "./sums";

/** the same accidents on every visit */
const noise = (i: number, k = 1) => { const x = Math.sin(i * 127.1 + k * 311.7) * 43758.5453; return x - Math.floor(x); };
const clamp = (x: number, a: number, b: number) => Math.min(b, Math.max(a, x)), mix = (a: number, b: number, t: number) => a + (b - a) * t;
const LONG = 247; // mm from the bumper to the back of the shell; the outlines below are the model's side view in mm, front to the right, ground at 0

export interface LawnProps { hours: number; goal: number; span: number; set: Setting; most: number; empty: number; full: number; status: Status; say: string }
export function Lawn({ hours, goal, span, set, most, empty, full, status, say }: LawnProps) {
  const [box, w] = useSize<HTMLDivElement>();
  const k = clamp(w * 0.175, 60, 108) / LONG, tall = Math.round(500 * k), ground = tall + 22, H = ground + 46, left = 14, right = Math.max(38, 140 * k);
  const x = (h: number) => left + (h / span) * (w - left - right);
  // ---- the lawn follows the sliders
  const high = mix(18, 150, clamp((set.drag - 0.1) / 0.3, 0, 1)) * k + 4; // px; only a picture
  const [back, front] = useMemo(() => {
    const n = Math.round(w / 4.6), blade = (i: number, layer: number, share: number) => {
      const px = (i + noise(i, layer)) * (w / n), h = high * share * (0.55 + 0.6 * noise(i, layer + 1)), lean = (noise(i, layer + 2) - 0.5) * h * 0.7;
      return `M${px.toFixed(1)} ${ground}q${(lean * 0.2).toFixed(1)} ${(-h * 0.6).toFixed(1)} ${lean.toFixed(1)} ${(-h).toFixed(1)}`;
    };
    const row = (layer: number, share: number) => Array.from({ length: n }, (_, i) => blade(i, layer, share)).join("");
    return [row(3, 1), row(7, 0.62)];
  }, [w, high, ground]);
  const slots = Math.floor((w - left) / 11), flowers = useMemo(() => Array.from({ length: slots }, (_, i) => ({ px: left + (i + 0.2 + 0.6 * noise(i, 11)) * 11, tall: mix(95, 165, noise(i, 12)) * k, lean: (noise(i, 13) - 0.5) * 8, rank: noise(i, 14) })), [slots, k]);
  const grows = (rank: number) => rank < (0.96 * set.pulls) / most;
  const flakes = Math.round(clamp(5 - set.temp, 0, 10) * (w / 130)), sun = mix(ground + 6, 34, clamp((set.temp + 8) / 40, 0, 1)), sunR = clamp(w * 0.045, 16, 30);
  const arcs = Math.round(set.electronics * 2), load = clamp((set.mass - empty) / (full - empty), 0, 1);

  // ---- the robot drives to where the battery ends
  const bot = useRef<SVGGElement>(null), body = useRef<SVGGElement>(null), stalk = useRef<SVGGElement>(null), road = useRef<SVGRectElement>(null), short = useRef<SVGRectElement>(null), tip = useRef<SVGGElement>(null), plants = useRef<SVGGElement>(null);
  const wheels = useRef<(SVGGElement | null)[]>([]), move = useRef({ p: -1, v: 0, sway: 0, swing: 0, raf: 0, seen: true, wide: 0 });
  const end = x(hours);
  useEffect(() => {
    if (!w) return;
    const m = move.current;
    const draw = () => {
      bot.current?.setAttribute("transform", `translate(${m.p.toFixed(2)} ${ground}) scale(${k} ${-k})`);
      body.current?.setAttribute("transform", `rotate(${clamp(m.v / 260, -2.2, 2.2).toFixed(2)} 0 45)`);
      stalk.current?.setAttribute("transform", `rotate(${m.sway.toFixed(2)} -100 226)`);
      wheels.current.forEach((el) => el?.setAttribute("transform", `rotate(${((-m.p / (45 * k)) * 57.3).toFixed(1)})`));
      road.current?.setAttribute("width", Math.max(0, m.p - left).toFixed(1));
      const g = x(goal); if (short.current) { short.current.setAttribute("x", m.p.toFixed(1)); short.current.setAttribute("width", Math.max(0, g - m.p).toFixed(1)); }
      tip.current?.setAttribute("transform", `translate(${m.p.toFixed(1)} ${ground})`);
      plants.current?.childNodes.forEach((el) => { const e = el as SVGGElement; e.toggleAttribute("data-gone", Number(e.dataset.x) < m.p - 4); });
    };
    // a new width is not a journey
    if (m.p < 0 || m.wide !== w) { const first = m.p < 0; m.wide = w; m.p = first && !calm() ? left - 40 : end; m.v = 0; }
    const t0 = performance.now(), top = w * 1.1;
    let last = t0;
    const step = (now: number) => {
      const gap = clamp((now - last) / 1000, 0, 0.25), n = Math.max(1, Math.ceil(gap / 0.012)), dt = gap / n; last = now;
      for (let i = 0; i < n && dt > 0; i++) {
        const push = (clamp((end - m.p) * 5, -top, top) - m.v) * 12;
        m.v += push * dt; m.p += m.v * dt;
        // the antenna hangs behind when it sets off and swings on when it stops
        m.swing += (push * 0.55 - 160 * m.sway - 7 * m.swing) * dt; m.sway = clamp(m.sway + m.swing * dt, -16, 16);
      }
      const still = Math.abs(end - m.p) < 0.15 && Math.abs(m.v) < 2 && Math.abs(m.sway) < 0.05 && Math.abs(m.swing) < 0.5;
      if (still || calm() || !m.seen || now - t0 > 5000) { m.p = end; m.v = m.sway = m.swing = 0; draw(); m.raf = 0; return; }
      draw(); m.raf = requestAnimationFrame(step);
    };
    draw(); m.raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(m.raf);
  }, [end, w, k, ground, goal, set.pulls]);
  useEffect(() => {
    const el = box.current; if (!el) return;
    const io = new IntersectionObserver(([e]) => { move.current.seen = e.isIntersecting; }); io.observe(el);
    return () => io.disconnect();
  }, []);

  // the flag flies away from the antenna
  const fly = end - 118 * k > x(goal) ? -1 : 1, flag = x(goal), poleTop = ground - tall * 0.97, label = `${clock(goal * 3600)}, asked for`, wideText = 7 * label.length + 18;
  return (
    <div className="bt-lawn" ref={box} style={{ height: H }}>
      {w > 0 && <svg width={w} height={H} role="img" aria-label={say}>
        <defs><clipPath id="bt-above"><rect x="0" y="0" width={w} height={ground} /></clipPath></defs>
        <g clipPath="url(#bt-above)">
          <g className="bt-sun" transform={`translate(${(w * 0.9).toFixed(1)} ${sun.toFixed(1)})`}><circle r={sunR} />{Array.from({ length: 12 }, (_, i) => <path key={i} d={`M0 ${-sunR - 4}V${-sunR - 10}`} transform={`rotate(${i * 30})`} />)}</g>
          <path className="bt-flake" d={Array.from({ length: flakes }, (_, i) => { const fx = noise(i, 21) * w, fy = 8 + noise(i, 22) * (ground - 30), r = 3.4; return `M${(fx - r).toFixed(1)} ${fy.toFixed(1)}h${2 * r}M${(fx - r / 2).toFixed(1)} ${(fy - r * 0.87).toFixed(1)}l${r} ${1.74 * r}M${(fx + r / 2).toFixed(1)} ${(fy - r * 0.87).toFixed(1)}l${-r} ${1.74 * r}`; }).join("")} />
        </g>
        <path className="bt-blades far" d={back} />
        <g ref={plants} className="bt-plants">{flowers.map((f, i) => <g key={i} data-x={f.px} data-off={!grows(f.rank) || undefined}><g style={{ transformOrigin: `${f.px}px ${ground}px` }}>
          <path d={`M${f.px} ${ground}q${f.lean * 0.2} ${-f.tall * 0.6} ${f.lean} ${-f.tall}`} /><path className="b" d={Array.from({ length: 7 }, (_, q) => { const a = (q / 6 - 0.5) * 3.5, r = 15 * k + 2.2; return `M${f.px + f.lean} ${ground - f.tall}l${(Math.sin(a) * r).toFixed(1)} ${(-Math.cos(a) * r).toFixed(1)}`; }).join("")} />
        </g></g>)}</g>
        <g className="bt-flag"><path d={`M${flag} ${ground + 12}V${poleTop - 2}`} /><path className="f" d={`M${flag} ${poleTop}H${flag + fly * wideText}l${-fly * 7} 11l${fly * 7} 11H${flag}z`} /><text x={flag + (fly * (wideText - 8)) / 2} y={poleTop + 15.5} textAnchor="middle">{label}</text></g>

        <g ref={bot} className="bt-bot">
          {arcs > 0 && <g className="bt-look">{Array.from({ length: arcs }, (_, i) => { const r = 26 + i * 17; return <path key={i} d={`M${(134 + r * Math.cos(-1.25)).toFixed(1)} ${(186 + r * Math.sin(-1.25)).toFixed(1)}A${r} ${r} 0 0 1 ${(134 + r * Math.cos(0.15)).toFixed(1)} ${(186 + r * Math.sin(0.15)).toFixed(1)}`} />; })}</g>}
          <g ref={body}>
            <g ref={stalk}><path className="stalk" d="M-100 220V420" /><path className="leaf" d="M-100 236C-142 250 -148 290 -142 314C-116 302 -104 272 -100 236ZM-100 230C-64 238 -46 262 -44 292C-74 288 -94 262 -100 230Z" /><path className="solid" d="M-110 417h20v27h-20zM-114 444h28v42a14 14 0 0 1 -28 0z" /></g>
            <path className="solid" d="M-84 224h20v14h-20zM-92 211h14v13h-14z" />
            <path className="dark" d="M-119 36H112V120H-119z" />
            <path className="shell" d="M-120 107V200Q-120 226 -94 226H96Q122 226 122 198V107z" />
            <g><path className="bin" d="M-112 44h84v128h-84z" /><rect className="fill" x="-108" y="48" width="76" height={120 * load} /></g>
            <path className="cell" d="M58 48h54v56h-54z" /><path className="tongue" d="M112 66h9v26h-9z" />
            <path className="solid" d="M100 176h28v28h-20z" /><ellipse className="eye" cx="117" cy="143" rx="7" ry="13" />
            <path className="solid" d="M115 38h11v14h-11z" />
          </g>
          {[-76, 76].map((c, i) => <g key={c} transform={`translate(${c} 45)`}><circle className="tyre" r="45" /><g ref={(el) => { wheels.current[i] = el; }}><circle className="rim" r="32" />{Array.from({ length: 7 }, (_, q) => <path key={q} className="spoke" d="M0 9V31" transform={`rotate(${(q * 360) / 7})`} />)}</g><circle className="tyre" r="8" /></g>)}
        </g>
        <path className="bt-blades" d={front} />

        <g className="bt-axis">
          <rect x={left} y={ground} width={w - 2 * left + 8} height="9" className="z" /><rect ref={short} y={ground} height="9" className={`s ${status}`} /><rect ref={road} x={left} y={ground} height="9" className="d" />
          {Array.from({ length: Math.floor(span + 1e-6) + 1 }, (_, h) => <g key={h}><path d={`M${x(h)} ${ground + 9}v5`} /><text x={x(h)} y={ground + 40} textAnchor={h ? "middle" : "start"} dx={h ? 0 : -left + 6}>{h ? withUnit(h, "h") : "start"}</text></g>)}
          <g ref={tip}><path className="t" d="M0 9l7 10H-7z" /></g>
        </g>
      </svg>}
    </div>
  );
}
