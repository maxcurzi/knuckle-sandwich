/** Two hours on one lawn, as a film: the map, a close-up that rides along, what the robot is doing, and a strip of time to move through. */
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent, type RefObject } from "react";
import { calm, Commentable, Figure, num, plural, seriesColor, Tip, useLookKey, useSize, withUnit } from "../../kit";
import { paint, palette, Shapes, Swath, whole, type Pop, type Show, type View as Eye } from "./map";
import { ACTS, clockOf, READABLE, type Fate, type Tape } from "./tape";

const SPEEDS = [10, 30, 120, 600] as const, SLOW = 10;
const FATES: { id: Fate; name: (n: number) => string; why: string }[] = [
  { id: "out", name: () => "out of the ground", why: "At the first or second try." },
  { id: "left", name: () => "tried, still there", why: "The root stayed in, or the soil was too firm." },
  { id: "passed", name: () => "passed, not pulled", why: "The camera missed it, or the robot stood over it and let go." },
  { id: "edge", name: () => "out of bounds", why: "Too close to an edge, to the bed or to the tree. It keeps away from those." },
  { id: "time", name: () => "not reached", why: "The two hours were over first." },
];

/** Time, and who wants to know about it. Nothing here goes through React while the film runs. */
class Film {
  t = 0; playing = false; speed = 120;
  /** how often somebody jumped, paused or changed the speed: words may then change at once */
  cuts = 0;
  /** shown slowly until this second, so that one can see what was jumped to */
  until: number | null = null;
  readonly on = new Set<(t: number) => void>();
  private raf = 0; private last = 0; private awake = false;
  /** something that is still moving although time stands still */
  busy: () => boolean = () => false;
  changed: () => void = () => {};
  readonly end: number;
  constructor(end: number) { this.end = end; }
  get pace() { return this.until != null ? Math.min(SLOW, this.speed) : this.speed; }
  ask = () => { if (!this.raf && this.awake) this.raf = requestAnimationFrame(this.step); };
  see(on: boolean) { this.awake = on; this.last = 0; if (on) this.ask(); else { cancelAnimationFrame(this.raf); this.raf = 0; } }
  private step = (now: number) => {
    this.raf = 0;
    const dt = this.last ? Math.min(0.25, (now - this.last) / 1000) : 0; this.last = now;
    if (this.playing) {
      this.t = Math.min(this.end, this.t + dt * this.pace);
      if (this.until != null && this.t >= this.until) { this.until = null; this.changed(); }
      if (this.t >= this.end) { this.playing = false; this.changed(); }
    }
    this.on.forEach((f) => f(this.t));
    if (this.playing || this.busy()) this.ask(); else this.last = 0;
  };
  go(t: number, play?: boolean, until: number | null = null) { this.cuts++; this.t = Math.max(0, Math.min(this.end, t)); this.until = until; if (play != null) this.playing = play; this.changed(); this.ask(); }
}

export function Outing({ S }: { S: Tape }) {
  const film = useMemo(() => new Film(S.last), [S]), Z = useMemo(() => new Shapes(S), [S]), swath = useMemo(() => new Swath(S.seen), [S]), look = useLookKey(), pal = useMemo(() => palette(), [look]);
  const [, beat] = useState(0), [ride, setRide] = useState(false), [lit, setLit] = useState<Fate | null>(null), [picked, setPicked] = useState<{ i: number; x: number; y: number } | null>(null);
  const [mapBox, mw, mh] = useSize<HTMLDivElement>(), [pipBox, pw, ph] = useSize<HTMLButtonElement>(), big = useRef<HTMLCanvasElement>(null), pip = useRef<HTMLCanvasElement>(null), top = useRef<HTMLDivElement>(null);
  const pops = useRef<Pop[]>([]), before = useRef(0), touched = useRef(false);
  film.changed = () => beat((n) => n + 1);

  const eye = useMemo(() => whole(S, mw, mh, mw < 500 ? 6 : 12), [S, mw, mh]), times = Math.max(1, Math.round((mw < 500 ? 27 : 36) / ((S.D.params.body.length / 10) * eye.k)));
  useEffect(() => { swath.tint(pal.cutRaw); }, [swath, pal]);
  useEffect(() => {
    if (!mw || !big.current) return;
    const close = (w: number, h: number, t: number): Eye => { const q = S.at(t), k = Math.max(w, h) / (w < 260 ? 62 : w < 500 ? 120 : 190); return { x: q.x, y: q.y, k }; }, over = 22;
    const mini = (): Eye => { const q = whole(S, pw, ph - over, 5); return { ...q, y: q.y - over / 2 / q.k }; }; // it rests on its name tag
    const draw = (t: number) => {
      const now = performance.now();
      // a small ring for every weed that comes out while one is watching
      if (film.playing && !pal.calm && t > before.current && t - before.current < 60) for (const d of S.digs) if (d.got && d.at! > before.current && d.at! <= t) pops.current.push({ x: S.P.x[d.at!], y: S.P.y[d.at!], born: now });
      before.current = t; pops.current = pops.current.filter((q) => now - q.born < 520);
      const base: Show = { ride: false, small: false, lit, picked: picked?.i ?? null, pops: pops.current, now, times };
      if (big.current) paint(big.current, S, Z, swath, ride ? close(mw, mh, t) : eye, t, pal, ride ? { ...base, ride: true, lit: null, picked: null, times: 1 } : base);
      if (pip.current && pw) paint(pip.current, S, Z, swath, ride ? mini() : close(pw, ph, t), t, pal, ride ? { ...base, small: true, picked: null, pops: [], times: Math.max(1, 15 / ((S.D.params.body.length / 10) * mini().k)) } : { ...base, ride: true, lit: null, picked: null, times: 1 });
    };
    film.busy = () => pops.current.length > 0;
    film.on.add(draw); film.ask(); return () => { film.on.delete(draw); };
  }, [S, Z, swath, film, eye, mw, mh, pw, ph, pal, ride, lit, picked, times]);

  // the film stops in the same moment in which its page goes, not a frame later
  useLayoutEffect(() => () => film.see(false), [film]);
  // it runs while somebody looks at it. It starts by itself, unless the viewer wants calm: then the finished outing stands there
  useEffect(() => {
    const el = top.current; if (!el) return; let first = true;
    if (calm()) film.go(film.end, false);
    const io = new IntersectionObserver(([e]) => { film.see(e.isIntersecting); if (first && e.intersectionRatio > 0.35) { first = false; if (!calm() && !touched.current) film.go(0, true); } }, { threshold: [0, 0.35] });
    io.observe(el); return () => io.disconnect();
  }, [film]);

  const act = () => { touched.current = true; setPicked(null); };
  const watch = (from: number, until: number) => { act(); if (calm()) film.go(until, false); else film.go(from, true, until); };
  const toWeed = () => { const d = S.digs.find((q) => q.got && q.a > film.t + 1) ?? S.digs.find((q) => q.got); if (d) { const a = S.segs.findLast((s) => s.s === "close in" && s.a <= d.a)?.a ?? d.a; watch(a, calm() ? d.at! + 2 : d.b); } };
  const toBin = () => { const s = S.segs.find((q) => q.s === "empty" && q.a > film.t + 1) ?? S.segs.find((q) => q.s === "empty"); if (s) watch(Math.max(0, s.a - 14), calm() ? s.a + 5 : s.b); };
  const toHome = () => { const end = S.segs.findLastIndex((s) => s.act !== "drive" && s.act !== "other"), s = S.segs.slice(end + 1), after = s.findLast((q) => q.s === "empty")?.b ?? s[0]?.a ?? S.last; watch(after, S.last); };
  const show = (f: Fate) => { act(); setLit(lit === f ? null : f); setRide(false); if (film.t < film.end || film.playing) film.go(film.end, false); const r = mapBox.current?.getBoundingClientRect(); if (r && r.top < 60) mapBox.current!.scrollIntoView({ behavior: calm() ? "auto" : "smooth", block: "start" }); };
  const tap = (e: PointerEvent<HTMLDivElement>) => {
    if (ride || (e.target as Element).closest("button,.tip")) return;
    const r = e.currentTarget.getBoundingClientRect(), px = e.clientX - r.left, py = e.clientY - r.top; let best = 24, i = -1;
    S.P.weeds.forEach((w, n) => { const d = Math.hypot(mw / 2 + (w.x - eye.x) * eye.k - px, mh / 2 - (w.y - eye.y) * eye.k - py); if (d < best) { best = d; i = n; } });
    setPicked(i < 0 ? null : { i, x: mw / 2 + (S.P.weeds[i].x - eye.x) * eye.k, y: mh / 2 - (S.P.weeds[i].y - eye.y) * eye.k });
  };
  const tale = picked && S.story(picked.i), counts = useMemo(() => Object.fromEntries(FATES.map((f) => [f.id, S.fates.filter((q) => q === f.id).length])) as Record<Fate, number>, [S]);
  const total = S.P.weeds.length, slow = film.until != null && film.playing, done = film.t >= film.end;
  return (
    <Figure entity="plot:lawn.outing" className="lw" title="One outing, second by second" sub={<>A simulated run on a made-up lawn with {total} dandelions. Tap one to see what became of it.</>}
      table={() => ({ head: [{ label: "Dandelion" }, { label: "Across", unit: "m" }, { label: "Up", unit: "m" }, { label: "Tries" }, { label: "Out after", unit: "min" }, { label: "What became of it" }], rows: S.P.weeds.map((w, i) => [i + 1, w.x / 100, w.y / 100, w.tries.length, w.pulled == null ? null : w.pulled / 60, S.story(i).text]) })}>
      <div className="lw-film" ref={top}>
        <div className="lw-map" ref={mapBox} onPointerUp={tap}>
          <canvas ref={big} role="img" aria-label={ride ? "Close-up of the robot from above" : "Map of the lawn with the robot, its path and the dandelions"} />
          {tale && picked && !ride && <Tip x={picked.x} y={picked.y} w={mw} rows={[{ name: "", text: tale.text }]} action={tale.from != null ? <button className="k-btn small" onClick={() => { const d = S.digs.filter((q) => q.weed === picked.i).at(-1)!; watch(tale.from!, d.b); }}>Watch it</button> : <span />} />}
        </div>
        <button className="lw-pip" ref={pipBox} onClick={() => { act(); setRide(!ride); film.ask(); }} aria-label={ride ? "Show the whole lawn large" : "Show the close-up large"}><canvas ref={pip} aria-hidden="true" /><span>{ride ? "Whole lawn" : "Close up"}</span></button>
        <Live S={S} film={film} />
        <Strip S={S} film={film} pal={pal} onTouch={act} />
        <div className="lw-keys">
          <button className="k-btn solid lw-play" onClick={() => { act(); if (done) film.go(0, true); else film.go(film.t, !film.playing); }}>{film.playing ? "Pause" : done ? "Play again" : "Play"}</button>
          <div className="k-seg lw-speed" role="group" aria-label="Speed, times real time">{SPEEDS.map((v) => <button key={v} aria-pressed={film.speed === v} onClick={() => { touched.current = true; film.speed = v; film.until = null; film.go(done ? 0 : film.t, true); }}>{v}×</button>)}</div>
          <div className="lw-jumps"><button className="k-btn" onClick={toWeed}>Next weed</button><button className="k-btn" onClick={toBin}>Empty the bin</button><button className="k-btn" onClick={toHome}>Go home</button></div>
        </div>
        <Key S={S} />
        <p className="k-note lw-pace">{slow ? <>Shown at {film.pace}× so that you can see it. Then it goes on at {film.speed}×.</> : <>On the map the robot is drawn {times} times its size. In the close-up it is as large as it would be next to the weeds.</>}</p>
      </div>
      <div className="lw-end">
        <header><h3 className="k-h3">What became of the {total} dandelions</h3><p className="k-note">Press one to see them on the map.</p></header>
        <div className="lw-fates" role="group" aria-label="Show dandelions on the map">{FATES.map((f) => <button key={f.id} aria-pressed={lit === f.id} onClick={() => show(f.id)}><Mark fate={f.id} /><b>{counts[f.id]}</b><span><strong>{f.name(counts[f.id])}</strong><small>{f.why}{f.id === "out" && S.lying.length > 0 && ` ${S.lying.length === 1 ? "One of them" : `${S.lying.length} of them`} fell back on the grass.`}</small></span></button>)}</div>
        <p className="k-prose">In these two hours it looked at <Commentable as="span" look="inline" entity="param:mission.area"><b>{withUnit(S.seen.area(S.last), "m²")}</b></Commentable> of lawn, drove {num(S.far[S.last])} m and brought up {plural(counts.out, "weed")}. {counts.time > 0 && <>A lawn of this size is more than one outing: {plural(counts.time, "dandelion")} stood where it had not been yet. </>}<span className="k-note">The area, and the reasons why a weed still stands, are worked out in your browser from the recorded path.</span></p>
      </div>
    </Figure>
  );
}

/** the same marks as on the map */
function Mark({ fate }: { fate: Fate }) {
  return <svg className="lw-mark" viewBox="0 0 22 22" width="22" height="22" aria-hidden="true">{fate === "out" ? <circle cx="11" cy="11" r="5" fill="var(--sheet)" stroke="var(--ink)" strokeWidth="2" /> : <circle cx="11" cy="11" r="6" fill="var(--s4)" stroke="var(--ink)" strokeWidth="1.75" />}{fate === "left" && <path d="M3 3 19 19M19 3 3 19" stroke="var(--ink)" strokeWidth="2.25" />}</svg>;
}

/** What it does now, and five numbers. Written straight to the page, many times a second. The words stay long enough to be read, whatever the pace. */
function Live({ S, film }: { S: Tape; film: Film }) {
  const box = useRef<HTMLDivElement>(null), most: number = S.D.params.bin.max_weeds;
  useEffect(() => {
    const el = (k: string) => box.current!.querySelector<HTMLElement>(`[data-k="${k}"]`)!, put = (k: string, s: string) => { const e = el(k); if (e.textContent !== s) e.textContent = s; };
    let since = 0, cut = -1;
    const f = (t: number) => {
      if (!box.current) return;
      const pace = film.playing ? film.pace : 0, line = S.line(t, pace), now = performance.now(), b = S.bin(t), left = S.battery(t);
      if (!pace || film.cuts !== cut || line[0] === el("say").textContent || now - since > (pace > READABLE ? 1200 : 500)) {
        if (line[0] !== el("say").textContent || film.cuts !== cut) since = now;
        cut = film.cuts; put("say", line[0]); put("why", line[1]);
        const [one, two] = line[2].map((a) => seriesColor(ACTS.find((q) => q.id === a)!.slot)), paper = two ? `linear-gradient(${one} 50%, ${two} 0)` : one, bar = el("act"); if (bar.dataset.paper !== paper) bar.style.background = bar.dataset.paper = paper;
      }
      put("clock", clockOf(t)); put("pace", film.playing ? ` at ${film.pace}×` : ""); put("battery", `${Math.round(left)}%`); el("fill").style.width = `${left}%`;
      put("out", String(S.pulled(t))); put("ml", `${b.ml} ml`); box.current.querySelectorAll(".lw-pips > i").forEach((p, i) => p.toggleAttribute("data-on", i < b.n)); put("seen", `${num(Math.round(S.seen.area(t)))} m²`);
    };
    f(film.t); film.on.add(f); return () => { film.on.delete(f); };
  }, [S, film]);
  return (
    <div className="lw-live" ref={box}>
      <div className="lw-now"><i data-k="act" aria-hidden="true" /><p><b data-k="say" /><small data-k="why" /></p></div>
      <dl>
        <div className="lw-clock"><dt>Clock<span data-k="pace" /></dt><dd data-k="clock" /></div>
        <Commentable entity="param:mission.weeds"><dt>Weeds out</dt><dd data-k="out" /></Commentable>
        <Commentable entity="param:battery.wh"><dt>Battery</dt><dd data-k="battery" /><span className="lw-bar" aria-hidden="true"><i data-k="fill" /></span></Commentable>
        <Commentable entity="param:bin.max_weeds"><dt>Bin</dt><dd data-k="ml" /><span className="lw-pips" aria-hidden="true">{Array.from({ length: most }, (_, i) => <i key={i} />)}</span></Commentable>
        <Commentable entity="param:mission.area" className="lw-wide"><dt>Lawn seen</dt><dd data-k="seen" /></Commentable>
      </dl>
    </div>
  );
}

/** The whole outing as one coloured strip. Drag along it to move through time. */
function Strip({ S, film, pal, onTouch }: { S: Tape; film: Film; pal: ReturnType<typeof palette>; onTouch: () => void }) {
  const [box, w] = useSize<HTMLDivElement>(), cv = useRef<HTMLCanvasElement>(null), head = useRef<HTMLElement>(null), rest = useRef<HTMLElement>(null), was = useRef(false);
  useEffect(() => {
    const c = cv.current; if (!c || !w) return;
    const dpr = Math.min(3, devicePixelRatio || 1), h = 44, k = w / (S.last + 1), g = c.getContext("2d")!; c.width = Math.round(w * dpr); c.height = h * dpr; g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, w, h);
    for (const s of S.segs) { g.fillStyle = pal.act[s.act]; g.fillRect(s.a * k, 12, Math.max((s.b - s.a) * k, 0.6), 32); }
    // a notch wherever the bin is emptied
    g.fillStyle = pal.ink; for (const s of S.segs) if (s.s === "empty") { const x = ((s.a + s.b) / 2) * k; g.beginPath(); g.moveTo(x - 5, 2); g.lineTo(x + 5, 2); g.lineTo(x, 11); g.closePath(); g.fill(); }
  }, [S, w, pal]);
  useEffect(() => {
    if (!w) return;
    const f = (t: number) => { const x = (t / S.last) * w; if (head.current) head.current.style.transform = `translateX(${x}px)`; if (rest.current) rest.current.style.transform = `scaleX(${1 - x / w})`; box.current?.setAttribute("aria-valuenow", String(Math.round(t))); box.current?.setAttribute("aria-valuetext", `${clockOf(t)}, ${S.line(t, film.playing ? film.pace : 0)[0]}`); };
    f(film.t); film.on.add(f); return () => { film.on.delete(f); };
  }, [S, film, w]);
  const to = (e: PointerEvent<HTMLDivElement>) => { const r = e.currentTarget.getBoundingClientRect(); film.go(((e.clientX - r.left) / r.width) * S.last, false); };
  const key = (e: KeyboardEvent) => { const d = { ArrowRight: 10, ArrowLeft: -10, ArrowUp: 60, ArrowDown: -60, PageUp: 600, PageDown: -600, Home: -1e6, End: 1e6 }[e.key]; if (d) { e.preventDefault(); onTouch(); film.go(film.t + d, false); } };
  const hours = S.last / 3600, marks = Array.from({ length: Math.floor(hours * 2) + 1 }, (_, i) => i / 2).filter((h) => h < hours - 0.12);
  return (
    <div className="lw-time">
      <div className="lw-strip" ref={box as RefObject<HTMLDivElement>} role="slider" tabIndex={0} aria-label="Time in the outing" aria-valuemin={0} aria-valuemax={S.last} aria-valuenow={0} onKeyDown={key}
        onPointerDown={(e) => { onTouch(); e.currentTarget.setPointerCapture(e.pointerId); was.current = film.playing; to(e); }} onPointerMove={(e) => { if (e.currentTarget.hasPointerCapture(e.pointerId)) to(e); }} onPointerUp={() => { if (was.current && film.t < film.end) film.go(film.t, true); }}>
        <canvas ref={cv} aria-hidden="true" /><i className="lw-rest" ref={rest} /><i className="lw-head" ref={head} />
      </div>
      <div className="lw-ticks" aria-hidden="true">{marks.map((h) => <span key={h} style={{ left: `${(h / hours) * 100}%` }}>{h === 0 ? "Start" : h < 1 ? "30 min" : h % 1 ? `${Math.floor(h)} h 30` : `${h} h`}</span>)}</div>
    </div>
  );
}
/** what the colours of the strip mean, and how long each took */
function Key({ S }: { S: Tape }) {
  const minutes = useMemo(() => { const m: Record<string, number> = {}; for (const s of S.segs) m[s.act] = (m[s.act] ?? 0) + (s.b - s.a) / 60; return m; }, [S]);
  return <ul className="fig-legend lw-key">{ACTS.map((a) => <li key={a.id}><i className="bar" style={{ background: seriesColor(a.slot) }} />{a.name} <b className="k-num">{withUnit(Math.round(minutes[a.id] ?? 0), "min")}</b></li>)}<li><svg width="12" height="11" aria-hidden="true"><path d="M1 1h10L6 10z" fill="var(--ink)" /></svg>empties its bin</li></ul>;
}
