/** What the camera sees, from the side and through its own lens. Both to scale, from the same four numbers; the robot is the 3D model's own outline. */
import { useEffect, useMemo, useRef, useState } from "react";
import { calm, Commentable, Figure, fileUrl, hasFile, Motion, num, screwed, useArtifact, useDesign, useLookKey, useSize, withUnit, type MotionFile, type RobotData } from "../../kit";
import { palette } from "./field";
import { seeded } from "./sums";
import { shapes, type Shapes } from "./shape";

const rad = (d: number) => (d * Math.PI) / 180, deg = (r: number) => (r * 180) / Math.PI;
interface Cam { height: number; ahead: number; tilt_deg: number; fov_across_deg: number; fov_along_deg: number }
/** where the edges of the picture meet the ground, and what one degree does there. Distances are ahead of the corkscrew, mm */
export function optics(c: Cam) {
  const hit = (a: number) => c.ahead + c.height * Math.tan(rad(a)), angle = (d: number) => deg(Math.atan((d - c.ahead) / c.height));
  const near = hit(c.tilt_deg - c.fov_along_deg / 2), far = hit(c.tilt_deg + c.fov_along_deg / 2);
  /** how far too far ahead (or too near) the robot takes the weed to be when the camera is tilted one degree wrong. Sideways it would be less */
  const wrong = (d: number) => hit(angle(d) + 1) - d;
  const t = rad(c.tilt_deg), kx = Math.tan(rad(c.fov_across_deg / 2)), ky = Math.tan(rad(c.fov_along_deg / 2));
  /** a point on the ground, `fwd` ahead and `side` to the right, in the picture: -1..1 both ways, y up; and how large 1 mm is there */
  const see = (fwd: number, side: number, up = 0) => { const g = fwd - c.ahead, h = c.height - up, z = h * Math.cos(t) + g * Math.sin(t); return { x: side / (z * kx), y: (g * Math.cos(t) - h * Math.sin(t)) / (z * ky), mm: 1 / (z * kx), z }; };
  return { near, far, mid: hit(c.tilt_deg), wrong, see, angle, shape: kx / ky };
}

const GROUPS = { coil: /^part:coil$/, wheels: /^part:tyres_[12]$/, hubs: /^part:rims_[12]$/, body: /^part:(tub|deck|shell|bumper|stop|start|stalk|foot)$/, hood: /^part:eye_mount$/, eye: /^part:eye$/ };
/** what the drawings show, ahead of the corkscrew and up from the turf, mm */
const BACK = -146, TOP = 256, DOWN = 30, STARE = 1100; // ms that the picture rests at the last look

export function Eye({ D, goal }: { D: RobotData; goal: number }) {
  const cam = D.params.camera as Cam, o = useMemo(() => optics(cam), [cam]), /* the last measurement, in mm: from here on the robot drives without another look, although the weed stays in the picture a little longer */ last = Math.round(D.near_look_m * 1000), { manifest } = useDesign(), look = useLookKey();
  const file = useArtifact<MotionFile>("motion.json").data, has = hasFile(manifest, "assembly.glb"), url = has && manifest ? fileUrl(manifest, "assembly.glb") : "";
  const [ref, w] = useSize<HTMLDivElement>(), [ref2, w2] = useSize<HTMLDivElement>(), [side, setSide] = useState<HTMLCanvasElement | null>(null), lens = useRef<HTMLCanvasElement>(null), range = useRef<HTMLInputElement>(null), out = useRef<HTMLOutputElement>(null);
  const END = Math.ceil(o.far / 10) * 10 + 10, [d, setD] = useState(() => Math.round(o.mid)), [parts, setParts] = useState<Shapes | null>(null), [going, setGoing] = useState(false), at = useRef(d);
  const k = w / (END + 14 - BACK), h = Math.round((TOP + DOWN) * k), h2 = Math.round(w2 / o.shape);

  useEffect(() => {
    if (!url || !file) return;
    let gone = false; const M = new Motion(file); M.set(screwed(M, 0));
    // not before somebody comes near
    const io = new IntersectionObserver((e) => { if (!e[e.length - 1].isIntersecting) return; io.disconnect(); void shapes(url, GROUPS, (id) => (id === "part:coil" ? M.part(id) : null), () => gone).then((s) => { if (!gone) setParts(s); }, () => { if (!gone) setParts({}); }); }, { rootMargin: "900px" });
    io.observe(ref.current!);
    return () => { gone = true; io.disconnect(); };
  }, [url, file]);

  const pal = useMemo(() => palette(), [look]);
  // the robot without the turf and the weed: printed once per size and look
  const still = useMemo(() => {
    if (!w || !parts) return null;
    const dpr = Math.min(2, devicePixelRatio || 1), sheet = () => { const c = document.createElement("canvas"); c.width = Math.round(w * dpr); c.height = Math.round(h * dpr); return [c, c.getContext("2d")!] as const; }, [c, g] = sheet(), [m, q] = sheet(), p = pal;
    // one part group as a stamp: printed a few times round about in the colour of its edge, then once in its own
    const print = (s: Path2D | undefined, fill: string, edge: string, wide: number) => {
      if (!s) return;
      q.setTransform(1, 0, 0, 1, 0, 0); q.globalCompositeOperation = "source-over"; q.clearRect(0, 0, m.width, m.height);
      q.setTransform(k * dpr, 0, 0, k * dpr, -BACK * k * dpr, TOP * k * dpr); q.fillStyle = edge; q.fill(s);
      for (let i = 0; wide && i < 16; i++) g.drawImage(m, Math.cos((i * Math.PI) / 8) * wide * dpr, Math.sin((i * Math.PI) / 8) * wide * dpr);
      q.setTransform(1, 0, 0, 1, 0, 0); q.globalCompositeOperation = "source-in"; q.fillStyle = fill; q.fillRect(0, 0, m.width, m.height); g.drawImage(m, 0, 0);
    };
    print(parts.body, p["sheet-down"], p.ink, 2); print(parts.wheels, p.ink, p["sheet-up"], 1.5); print(parts.hubs, p["sheet-down"], p["sheet-up"], 0);
    print(parts.coil, p.ink, p["sheet-up"], 1.5); print(parts.hood, p.ink, p["sheet-up"], 1); print(parts.eye, p.s1, p["sheet-up"], 1);
    return c;
  }, [parts, w, h, k, pal]);
  const blades = useMemo(() => { const r = seeded(7); return Array.from({ length: 900 }, () => ({ f: r() * 640, s: (r() - 0.5) * 460, h: 6 + 16 * r(), b: (r() - 0.5) * 12, k: r() })); }, []);

  const draw = (d: number) => {
    at.current = d;
    const dpr = Math.min(2, devicePixelRatio || 1), p = pal, seen = d >= o.near && d <= o.far, slide = END - d; // how far the robot has come
    if (range.current) { range.current.value = String(d); range.current.style.setProperty("--v", `${(d / END) * 100}%`); }
    if (out.current) out.current.textContent = d < 0.5 ? "there" : `${Math.round(d)} mm`;
    const c = side;
    if (c && w) {
      if (c.width !== Math.round(w * dpr) || c.height !== Math.round(h * dpr)) { c.width = Math.round(w * dpr); c.height = Math.round(h * dpr); }
      const g = c.getContext("2d")!, X = (x: number) => (x - BACK) * k, Y = (z: number) => (TOP - z) * k;
      g.setTransform(1, 0, 0, 1, 0, 0); g.clearRect(0, 0, c.width, c.height); g.scale(dpr, dpr);
      const ex = X(cam.ahead), ey = Y(cam.height);
      g.fillStyle = p.s1; g.globalAlpha = 0.16; g.beginPath(); g.moveTo(ex, ey); g.lineTo(X(o.near), Y(0)); g.lineTo(X(o.far), Y(0)); g.closePath(); g.fill(); g.globalAlpha = 1;
      g.strokeStyle = p.s1; g.lineWidth = 1.5; g.stroke();
      // the turf comes towards the robot
      g.fillStyle = p["sheet-down"]; g.fillRect(0, Y(0), w, h - Y(0)); g.strokeStyle = p.dark; g.lineWidth = Math.max(1, 0.9 * k); g.lineCap = "round"; g.beginPath();
      for (let i = 0; i < 170; i++) { const b = blades[i], x = ((((i * 4.1 + b.b * 0.4 - slide) % 700) + 700) % 700) + BACK - 10; if (x > END + 20) continue; g.moveTo(X(x), Y(-1)); g.lineTo(X(x + b.b * 0.5), Y(b.h * 0.62)); }
      g.stroke(); g.strokeStyle = p.ink; g.lineWidth = 2; g.beginPath(); g.moveTo(0, Y(0)); g.lineTo(w, Y(0)); g.stroke();
      if (still) g.drawImage(still, 0, 0, w, h);
      // the line of sight, or the memory of it
      const wx = X(d), wy = Y(0), R = D.crown.radius_mm[1];
      if (seen) { g.strokeStyle = p.s1; g.lineWidth = d < last ? 1.5 : 3; g.setLineDash(d < last ? [4, 5] : []); g.beginPath(); g.moveTo(ex, ey); g.lineTo(wx, wy); g.stroke(); g.setLineDash([]); }
      weed(g, wx, wy, k, R, p.ink, p[seen ? "s1" : "s2"]);
      // the part of the way it cannot see
      const by = Y(-15); g.lineCap = "butt"; g.lineWidth = 7; g.strokeStyle = p.s2; g.beginPath(); g.moveTo(X(0), by); g.lineTo(X(o.near), by); g.stroke(); g.strokeStyle = p.s1; g.beginPath(); g.moveTo(X(o.near), by); g.lineTo(X(o.far), by); g.stroke();
      g.strokeStyle = p.ink; g.lineWidth = 1.5; g.setLineDash([5, 4]); g.beginPath(); g.moveTo(X(0), Y(34)); g.lineTo(X(0), h); g.stroke(); g.setLineDash([]);
      // where it measures for the last time
      g.lineWidth = 3; g.beginPath(); g.moveTo(X(last), Y(-7)); g.lineTo(X(last), h); g.stroke();
    }
    const v = lens.current;
    if (v && w2) {
      if (v.width !== Math.round(w2 * dpr) || v.height !== Math.round(h2 * dpr)) { v.width = Math.round(w2 * dpr); v.height = Math.round(h2 * dpr); }
      const g = v.getContext("2d")!, P = (f: number, s: number, up = 0) => { const q = o.see(f, s, up); return [(w2 / 2) * (1 + q.x), (h2 / 2) * (1 - q.y), (q.mm * w2) / 2] as const; };
      g.setTransform(dpr, 0, 0, dpr, 0, 0); g.fillStyle = p.turf; g.fillRect(0, 0, w2, h2); g.lineCap = "round";
      for (const b of blades) { const f = ((((b.f - slide) % 640) + 640) % 640) + 20; const [x, y, m] = P(f, b.s); if (x < -20 || x > w2 + 20 || y < -30 || y > h2 + 30) continue; const [x1, y1] = P(f, b.s + b.b, b.h); g.strokeStyle = b.k > 0.6 ? p.dark : p.blade; g.lineWidth = Math.max(0.8, 1.5 * m); g.beginPath(); g.moveTo(x, y); g.lineTo(x1, y1); g.stroke(); }
      if (d > 10) { // the weed as the lens has it: leaves as a sign, the crown in its true size
        const r = (D.crown.radius_mm[0] + D.crown.radius_mm[1]) / 2; g.lineJoin = "round";
        for (let i = 0; i < 11; i++) { // toothed leaves, laid flat round the crown
          const a = i * 0.571 + 0.2, long = 42 + 10 * Math.sin(i * 2.4), rim = (side: number, j: number) => { const t = j / 12, wide = side * (j % 2 ? 0.17 : 0.06) * long * Math.sin(Math.PI * (0.12 + 0.86 * t)), l = long * (j % 2 ? t - 0.05 : t); return P(d + Math.sin(a) * l + Math.cos(a) * wide, Math.cos(a) * l - Math.sin(a) * wide, 6 * Math.sin(t * 3.1)); };
          g.beginPath(); for (let j = 0; j <= 12; j++) { const [x, y] = rim(1, j); if (j) g.lineTo(x, y); else g.moveTo(x, y); } for (let j = 11; j >= 0; j--) { const [x, y] = rim(-1, j); g.lineTo(x, y); } g.closePath();
          g.lineWidth = 3; g.strokeStyle = p["sheet-up"]; g.stroke(); g.fillStyle = p["ink-2"]; g.fill();
        }
        const [x, y, m] = P(d, 0); g.beginPath(); g.ellipse(x, y, r * m, r * m * 0.9, 0, 0, 7); g.fillStyle = p.s1; g.fill(); g.lineWidth = 2; g.strokeStyle = p["sheet-up"]; g.stroke();
      }
    }
  };
  const paint = useRef(draw); paint.current = draw;
  useEffect(() => { paint.current(d); }, [d, w, h, w2, h2, still, pal, side]);

  // drive on: at a steady pace from where the camera first sees the weed to the last look, a stop there, and on to where the corkscrew comes down
  useEffect(() => {
    if (!going) return;
    let raf = 0, t0 = 0, from = at.current < 5 ? END : at.current, looks = from > last; const el = ref.current!;
    const io = new IntersectionObserver((e) => { if (!e[e.length - 1].isIntersecting) stop(); }); io.observe(el);
    const stop = () => { cancelAnimationFrame(raf); setD(Math.round(at.current)); setGoing(false); };
    const step = (t: number) => { t0 ||= t; let x = Math.max(0, from - (t - t0) * 0.1); if (looks && x <= last) { looks = false; x = from = last; t0 = t + STARE; } else if (t < t0) x = from; paint.current(x); if (x > 0) raf = requestAnimationFrame(step); else stop(); };
    raf = requestAnimationFrame(step);
    return () => { cancelAnimationFrame(raf); io.disconnect(); };
  }, [going]);
  const drive = () => { if (going) { setD(Math.round(at.current)); return setGoing(false); } if (!calm()) return setGoing(true); const stops = [END, Math.round(o.mid), last, Math.floor(o.near), 0]; setD(stops.find((s) => s < d - 1) ?? END); };

  const seen = d >= o.near && d <= o.far, tilt = <>If the camera is tilted <b>one degree</b> wrong, the robot looks for the weed <b>{withUnit(Number(o.wrong(d).toFixed(1)), "mm")}</b> too far ahead or too near.</>, plan = <>The plan is to go by the wheels and by the grass that passes under the camera. If the last look was wrong, the robot has no way to notice.</>;
  return (
    <div className="aim-eye">
      <div className="aim-side" ref={ref}><Figure entity="plot:aim.camera" title="From the side" sub="Robot, camera and distances are to scale. The plant is only a symbol." table={() => ({ head: [{ label: "Weed ahead of the corkscrew", unit: "mm" }, { label: "In the picture" }, { label: "One degree of tilt puts it off by", unit: "mm" }], rows: Array.from({ length: Math.floor(END / 20) + 1 }, (_, i) => { const x = END - i * 20, s = x >= o.near && x <= o.far; return [x, s ? "yes" : "no", s ? o.wrong(x) : null]; }) })}>
        <div className="aim-pic" style={{ height: h || undefined }}><canvas ref={setSide} style={{ width: w || "100%", height: h }} role="img" aria-label={`The robot from the side. Its camera, ${num(cam.height)} mm up, sees the ground from ${Math.round(o.near)} to ${Math.round(o.far)} mm ahead of the corkscrew. The weed is ${d} mm ahead.`} />
          {!parts?.body && <span className="k-note aim-wait">{has ? "Drawing the robot from its 3D model…" : "The 3D model is not in this build."}</span>}
          <i className="aim-at" style={{ left: `${((0 - BACK) * k)}px`, width: `${o.near * k}px` }}><b>cannot see</b></i><i className="aim-at" style={{ left: `${(last - BACK) * k}px`, width: 0 }}><b>last look</b></i><i className="aim-at" style={{ left: `${(last + 24 / k - BACK) * k}px`, width: `${(o.far - last) * k - 24}px` }}><b>sees</b></i></div>
      </Figure></div>
      <div className="aim-desk">
        <div className="aim-ctl"><label htmlFor="aim-d"><b>Weed ahead of the corkscrew</b><output ref={out} htmlFor="aim-d" className="k-num" /></label>
          <div className="aim-stop" style={{ ["--f" as string]: last / END }}><input id="aim-d" ref={range} className="k-range" type="range" min={0} max={END} step={1} defaultValue={d} onInput={(e) => { setGoing(false); setD(Number(e.currentTarget.value)); }} /><i aria-hidden="true" /></div></div>
        <div className="aim-throw"><button className="k-btn solid" onClick={drive}>{going ? "Stop" : d < 5 ? "Drive there again" : "Drive on"}</button><button className="k-btn" disabled={going || d === last} onClick={() => setD(last)}>Last look, {withUnit(last, "mm")}</button><button className="k-btn" disabled={going || d === Math.round(o.mid)} onClick={() => setD(Math.round(o.mid))}>Middle of the picture</button></div>
      </div>
      <div className="aim-lens">
        <Figure entity="plot:aim.picture" title="Through its lens" sub={going ? "The weed moves down and out at the lower edge." : seen ? "The weed is in the picture." : d > o.far ? "The weed is not in the picture yet." : "The weed has left the picture."}>
          <div ref={ref2} className="aim-pic"><canvas ref={lens} style={{ width: w2 || "100%", height: h2 }} role="img" aria-label="What the camera would show, worked out from its height, tilt and field of view" /></div>
        </Figure>
      </div>
      <p className="aim-now">{going ? <>The robot drives, stops <b>{withUnit(last, "mm")}</b> before the weed for its last look, and goes on without another one.</>
        : d > o.far ? <>Still too far ahead. The camera sees the ground up to <b>{withUnit(Math.round(o.far), "mm")}</b> ahead of the corkscrew.</>
        : d > last ? <>The camera sees it. {tilt} Our goal for all errors together is {withUnit(goal, "mm")}.</>
        : d === last ? <>Here the robot stands still and measures the weed for the last time. {tilt} From here it drives without looking again.</>
        : seen ? <>Still in the picture, but the robot does not measure any more. It took its last look at <b>{withUnit(last, "mm")}</b>. {plan}</>
        : d < 1 ? <>There. It last measured the weed <b>{withUnit(last, "mm")}</b> before this point. {plan}</>
        : <>Out of the picture, and still <b>{withUnit(d, "mm")}</b> to go. {plan}</>}</p>
      <dl className="aim-nums">
        <Commentable entity="part:eye" as="div"><dt>Height of the camera</dt><dd>{withUnit(cam.height, "mm")}</dd></Commentable>
        <Commentable entity="part:eye_mount" as="div"><dt>Tilted forwards</dt><dd>{withUnit(cam.tilt_deg, "deg")}</dd></Commentable>
        <Commentable entity="part:eye" as="div"><dt>Sees, along and across</dt><dd>{withUnit(cam.fov_along_deg, "deg")} and {withUnit(cam.fov_across_deg, "deg")}</dd></Commentable>
        <Commentable entity="part:coil" as="div"><dt>Last measured at</dt><dd>{withUnit(last, "mm")}</dd></Commentable>
        <Commentable entity="part:eye" as="div"><dt>Out of sight below</dt><dd>{withUnit(Math.round(o.near), "mm")}</dd></Commentable>
      </dl>
    </div>
  );
}
/** a dandelion from the side: only a sign, except that its crown has the largest size in the data */
function weed(g: CanvasRenderingContext2D, x: number, y: number, k: number, r: number, ink: string, col: string) {
  const u = Math.max(0.75, k); g.save(); g.lineCap = "round"; g.lineJoin = "round"; g.strokeStyle = ink; g.fillStyle = ink;
  g.beginPath(); g.moveTo(x - r * k, y); g.quadraticCurveTo(x - 2 * u, y + 14 * u, x, y + 28 * u); g.quadraticCurveTo(x + 2 * u, y + 14 * u, x + r * k, y); g.closePath(); g.fill();
  g.lineWidth = 3.4 * u; for (const [a, b] of [[-34, 12], [-22, 22], [22, 22], [34, 12]]) { g.beginPath(); g.moveTo(x, y); g.quadraticCurveTo(x + a * 0.45 * u, y - b * 1.3 * u, x + a * u, y - b * 0.55 * u); g.stroke(); }
  g.lineWidth = 2 * u; g.beginPath(); g.moveTo(x, y); g.quadraticCurveTo(x + 3 * u, y - 24 * u, x + 1 * u, y - 44 * u); g.stroke();
  g.beginPath(); g.arc(x + u, y - 48 * u, 8.5 * u, 0, 7); g.fillStyle = col; g.fill(); g.lineWidth = 1.5; g.stroke(); g.restore();
}
